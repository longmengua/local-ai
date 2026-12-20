// Check the isolated, real Windows desktop and the authenticated backend gate.
import assert from 'node:assert/strict';
import path from 'node:path';
import { readFile, writeFile } from 'node:fs/promises';

const root = path.resolve(process.argv[2]);
const output = path.join(root, process.argv[3] || "admission-desktop.json");
const fixture = JSON.parse((await readFile(path.join(root, 'fixture.json'), 'utf8')).replace(/^\uFEFF/, ''));
let socket;
let id = 0;
const waits = new Map();
const pause = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const outage = process.argv.includes("--outage");
const retry = process.argv.includes("--retry");
const expires = Date.now() + (outage ? 20000 : 7_200_000);
async function until(test) {
  while (Date.now() < expires) {
    const answer = await test();
    if (answer) return answer;
    await pause(1000);
  }
  throw Error('Timed out waiting for the real desktop admission run');
}
function page(fn) {
  return new Promise((resolve, reject) => {
    const key = ++id;
    waits.set(key, {resolve, reject});
    socket.send(JSON.stringify({id:key, method:"Runtime.evaluate", params:{
      expression: '(' + fn.toString() + ')()', awaitPromise: true, returnByValue:true
    }}));
  });
}
const target = await until(async () => {
  try {
    return (await (await fetch(fixture.cdp + '/json/list')).json()).find((record) =>
      new URL(record.url).port === '13100' && new URL(record.url).pathname === '/agent');
  } catch { return null; }
});
try {
  socket = new WebSocket(target.webSocketDebuggerUrl);
  await new Promise((resolve, reject) => {socket.onopen = resolve; socket.onerror = reject;});
  socket.onmessage = ({data}) => {
    const message = JSON.parse(data);
    const waiter = waits.get(message.id);
    if (!waiter) return;
    waits.delete(message.id);
    if (message.error || message.result.exceptionDetails) waiter.reject(Error("Desktop evaluation failed"));
    else waiter.resolve(message.result.result.value);
  };
  if (outage) {
    const error = await until(() => page(async () => {
      const headers = {Authorization:"Bearer " + sessionStorage.getItem("local-ai-token")};
      const feed = await fetch("/api/local-ai/desktop", {headers}).then((response) => response.json());
      return feed.admission?.provider_error || null;
    }));
    await writeFile(output, JSON.stringify({service_failure:"PASS", reported:error}, null, 2));
    process.exitCode = 0;
  } else {
  const former = retry ? await page(async () => {
    const headers = {Authorization:"Bearer " + sessionStorage.getItem("local-ai-token"), "Content-Type":"application/json"};
    const api = "/api/local-ai/desktop";
    const feed = await fetch(api, {headers}).then((response) => response.json());
    for (const model of feed.admission.models) {
      const detail = [...document.querySelectorAll("#model-status details")].find((node) => node.dataset.name === model.name);
      const button = [...detail.querySelectorAll("button")].find((node) => node.textContent === "重新驗證");
      if (!button) throw Error("Retry control unavailable");
      button.click();
    }
    return Object.fromEntries(feed.admission.models.map(({name,checked}) => [name,checked]));
  }) : {};
  const result = await until(() => page(async () => {
    const current = sessionStorage.getItem("local-ai-token");
    if (!current) return null;
    const headers = {Authorization:"Bearer " + current, "Content-Type":"application/json"};
    const endpoint = "/api/local-ai/desktop";
    const feed = await fetch(endpoint, {headers}).then((response) => response.json());
    const models = feed.admission?.models || [];
    const final = ["COMPATIBLE","INCOMPATIBLE","BENCHMARK_FAILED","RESOURCE_LIMIT","TIMEOUT","PROVIDER_ERROR"];
    if (!models.length || models.some((model) => !final.includes(model.status))) return null;
    const selector = [...document.querySelector("#model").options].map((option) => option.value).filter(Boolean);
    const compatible = models.filter((model) => model.status === "COMPATIBLE").map((model) => model.name);
    if (JSON.stringify(selector.toSorted()) !== JSON.stringify(compatible.toSorted())) return null;
    const rejected = [];
    for (const model of models.filter((model) => model.status !== "COMPATIBLE")) {
      const response = await fetch(endpoint + "/" + crypto.randomUUID() + "/turn", {method:"POST",headers,body:
        JSON.stringify({task:crypto.randomUUID(), model:model.name, prompt:"檢查測試工作區。"})});
      rejected.push({name:model.name, status:response.status, reason:(await response.json()).detail});
    }
    return {selector, managerVisible:!document.querySelector("#model-panel").hidden, denied:rejected,
      models:models.map(({name,status,declared,checked,cache_key,stage_a,stage_b,resources}) =>
        ({name,status,declared,checked,cache_key,stage_a,stage_b,resources}))};
  }).then((result) => result?.models.every((model) => model.checked !== former[model.name]) ? result : null));
  await writeFile(output, JSON.stringify(result, null, 2));
  assert.ok(result.denied.every((model) => model.status === 409));
  assert.ok(result.selector.length > 0 || result.managerVisible);
  process.stdout.write(JSON.stringify(result, null, 2) + '\n');
  }
} finally { socket?.close(); }
