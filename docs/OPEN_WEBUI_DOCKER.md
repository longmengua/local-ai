# Windows 上的 Open WebUI 舊版 Docker 部署

這份文件保存早期容器部署的實驗。現行的 [Windows 原生安裝](local-codex-architecture.html) 保留 `localhost:3000`，並讓聊天與核准在 Docker Desktop 停止時也能運作。

## 本機 Codex 代理

正式路徑是 Open WebUI → Windows Open Terminal → Codex App Server → 本機 Ollama 的 Responses API。Codex 自己管理歷史、工具呼叫和執行結果。Open Terminal 使用獨立的執行設定和模型目錄，避免依賴桌面 Codex 的帳號與工作階段。

先執行 `.venv/Scripts/python.exe scripts/windows/local_codex_profile.py <已安裝模型> --verify-tools`，確認模型回傳真正的工具呼叫並能接收結果。使用測試機器跑 `verify_local_codex_webui.py`，它會在 `.runtime/codex-fixtures` 建立合成工作區，分別檢查續聊、讀取、修改及測試。驗收後執行 `./Start-LocalAI.ps1 -CodexModel <通過驗收的模型> -CodexContext <已量測的上下文>`，在 3000 將新對話切換到 Windows Codex。下次啟動會讀取已保存的選擇。

移植經驗證的 64K 模型時，先準備本機 Ollama 和在 PATH 上的官方 Codex CLI。Ollama 已下載 `qwen3.5:9b-q4_K_M` 後，可執行 `ollama create local-codex-9b:64k -f deployment/codex-64k.Modelfile` 建立同一份權重的 64K 設定，再執行上述驗收及啟動步驟。

新對話從所選的工作目錄開始，既有對話保留它原來的代理及工作目錄。Windows Codex 使用原生 MXC 沙箱。啟動前可用 `codex -c windows.sandbox=mxc sandbox --include-managed-config --permission-profile :workspace -- cmd.exe /d /c echo MXC_OK` 檢查本機支援。

## 舊版 OpenCode 聊天

1. 首次安裝執行 `./Setup-Agent.ps1`、`./Setup-OpenTerminal.ps1`，然後執行 `./Start-LocalAI.ps1`。
2. 從 [Open WebUI 首頁](http://localhost:3000/) 開啟介面。切換預設前的聊天會繼續使用當時的代理。
3. 直接在訊息中交代任務和專案，例如「幫我查 LumiX 的前端用什麼框架」。代理會從工作區選擇需要讀取的檔案。透過工具卡片可確認實際操作。改檔與執行命令會送出核准請求。

Open WebUI 透過 ACP 將訊息送給 Windows 上的 OpenCode，讓代理根據任務選擇工具。它可延續同一個代理聊天。首頁預設在啟動時用官方映像的原始 HTML 產生，不改動舊聊天或其模型。一般模型 `qwen2.5-coder:7b` 仍可手動選用。

代理以本專案的上層資料夾為起點。`deployment/agent-workspaces.json` 列出可使用的同層專案資料夾。啟動 Open Terminal 時會篩出已存在的專案，產生根目錄檔名提示並設定檔案權限。模型從任務和現有檔名選擇要開啟的檔案，也能透過讀取工具查找其他路徑。移植時可調整清單再重新啟動 Open Terminal。

聊天中可以先說專案名稱，再補充要做的操作。代理沿用前文辨識對象，以最新訊息決定任務，並用工具結果判斷下一個步驟。轉接器會比對擬執行的工具與這輪任務，工具呼叫格式有誤時會依當前宣告的工具結構重試。OpenCode 會檢查權限及執行操作。需要補充資料時，代理會在聊天中提問。

每次送給模型的推論步驟連同重試共用 45 秒期限。逾時或連線中斷會結束該步驟，對話仍可繼續。同一輪若重複讀取相同路徑且參數相同，代理會嘗試用現有工具結果作答。工具核准是獨立流程，等待核准時可在聊天中查看請求。

長對話接近模型的上下文上限時，OpenCode 會為較早的對話寫入摘要。轉接器會將摘要請求送到同一個本機模型的純文字流程，並保留近期使用者原文。模型未回傳有效摘要時，轉接器會保留實際對話與工具紀錄的摘錄，供下一輪接續。原始聊天仍儲存在 Open WebUI。調整 Ollama 上下文時，同步更新 `opencode.jsonc` 裡的模型上限。

開發者可以用 `.venv/Scripts/python.exe scripts/windows/verify_native_agent_chat.py` 驗證真實工具事件與回答。若同層已放置 LumiX，可加上 `--include-lumix` 驗證跨專案讀取和同一個聊天中的三輪追問。驗證會建立並清除自己的測試對話。

瀏覽器 → `127.0.0.1:3000` → Docker Open WebUI → `host.docker.internal:11434` → Windows Ollama → RTX 5060 Ti。

- 使用 GHCR 官方 Open WebUI 0.13.5 Slim 映像，Compose 以 digest 鎖定版本。
- 沿用 Windows Ollama 的 Qwen2.5-Coder 7B 權重。容器只跑聊天介面，推論由 Windows Ollama 負責。
- Windows 啟動器預設給 Ollama 16,384 token 的上下文，供代理指示、工具定義、檔案內容和回覆共用。可用 `OLLAMA_CONTEXT_LENGTH` 調整。
- 以本機單人模式執行，無需登入。聊天紀錄存於 專案的 `.runtime/open-webui-data`，透過 Docker bind mount 存取。
- Ollama 與 Open Terminal 都綁定 Windows loopback。Open Terminal 的金鑰儲存在 Git 忽略的 `.runtime/open-terminal-key.txt`，由 Open WebUI 後端使用。網路搜尋與自動模型下載關閉。代理工具以目前 Windows 使用者執行。

## 啟動與停止

在專案根目錄執行 `./Start-LocalAI.ps1` 啟動所需服務並開啟 Chrome。加上 `-NoWindow` 可只啟動服務。

要暫停介面時執行 `docker --context desktop-linux compose -f deployment/open-webui.compose.yml stop`。此命令會保留聊天資料。FastAPI 的研發端點在 `127.0.0.1:8000`。

參考 [Open WebUI 快速入門](https://docs.openwebui.com/getting-started/quick-start/)及 [授權](https://docs.openwebui.com/license/)。
