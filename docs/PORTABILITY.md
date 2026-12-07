# 專案搬遷與 Git

專案公開內容包含程式、依賴鎖定、Compose、操作文件與測試。運行資料統一放在專案根目錄的 `.runtime/`，由 Git 忽略。

| 路徑 | 內容 |
|---|---|
| `.runtime/ollama` | Windows Ollama 可攜執行環境 |
| `.runtime/ollama-models` | 已下載的模型權重 |
| `.runtime/open-webui-data` | Open WebUI 聊天、資料庫與設定 |
| `.runtime/tools`、`.runtime/python` | Windows 的 uv 與管理式 Python |
| `.venv` | 由 uv.lock 重建的環境 |
| `reports`、`benchmarks` | 本機生成的 JSON、HTML 與 CSV 由 Git 忽略 |

## 搬到另一台 Windows 電腦

- 用 Git 帶走程式及部署設定。若要帶走聊天紀錄，先停止 Open WebUI 再複製 `.runtime/open-webui-data`，並透過你控制的儲存設備搬移。
- 要沿用已下載權重，可複製 `.runtime/ollama-models`。Windows Ollama 可以一起複製，或重新取得相容版本並置於 `.runtime/ollama`。
- 從新位置執行 `./Setup-EAEP.ps1`，重建 `.venv`。已有 `.runtime/tools/uv.exe` 時會優先使用，否則使用 PATH 的 uv。
- 執行 `./Start-EAEP.ps1`。啟動 Docker Desktop 後再執行 `docker --context desktop-linux compose -f deployment/open-webui.compose.yml up -d`。
- 聊天頁仍開在 `http://127.0.0.1:3000/`。

停止或換機前，可以執行 `docker --context desktop-linux compose -f deployment/open-webui.compose.yml stop`。聊天資料包含對話與使用者設定，應另行備份。