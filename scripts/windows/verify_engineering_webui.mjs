// Inspect the actual isolated WinForms/WebView2 window. Only the disposable account is used.
import assert from 'node:assert/strict';
import path from 'node:path';
import { readFile, writeFile } from 'node:fs/promises';
import { randomBytes } from 'node:crypto';

const root = path.resolve(process.argv[2]);
const config = JSON.parse((await readFile(path.join(root, 'fixture.json'), 'utf8')).replace(/^\uFEFF/, ''));
const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const deadline = Date.now() + 240000;
async function until(check) {
  while (Date.now() < deadline) {
    try { const value = await check(); if (value) return value; } catch {}
    await wait(350);
  }
  throw Error('The isolated desktop did not expose the expected state');
}
const target = await until(async () => (await (await fetch(config.cdp + '/json/list')).json())
  .find((item) => item.type === 'page' && new URL(item.url).port === '13100'));
const socket = new WebSocket(target.webSocketDebuggerUrl);
const calls = new Map();
let sequence = 0;
await new Promise((resolve, reject) => {socket.onopen = resolve; socket.onerror = reject;});
socket.onmessage = ({data}) => {
  const packet = JSON.parse(data), waiter = calls.get(packet.id);
  if (!waiter) return;
  calls.delete(packet.id);
  if (packet.error || packet.result.exceptionDetails) waiter.reject(Error('Desktop evaluation failed'));
  else waiter.resolve(packet.result.result.value);
};
function page(fn, argument) {
  return new Promise((resolve, reject) => {
    const id = ++sequence;
    calls.set(id, {resolve,reject});
    socket.send(JSON.stringify({id,method:'Runtime.evaluate',params:{
      expression:'(' + fn.toString() + ')(' + (JSON.stringify(argument) || '') + ')',
      awaitPromise:true,returnByValue:true
    }}));
  });
}
try {
  const native = await until(() => page(async () => {
    const info = await fetch('/api/local-ai/health').then((res) => res.json());
    const scripts = performance.getEntriesByType('resource').filter((item) => new URL(item.name).pathname.startsWith('/_app/immutable/')).length;
    return info.product === 'Open WebUI' && scripts ? {title:document.title, info, upstreamAssets:scripts} : null;
  }));
  assert.ok(/Open WebUI/i.test(native.title));
  const localGateway = await fetch('http://127.0.0.1:13101/api/v1/chat',{method:'POST'});
  assert.equal(localGateway.status, 403, 'Legacy gateway must not bypass desktop admission');
  const password = 'Fixture-' + randomBytes(18).toString('base64url') + '-7!';
  const access = await page(async (pwd) => {
    if (localStorage.getItem("token")) return {code:200, authenticated:true};
    const response = await fetch('/api/v1/auths/signup', {method:'POST', headers:{'Content-Type':'application/json'},
      body:JSON.stringify({name:'Local AI Fixture',email:'local-ai-fixture@example.test',password:pwd})});
    const data = await response.json();
    if (!data.token) return {code:response.status};
    localStorage.setItem('token', data.token);
    return {code:response.status, authenticated:true};
  }, password);
  assert.ok(access.authenticated, 'Synthetic account setup failed ' + access.code);
  const verified = await until(() => page(async () => {
    const headers = {Authorization:'Bearer ' + localStorage.getItem('token'), 'Content-Type':'application/json'};
    const modelList = await fetch('/api/models', {headers});
    if (!modelList.ok) return null;
    const data = await modelList.json();
    const admission = await fetch('/api/local-ai/status', {headers}).then((res) => res.json());
    if (admission.models?.some((item) => ['PENDING','TESTING','STALE'].includes(item.status))) return null;
    const denied = await fetch('/api/chat/completions',{method:'POST',headers,
      body:JSON.stringify({model:'unadmitted-local-model',messages:[{role:'user',content:'fixture'}]})});
    const legacy = await fetch('/ollama/api/tags',{headers});
    const history = await fetch('/api/v1/chats/',{headers});
    return {admission, models:data.data.map((item) => item.id), directModelStatus:denied.status,
      legacyOllamaStatus:legacy.status, historyStatus:history.status};
  }));
  assert.equal(verified.directModelStatus,403);
  assert.equal(verified.legacyOllamaStatus,403);
  assert.equal(verified.historyStatus,200);
  assert.ok(verified.models.every((name) => name.startsWith('local-ai-engineer.')));
  const prior = process.argv.includes('--verify-restart') ?
    JSON.parse(await readFile(path.join(root, 'open-webui-real.json'), 'utf8')).storage : null;
  let storage;
  if (prior?.chatId && prior?.fileId) {
    const retained = await page(async (known) => {
      const headers = {Authorization:'Bearer ' + localStorage.getItem('token')};
      const history = await fetch('/api/v1/chats/' + encodeURIComponent(known.chatId), {headers});
      const attachment = await fetch('/api/v1/files/' + encodeURIComponent(known.fileId) + '/content', {headers});
      const mapping = await fetch('/api/local-ai/session/' + encodeURIComponent(known.chatId), {headers});
      return {chat:history.ok && (await history.json()).title === known.marker,
        attachment:attachment.ok && (await attachment.text()) === known.marker,
        session:mapping.ok && (await mapping.json()).session === known.sessionId};
    }, prior);
    assert.deepEqual(retained, {chat:true, attachment:true, session:true});
    storage = {...prior, restartReadback:retained};
  } else {
  storage = await page(async (marker) => {
    const authorization = {Authorization:'Bearer ' + localStorage.getItem('token')};
    const headers = {...authorization, 'Content-Type':'application/json'};
    const chat = await fetch('/api/v1/chats/new', {method:'POST',headers,
      body:JSON.stringify({chat:{title:marker,models:[],history:{messages:{},currentId:null}}})});
    if (!chat.ok) return {chatStatus:chat.status};
    const {id} = await chat.json();
    const reread = await fetch('/api/v1/chats/' + encodeURIComponent(id), {headers});
    const binding = await fetch('/api/local-ai/session/' + encodeURIComponent(id), {headers});
    const missing = await fetch('/api/local-ai/session/' + crypto.randomUUID(), {headers});
    const form = new FormData();
    form.append('file', new File([marker], 'fixture.txt', {type:'text/plain'}));
    const stored = await fetch('/api/v1/files/?process=false', {method:'POST',headers:authorization,body:form});
    if (!stored.ok) return {chatStatus:chat.status, uploadStatus:stored.status};
    const file = await stored.json();
    const download = await fetch('/api/v1/files/' + encodeURIComponent(file.id) + '/content', {headers:authorization});
    const sessionId = binding.ok ? (await binding.json()).session : null;
    return {chatId:id,fileId:file.id,marker,sessionId,persistedChat:reread.ok && (await reread.json()).title === marker,
      sessionBound:Boolean(sessionId), nonexistentChatStatus:missing.status,
      attachmentReadback:download.ok && (await download.text()) === marker};
  }, randomBytes(12).toString('hex'));
  assert.ok(storage.persistedChat && storage.sessionBound && storage.attachmentReadback && storage.nonexistentChatStatus === 404);
  }
  if (!verified.models.length) {
    await writeFile(path.join(root, 'desktop-blocked.json'), JSON.stringify({ready:false, models:verified.admission.models.map(
      ({name,status,reason})=>({name,status,reason}))}, null, 2));
  }
  await writeFile(path.join(root, 'open-webui-real.json'), JSON.stringify({native, storage, ...verified}, null, 2));
  process.stdout.write(JSON.stringify({native,storage,models:verified.models,admission:verified.admission.models.map(({name,status,reason})=>({name,status,reason}))})+'\n');
} finally { socket.close(); }
