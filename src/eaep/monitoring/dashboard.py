HTML = r"""<!doctype html><html lang="zh-Hant"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>本機程式開發助手</title><style>
body{background:#0d1724;color:#e7f1ff;font:16px system-ui;margin:5vw auto;width:min(90%,1050px)}
h1{font-size:2.4rem} main{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:1rem}
section{border:1px solid #304b65;border-radius:12px;background:#142337;padding:1rem}
pre{white-space:pre-wrap;overflow-wrap:anywhere;color:#a9dfed}
form{display:grid;gap:.65rem} textarea,button,select{font:inherit;color:inherit;
background:#0d1724;border:1px solid #476581;border-radius:.5rem;padding:.65rem}
button{background:#1b536d;justify-self:start;cursor:pointer}
button:disabled{opacity:.55;cursor:wait} .chat{grid-column:1/-1}
output{display:block;white-space:pre-wrap;overflow-wrap:anywhere;padding-top:1rem}
</style><h1>本機程式開發助手</h1><main>
<section class="chat"><h2>本機模型對話</h2>
<form id="chat"><label for="prompt">提示詞</label>
<textarea id="prompt" rows="3" maxlength="65536" required></textarea>
<button id="generate" type="submit">送出</button></form>
<p id="chat-status" role="status"></p><output id="reply" for="prompt"></output></section>
<section><h2>運行模式</h2><pre id="health"></pre></section>
<section><h2>CPU 與記憶體</h2><pre id="system/info"></pre></section>
<section><h2>GPU</h2><pre id="system/gpu"></pre></section>
<section><h2>模型</h2><pre id="models"></pre></section>
<section><h2>推論統計</h2><pre id="metrics"></pre></section>
</main><script>
const chat = document.getElementById('chat');
const reply = document.getElementById('reply');
const statusLine = document.getElementById('chat-status');
const button = document.getElementById('generate');
chat.addEventListener('submit', async event => {
  event.preventDefault();
  button.disabled = true;
  reply.textContent = '';
  statusLine.textContent = 'Qwen2.5-Coder 7B 生成中';
  try {
    const response = await fetch('/api/v1/chat/stream', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({model: 'qwen2.5-coder:7b', messages: [
        {role: 'user', content: document.getElementById('prompt').value}
      ]})
    });
    if (!response.ok) throw new Error((await response.json()).detail);
    const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
    let buffer = '', completed = false;
    try {
      while (true) {
        const {value, done} = await reader.read();
        if (done) break;
        // 網路區塊可能只含半個 SSE 事件，先保留到事件分隔的空行。
        buffer += value;
        let boundary;
        while ((boundary = buffer.indexOf('\n\n')) !== -1) {
          const eventText = buffer.slice(0, boundary);
          buffer = buffer.slice(boundary + 2);
          const lines = eventText.split('\n');
          const eventType = lines.find(line => line.startsWith('event: '))?.slice(7);
          const payload = lines.find(line => line.startsWith('data: '));
          if (!payload) continue;
          const data = JSON.parse(payload.slice(6));
          if (eventType === 'error') throw new Error(data);
          if (eventType === 'done') completed = true;
          // 模型文字當作純文字呈現，避免把模型內容當 HTML 解析。
          if (data.message?.content) reply.textContent += data.message.content;
        }
      }
    } finally {
      await reader.cancel();
    }
    if (!completed) throw new Error('串流提前結束');
    statusLine.textContent = '已完成';
  } catch (error) {
    statusLine.textContent = `推論失敗：${error.message}`;
  } finally {
    button.disabled = false;
  }
});
async function refresh(){
  await Promise.all(['health','system/info','system/gpu','models','metrics'].map(async name=>{
    const element = document.getElementById(name);
    try {
      const response = await fetch(name === 'health' ? '/health' : '/api/v1/' + name);
      element.textContent = JSON.stringify(await response.json(), null, 2);
    } catch { element.textContent = '服務無法連線'; }
  }));
}
refresh(); setInterval(refresh,5000);
</script></html>"""
