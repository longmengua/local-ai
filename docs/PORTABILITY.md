# Local AI 專案搬遷與 Git

把 `local-ai` 當成搬機的專案目錄。早期 EAEP 的程式、教材、測試與本機報告都已在這個目錄。Git 追蹤程式、依賴鎖定、Compose、教材與測試。執行狀態放在 Git 忽略的 `.runtime/`。

| 路徑 | 內容 |
|---|---|
| `.runtime/ollama` | Windows Ollama 可攜執行環境 |
| `.runtime/ollama-models` | 已下載的模型權重 |
| `.runtime/open-webui-data` | Open WebUI 聊天、資料庫與設定 |
| `.runtime/open-webui-venv` | Windows 原生 Open WebUI 的虛擬環境，可重新安裝 |
| `.runtime/codex-terminal-11441` | Codex 的工作階段、主機路徑和本機金鑰 |
| `.runtime/tools`、`.runtime/python` | Windows 的 uv 與管理式 Python |
| `.venv` | 由 uv.lock 重建的環境 |
| `reports`、`benchmarks` | 本機生成的 JSON、HTML 與 CSV 由 Git 忽略 |

## 搬到另一台 Windows 電腦

**使用桌面安裝版。** 把 `LocalAI-Windows-x64.msi` 複製到新電腦並執行。從開始功能表開啟 **Local AI**，按 **安裝執行元件**。完成後選擇或輸入 Ollama 模型名稱，按 **下載模型**，再按 **開啟聊天**。若已有模型，選擇現有的模型資料夾即可重用。桌面版的建置、資料位置和啟停流程見 [Windows 桌面安裝版](WINDOWS_DESKTOP.md)。

**從 Git 搭建。**

1. 複製現有專案或解壓移植包。若用 Git，確認該版本包含 `Setup-LocalAI.ps1` 與 `Start-LocalAI.ps1`。依 [Windows 搭建教材](local-codex-architecture.html) 安裝 Git、uv 和 Codex CLI，準備 Ollama 與模型。Docker Desktop 可依要開發的專案安裝。
2. 在新電腦的專案根目錄執行 `./Setup-LocalAI.ps1`，重建專案、Open Terminal 和 Open WebUI 的 Python 環境。
3. 首次啟動執行 `./Start-LocalAI.ps1 -NoWindow -CodexModel local-codex-9b:64k -CodexContext 65536`，再到 `http://127.0.0.1:3000/` 開新對話確認代理。驗收後可執行 `./Install-Startup.ps1` 建立新路徑的捷徑。見 [Windows 自動啟動](WINDOWS_STARTUP.md)。

要省下重新下載模型的時間，可以另外帶 `.runtime/ollama-models`。要搬聊天紀錄，先停止相關服務，再私下備份 `.runtime/open-webui-data`。既有 Codex 工作階段位於 `.runtime/codex-terminal-11441`，其中包含機器金鑰與原工作區路徑，換機後請用新對話驗證新的工作區。

從舊版 Docker 部署升級時，先備份聊天資料，再用 `docker --context desktop-linux compose -f deployment/open-webui.compose.yml stop open-webui` 釋放 3000。Windows 版沿用 `.runtime/open-webui-data`。若要備份聊天，請等 Windows 版 Open WebUI 停止後再搬資料，善加保管該目錄內的簽章金鑰。
