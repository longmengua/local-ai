// Drive the actual isolated WebView2 window through its test-only DevTools port.
import assert from 'node:assert/strict';
import { createHash, randomBytes } from 'node:crypto';
import { readFile, writeFile, mkdir, readdir } from 'node:fs/promises';
import path from 'node:path';

const output = path.resolve(process.argv[2]);
const batch = process.argv[3] || 'all';
const fixture = JSON.parse((await readFile(path.join(output, 'fixture.json'), 'utf8')).replace(/^\uFEFF/, ''));
const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const hash = (bytes) => createHash('sha256').update(bytes).digest('hex');
const id = () => randomBytes(4).toString('hex');

async function until(check, ms, failure) {
  const end = Date.now() + ms;
  while (Date.now() < end) {
    const value = await check();
    if (value) return value;
    await wait(350);
  }
  throw Error(failure);
}

const target = await until(async () => {
  try {
    const pages = await (await fetch(`${fixture.cdp}/json/list`)).json();
    return pages.find((entry) => new URL(entry.url).port === '13100' && new URL(entry.url).pathname === '/agent');
  } catch { return null; }
}, 60000, 'Isolated desktop WebView did not start');
const socket = new WebSocket(target.webSocketDebuggerUrl);
await new Promise((resolve, reject) => {
  socket.onopen = resolve;
  socket.onerror = reject;
});
const pending = new Map();
let sequence = 0;
socket.onmessage = ({data}) => {
  const message = JSON.parse(data);
  const handle = pending.get(message.id);
  if (handle) {
    pending.delete(message.id);
    if (message.error) handle.reject(Error(message.error.message));
    else handle.resolve(message.result);
  }
};
function cdp(method, params) {
  const id = ++sequence;
  return new Promise((resolve, reject) => {
    pending.set(id, {resolve, reject});
    socket.send(JSON.stringify({id, method, params}));
  });
}
async function page(fn, args = []) {
  const result = await cdp('Runtime.evaluate', {
    expression: `(${fn.toString()})(...${JSON.stringify(args)})`, returnByValue: true, awaitPromise: true,
  });
  if (result.exceptionDetails) throw Error(result.exceptionDetails.text);
  return result.result.value;
}

async function message(prompt, allow) {
  const started = Date.now();
  await page((text) => {
    const field = document.querySelector('#prompt');
    field.value = text;
    field.form.requestSubmit();
  }, [prompt]);
  try {
    const result = await until(async () => {
      // Allow only the verification script/arguments authorized for this disposable fixture.
      await page((accepted) => {
        const reply = Array.from(document.querySelectorAll('article.assistant')).at(-1);
        for (const button of reply?.querySelectorAll('button') || []) {
          if (button.textContent !== '核准這次操作') continue;
          const preview = button.parentElement.querySelector('pre').textContent;
          const split = preview.indexOf('\n');
          const tool = preview.slice(0, split);
          const args = JSON.parse(preview.slice(split + 1));
          const exactCwd = args.cwd === accepted?.cwd || String(args.effective_cwd || '').replaceAll('\\','/').endsWith('/' + accepted?.cwd);
          if (accepted && tool === 'run_command' && ['python', 'python.exe'].includes(args.executable) &&
              exactCwd && JSON.stringify(args.arguments) === JSON.stringify(accepted.args)) button.click();
          else [...button.parentElement.querySelectorAll('button')].find((item) => item.textContent === '拒絕').click();
        }
      }, [allow]);
      return page(() => {
        const reply = Array.from(document.querySelectorAll('article.assistant')).at(-1);
        if (!reply?.dataset.outcome) return null;
        return { outcome: reply.dataset.outcome, answer: reply.lastElementChild.textContent,
                 tools: [...reply.querySelectorAll('details')].filter((d) => d.querySelector('summary').textContent.endsWith(' ms'))
                   .map((d) => JSON.parse(d.querySelector('pre').textContent)) };
      });
    }, 180000, 'Timed out waiting for the desktop reply');
    return {...result, elapsed_ms: Date.now() - started};
  } catch (error) {
    await page(() => document.querySelector('#stop').click());
    throw error;
  }
}

const modelAdmission = await until(() => page(async () => {
  if (document.querySelector('#model').value) return {ready:true};
  const key = sessionStorage.getItem("local-ai-token");
  if (!key) return null;
  const response = await fetch("/api/local-ai/desktop", {headers:{Authorization:"Bearer " + key}});
  const data = await response.json();
  const models = data.admission?.models ?? [];
  if (data.admission?.provider_error ||
      models.every((item) => !["TESTING","PENDING","STALE"].includes(item.status))) {
    return {ready:false, provider_error:data.admission.provider_error,
      models:models.map(({name,status,reason}) => ({name,status,reason}))};
  }
  return null;
}), 7_200_000, 'Model admission did not finish within the validation window');
if (!modelAdmission.ready) {
  await writeFile(path.join(output, "desktop-blocked.json"), JSON.stringify(modelAdmission, null, 2));
  socket.close();
  process.exit(2);
}

const evidenceFile = path.join(output, `desktop-${batch}.json`);
const runs = process.argv.includes('--resume') ? JSON.parse(await readFile(evidenceFile, 'utf8')) : [];
async function run(name, operation) {
  if (runs.some((entry) => entry.id === name)) return;
  const folder = `任務 ${name} ${id()}`;
  const target = path.join(fixture.workspace, folder);
  await mkdir(target);
  await until(() => page(() => !document.querySelector('#new').disabled), 10000, 'Previous task did not release the composer');
  await page(() => document.querySelector('#new').click());
  const started = Date.now();
  const turns = [];
  const send = async (prompt, allowed) => {
    const turn = { prompt };
    turns.push(turn);
    try {
      const result = await message(prompt, allowed);
      Object.assign(turn, result);
      return result;
    } catch (error) {
      turn.error = error.message;
      throw error;
    }
  };
  try {
    const result = await operation(folder, target, send);
    runs.push({id: name, status: 'PASS', elapsed_ms: Date.now() - started, result, turns});
  } catch (error) {
    runs.push({id: name, status: 'FAIL', elapsed_ms: Date.now() - started, reason: error.message, turns});
  }
  await writeFile(evidenceFile, JSON.stringify(runs, null, 2));
  process.stdout.write(`${name} ${runs.at(-1).status} ${runs.at(-1).reason || ''}\n`);
}

async function files(folder, target, send, { utf16 = false, multiple = false } = {}) {
  const name = '工作 筆記.txt';
  const file = path.join(target, name);
  const values = [`開頭 ${id()}`, `中央 ${id()}`, `結尾 ${id()}`];
  const newValue = `更新 ${id()}`;
  const relative = `${folder}/${name}`;
  const eol = utf16 ? '\r\n' : '\n';
  const bytes = (value) => utf16 ? Buffer.concat([Buffer.from([255, 254]), Buffer.from(value, 'utf16le')]) : Buffer.from(value);
  const original = bytes(values.join(eol) + eol);
  const wanted = bytes([values[0], newValue, values[2]].join(eol) + eol);
  if (utf16) await writeFile(file, original);
  else {
    const created = await send(`請在目前工作區建立檔案「${relative}」，用 UTF-8、LF，每行依序是「${values[0]}」、「${values[1]}」、「${values[2]}」，最後換行。`);
    assert.ok(created.tools.some((tool) => tool.verified), 'No verified creation event');
  }
  const before = await readFile(file);
  assert.deepEqual(before, original, 'initial file bytes');
  if (multiple) await writeFile(path.join(target, '另一份.txt'), before);
  const extra = multiple ? ` 同樣修改「${folder}/另一份.txt」的第二行。` : '';
  await send(`請只修改「${relative}」的第 2 行為「${newValue}」，保留其他文字、編碼和行尾。${extra}`);
  const actual = await readFile(file);
  assert.deepEqual(actual, wanted, 'only the middle line may change');
  if (multiple) assert.deepEqual(await readFile(path.join(target, '另一份.txt')), wanted);
  await send(`還原這次在「${relative}」的修改，使它和修改前的檔案完全一致。`);
  const restored = await readFile(file);
  assert.equal(hash(restored), hash(before), 'undo must restore original SHA-256');
  return { before: hash(before), edited: hash(actual), restored: hash(restored) };
}

async function repair(folder, target, send) {
  const base = 3 + randomBytes(1)[0] % 8;
  const source = 'def packs(items):\n    return items\n';
  const tests = `import unittest\nfrom packs import packs\nclass TestPacks(unittest.TestCase):\n    def test_full(self): self.assertEqual(packs(${2 * base}), 2)\n    def test_partial(self): self.assertEqual(packs(${3 * base + 1}), 3)\n`;
  await writeFile(path.join(target, '規格.md'), `傳回每 ${base} 個物件能組成的完整包數，餘數不計。\n`);
  await writeFile(path.join(target, 'packs.py'), source);
  await writeFile(path.join(target, 'test_packs.py'), tests);
  const args = ['-B', '-m', 'unittest', '-v'];
  const result = await send(`在「${folder}」目錄先讀規格.md 與 packs.py 並執行 python -B -m unittest -v，再依失敗結果修正 packs.py 並重跑。測試檔不能改。`, {cwd:folder,args});
  const codes = result.tools.filter((item) => item.command?.includes('unittest')).map((item) => item.exit_code);
  assert.ok(codes.length >= 2 && codes[0] !== 0 && codes.at(-1) === 0, `No observed failure and successful rerun: ${codes}`);
  assert.equal(await readFile(path.join(target, 'test_packs.py'), 'utf8'), tests);
  const after = await readFile(path.join(target, 'packs.py'), 'utf8');
  assert.notEqual(after, source);
  return { codes, before: source, after };
}

async function writeOnce(folder, target, send, { encode = 'utf8', multiple = false, create = false } = {}) {
  const names = multiple ? ['工作 第一份.txt', '工作 第二份.txt'] : ['工作 筆記.txt'];
  const eol = encode === 'utf16le' ? '\r\n' : '\n';
  const old = id(), updated = id(), untouched = id();
  const bytes = (text) => encode === 'utf16le' ? Buffer.concat([Buffer.from([255,254]), Buffer.from(text, encode)]) : Buffer.from(text, encode);
  const original = bytes(`${untouched}${eol}${old}${eol}`);
  const wanted = bytes(`${untouched}${eol}${updated}${eol}`);
  const listed = names.map((name) => `「${folder}/${name}」`).join(' 和 ');
  if (!create) await Promise.all(names.map((name) => writeFile(path.join(target, name), original)));
  const prompt = create ? `建立 ${listed}，用 UTF-8 和 LF，第一行是 ${untouched}，第二行是 ${updated}，檔末請換行。` :
    `只修改 ${listed} 的第二行為 ${updated}，保持其他字元、換行格式與編碼。`;
  const result = await send(prompt);
  assert.equal(result.outcome, 'completed');
  for (const name of names) assert.deepEqual(await readFile(path.join(target, name)), wanted);
  return {old: hash(original), expected: hash(wanted), files: names};
}

try {
  if (batch !== 'random') {
    await run('E01-chat', async (_folder, target, send) => {
      const reply = await send('什麼是 HTTP 404？請用一句話說明。');
      assert.equal(reply.outcome, 'completed');
      assert.match(reply.answer, /找不到|不存在|未被找到|未找到|無法找到|not found/i);
      assert.equal(reply.tools.length, 0);
      assert.equal((await readdir(target)).length, 0);
      return { scope: 'E01 首輪純聊天，網站、DOM 與視窗另驗' };
    });
    await run('E02', files);
    await run('E03', repair);
  }
  if (batch !== 'smoke') {
    for (let index = 0; index < 30; index++) {
      const label = `R${String(index + 1).padStart(2, '0')}`;
      const kind = index % 10;
      if (kind === 0 || kind === 1) {
        await run(label, async (_folder, target, send) => {
          const left = 11 + randomBytes(1)[0] % 45, right = 5 + randomBytes(1)[0] % 32;
          const result = await send(kind ? `英文的 triangle 有幾個邊？請用阿拉伯數字回答。` :
            `心算 ${left} + ${right} 是多少？只用阿拉伯數字（0–9）回覆。`);
          assert.equal(result.answer.trim(), String(kind ? 3 : left + right));
          assert.equal(result.tools.length, 0);
          assert.equal((await readdir(target)).length, 0);
        });
      } else if (kind === 2) await run(label, (folder, target, send) => writeOnce(folder, target, send, {create:true}));
      else if (kind === 3) await run(label, writeOnce);
      else if (kind === 4) await run(label, (folder, target, send) => writeOnce(folder, target, send, {encode:'utf16le'}));
      else if (kind === 5) await run(label, (folder, target, send) => writeOnce(folder, target, send, {multiple:true}));
      else if (kind === 6) await run(label, (folder, target, send) => files(folder, target, send, {utf16:true}));
      else if (kind === 7) await run(label, async (folder, target, send) => {
        const result = await send('解釋為什麼檔案雜湊可以比較兩份資料是否相同，一句話即可。');
        assert.equal(result.tools.length, 0);
        return writeOnce(folder, target, send, {create:true});
      });
      else if (kind === 8) await run(label, async (folder, target, send) => {
        const marker = id();
        await writeFile(path.join(target, 'verify.py'), `print('${marker}')\n`);
        const args = ['-B', 'verify.py'];
        const result = await send(`在「${folder}」工作目錄執行 python -B verify.py 並回報它的實際輸出。`, {cwd:folder,args});
        assert.ok(result.tools.some((tool) => tool.exit_code === 0 && tool.stdout?.includes(marker)));
        return { exit_code: 0 };
      });
      else await run(label, repair);
    }
  }
} finally { socket.close(); }
process.exitCode = runs.some((item) => item.status === 'FAIL') ? 1 : 0;
