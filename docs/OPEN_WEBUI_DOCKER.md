# Windows 上的 Open WebUI

瀏覽器 → `127.0.0.1:3000` → Docker Open WebUI → `host.docker.internal:11434` → Windows Ollama → RTX 5060 Ti。

- 使用 GHCR 官方 Open WebUI 0.13.5 Slim 映像，Compose 以 digest 鎖定版本。
- 沿用 Windows Ollama 的 Qwen2.5-Coder 7B 權重。容器只跑聊天介面，推論由 Windows Ollama 負責。
- 以本機單人模式執行，無需登入。聊天紀錄存於 專案的 `.runtime/open-webui-data`，透過 Docker bind mount 存取。
- OpenAI API、網路搜尋與自動模型下載關閉。Windows 沒有為此變更防火牆。OS 級出站隔離依現行專案範圍暫緩。

## 啟動與停止

1. 啟動 Docker Desktop。若 Ollama 尚未運行，從專案根目錄執行 `./Start-EAEP.ps1`，保留該視窗。
2. 另開 PowerShell，在專案根目錄執行：

```powershell
docker --context desktop-linux compose -f deployment/open-webui.compose.yml up -d
```

3. 開啟 `http://127.0.0.1:3000/` 並選擇 `qwen2.5-coder:7b`。

要暫停介面時執行 `docker --context desktop-linux compose -f deployment/open-webui.compose.yml stop`。此命令會保留聊天資料。FastAPI 的研發端點在 `127.0.0.1:8000`。

參考 [Open WebUI 快速入門](https://docs.openwebui.com/getting-started/quick-start/)及 [授權](https://docs.openwebui.com/license/)。
