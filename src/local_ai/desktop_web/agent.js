"use strict";
const byId = (id) => document.getElementById(id);
const token = location.hash.slice(1) || sessionStorage.getItem("local-ai-token");
if (location.hash && token) {
  sessionStorage.setItem("local-ai-token", token);
  history.replaceState(null, "", "/agent");
}
const base = "/api/local-ai/desktop";
let session = sessionStorage.getItem("local-ai-session") || crypto.randomUUID();
let running = false;
let admitted = [];
let confirmedPermission = "ask";

async function listHistory() {
  const history = await (await api("/conversations")).json();
  byId("history").replaceChildren(new Option("目前對話", ""), ...history.map((item) => new Option(item.title, item.id)));
  if (history.some((item) => item.id === session)) byId("history").value = session;
}

async function showHistory() {
  const saved = await (await api(`/${session}/history`)).json();
  byId("chat").replaceChildren();
  for (const message of saved.messages) bubble(message.role, message.content);
  byId("permission").value = confirmedPermission = saved.full ? "full" : "ask";
}

async function api(path, payload) {
  const response = await fetch(base + path, {
    method: payload === undefined ? "GET" : "POST",
    headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
    body: payload === undefined ? undefined : JSON.stringify(payload),
    cache: "no-store"
  });
  if (!response.ok) throw Error(`操作未完成（HTTP ${response.status}）`);
  return response;
}

function status(text) { byId("status").textContent = text; }
function bubble(role, text) {
  const node = document.createElement("article");
  node.className = role;
  node.textContent = text;
  byId("chat").append(node);
  return node;
}

function showEvent(event, reply, task) {
  if (["completed", "failed", "cancelled"].includes(event.type)) {
    const final = document.createElement("div");
    final.textContent = event.text;
    reply.append(final);
    reply.dataset.outcome = event.type;
    return true;
  }
  if (event.type === "approval") {
    const card = document.createElement("div");
    const preview = document.createElement("pre");
    preview.textContent = `${event.tool}\n${JSON.stringify(event.arguments, null, 2)}`;
    card.append(preview);
    for (const allow of [false, true]) {
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = allow ? "核准這次操作" : "拒絕";
      button.onclick = async () => {
        try { await api(`/${session}/approval/${task}/${event.call_id}`, {allow}); card.remove(); }
        catch (error) { status(error.message); }
      };
      card.append(button);
    }
    reply.append(card);
  } else if (event.type === "tool_started") {
    status(`正在執行 ${event.tool}`);
  } else if (event.type === "tool_result" || event.type === "strategy" || event.type === "resuming") {
    const details = document.createElement("details");
    const title = document.createElement("summary");
    const body = document.createElement("pre");
    title.textContent = event.type === "tool_result" ? `${event.tool} · ${event.elapsed_ms} ms` :
      (event.type === "strategy" ? `Thinking · ${event.selection} · ${event.native_thinking ?? "模型預設"}` : "繼續執行");
    body.textContent = JSON.stringify(event.result ? {tool: event.tool, call_id: event.call_id, elapsed_ms: event.elapsed_ms, ...event.result} : event, null, 2);
    details.append(title, body);
    reply.append(details);
  }
  return false;
}

async function events(task, reply) {
  let offset = 0;
  for (let attempt = 0; attempt < 3; attempt++) {
    try {
      const response = await api(`/${session}/events/${task}?after=${offset}`);
      const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
      let pending = "";
      try {
        while (true) {
          const chunk = await reader.read();
          if (chunk.done) break;
          const lines = (pending + chunk.value).split("\n");
          pending = lines.pop();
          for (const line of lines) {
            if (!line.trim()) continue;
            const event = JSON.parse(line);
            offset = event.seq;
            if (showEvent(event, reply, task)) return;
          }
        }
      } finally { await reader.cancel(); }
    } catch (error) {
      if (attempt === 2) throw error;
    }
  }
  throw Error("事件串流中斷。既有工具紀錄已保留。");
}

byId("composer").onsubmit = async (event) => {
  event.preventDefault();
  const prompt = byId("prompt").value.trim();
  if (running || !prompt || !admitted.includes(byId("model").value)) return;
  const task = crypto.randomUUID();
  running = true;
  byId("prompt").value = "";
  byId("history").disabled = byId("new").disabled = byId("send").disabled = true;
  byId("stop").disabled = false;
  bubble("user", prompt);
  const reply = bubble("assistant", "");
  status("正在處理");
  try {
    await api(`/${session}/turn`, { task, prompt, model: byId("model").value, thinking: byId("thinking").value });
    await events(task, reply);
    status("");
  } catch (error) { status(error.message); }
  finally {
    running = false;
    byId("history").disabled = byId("new").disabled = false;
    byId("send").disabled = !admitted.length;
    byId("stop").disabled = true;
    listHistory().catch(() => {});
  }
};
byId("new").onclick = () => {
  session = crypto.randomUUID();
  sessionStorage.setItem("local-ai-session", session);
  byId("chat").replaceChildren();
  byId("permission").value = confirmedPermission = "ask";
  byId("history").value = "";
};
byId("history").onchange = () => {
  const id = byId("history").value;
  if (!id) return;
  session = id;
  sessionStorage.setItem("local-ai-session", session);
  showHistory().catch((error) => status(error.message));
};
byId("stop").onclick = () => api(`/${session}/stop`, {}).catch((error) => status(error.message));
document.addEventListener("keydown", (event) => {
  if (event.ctrlKey && event.shiftKey && event.key === "Escape" && running) {
    event.preventDefault();
    byId("stop").click();
  }
});
byId("prompt").addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    byId("composer").requestSubmit();
  }
});
byId("permission").onchange = () => {
  const full = byId("permission").value === "full";
  byId("permission").value = confirmedPermission;
  if (!window.chrome?.webview) return status("此權限需透過正式桌面應用程式選擇。");
  window.chrome.webview.postMessage({action:"permission", session, full});
};
window.chrome?.webview?.addEventListener("message", (message) => {
  if (message.data.session === session && message.data.action === "permission") {
    byId("permission").value = confirmedPermission = message.data.full ? "full" : "ask";
  }
});
byId("workspace").onclick = () => window.chrome?.webview?.postMessage({action:"workspace"});
const stateNames = {
  PENDING:"等待驗證", TESTING:"驗證中", COMPATIBLE:"相容", INCOMPATIBLE:"缺少必要能力",
  BENCHMARK_FAILED:"評測未達門檻", RESOURCE_LIMIT:"資源不足", TIMEOUT:"驗證逾時",
  PROVIDER_ERROR:"推論服務異常", STALE:"需重新驗證"
};
const caseNames = {
  chat:"文字對話", native:"原生工具", selection:"工具選擇", parameters:"參數正確性",
  results:"結果理解", unnecessary:"避免多餘工具", multistep:"多步驟", recovery:"錯誤恢復", streaming:"串流"
};

function renderModels(data) {
  const prior = byId("model").value;
  admitted = data.models;
  byId("model").replaceChildren(...admitted.map((model) => new Option(model, model)));
  if (!admitted.length) byId("model").append(new Option("沒有通過驗證的模型", ""));
  if (admitted.includes(prior)) byId("model").value = prior;
  else if (admitted.includes(data.selected)) byId("model").value = data.selected;
  byId("model").disabled = !admitted.length;
  byId("send").disabled = running || !admitted.length;
  const snapshot = data.admission;
  byId("admission-summary").textContent = snapshot.provider_error ||
    "目前 " + admitted.length + " 個相容模型。實際上下文門檻 " + snapshot.context_required + " tokens。";
  const list = byId("model-status");
  const open = new Set([...list.querySelectorAll("details[open]")].map((item) => item.dataset.name));
  list.replaceChildren();
  for (const item of snapshot.models) {
    const card = document.createElement("details");
    card.dataset.name = item.name;
    card.open = open.has(item.name);
    const title = document.createElement("summary");
    title.textContent = item.name + " · " + (item.paused ? "已暫停" : stateNames[item.status]);
    card.append(title);
    const info = document.createElement("p");
    const actual = item.context_probe?.context ?? "未知";
    const bytes = item.size ? (item.size / (1024 ** 3)).toFixed(2) + " GiB" : "大小未知";
    const checked = item.checked ? new Date(item.checked * 1000).toLocaleString() : "尚未完成";
    const actualNative = item.capabilities?.native_tools;
    const counts = Object.values(item.stage_b || {}).reduce((total, results) => total + results.length, 0);
    const target = Object.values(snapshot.rules).reduce((total, rule) => total + rule[0], 0);
    info.textContent = [
      bytes + " · " + (item.quantization ?? "量化未知") + " · Ollama " + (item.engine ?? "未知"),
      "版本摘要 " + (item.digest?.slice(0, 12) ?? "未知") + " · 實際上下文 " + actual,
      "原生工具 " + (typeof actualNative === "boolean" ? (actualNative ? "已驗證" : "不支援") : "未知"),
      "Thinking " + (item.validated_thinking?.join(" / ") || "採用 Agent 策略") +
        " · Vision " + (item.capabilities?.vision === true ? "已驗證" : "未驗證"),
      "快速檢測 " + Object.keys(item.stage_a || {}).length + "/7 · 完整評測 " + counts + "/" + target,
      "最近驗證 " + checked, item.reason || ""
    ].join("\n");
    card.append(info);
    const cases = document.createElement("ul");
    for (const [category, results] of Object.entries(item.stage_b || {})) {
      const line = document.createElement("li");
      line.textContent = caseNames[category] + " " + results.filter((trial) => trial.pass).length + "/" + results.length;
      cases.append(line);
    }
    card.append(cases);
    const controls = item.paused ? [["resume","繼續驗證"],["retry","重新驗證"]] :
      item.status === "TESTING" || item.status === "PENDING" ? [["pause","暫停"],["cancel","取消驗證"]] : [["retry","重新驗證"]];
    for (const [action, label] of controls) {
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = label;
      button.onclick = async () => {
        button.disabled = true;
        try { await api("/models/control", {model:item.name, action}); await refresh(); }
        catch (error) { status(error.message); }
      };
      card.append(button);
    }
    list.append(card);
  }
}

function toggleModels(show) {
  byId("model-panel").hidden = !show;
  byId("chat").hidden = show;
  byId("composer").hidden = show;
  byId("models").textContent = show ? "返回對話" : "模型管理";
}
byId("models").onclick = () => toggleModels(byId("model-panel").hidden);
byId("open-model-setup").onclick = () => window.chrome?.webview?.postMessage({action:"workspace"});

byId("download-report").onclick = async () => {
  try {
    const html = await (await api("/models/report")).blob();
    const url = URL.createObjectURL(html);
    const file = document.createElement("a");
    file.href = url;
    file.download = "MODEL_COMPATIBILITY_REPORT.html";
    file.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  } catch (error) { status(error.message); }
};

let refreshing = false;
async function refresh() {
  if (refreshing) return;
  refreshing = true;
  try {
    const data = await (await api("")).json();
    renderModels(data);
    byId("workspace").textContent = byId("workspace").title = data.workspace;
  } finally { refreshing = false; }
}
refresh().then(() => {
  if (!admitted.length) toggleModels(true);
  sessionStorage.setItem("local-ai-session", session);
  return listHistory().then(showHistory);
}).catch((error) => status(error.message));
setInterval(() => refresh().catch((error) => status(error.message)), 5000);
