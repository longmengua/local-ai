# Windows 登入自動啟動

這套啟動器在使用者登入 Windows 後，確認 Ollama 模型、Open Terminal 與 Windows 版 Open WebUI，再以 Chrome 應用程式視窗開啟聊天介面。Chrome 使用專案的 `.runtime/chrome-app-profile`。啟動過程記在 `logs/start-local-ai.log`。

## 換機安裝

1. 依 [Windows 搭建教材](local-codex-architecture.html) 安裝 Windows 工具與模型。要帶走聊天資料，參考 [移植說明](PORTABILITY.md)。
2. 從專案根目錄執行 `./Setup-LocalAI.ps1` 建立三組 Python 環境。首次執行 `./Start-LocalAI.ps1 -NoWindow -CodexModel local-codex-9b:64k -CodexContext 65536`，確認模型與網頁已接通。
3. 執行 `./Install-Startup.ps1`。腳本會以目前路徑建立 Windows 登入和開始功能表捷徑，可在搬移專案後重新執行。
4. 執行 `./Start-LocalAI.ps1` 測試，或在開始功能表搜尋 **Local AI (Browser)**。只啟動服務時，加上 `-NoWindow`。

視窗開啟時可從工作列切換回來。若要讓捷徑在視窗關閉後仍留在工作列，可從 Windows 的捷徑選單使用「釘選到工作列」，實際選項由 Windows 管理。

## 完整關閉

在專案根目錄執行 `.\Stop-LocalAI.ps1`，會關閉本專案的 Open WebUI、代理連線與 Ollama。關閉 Chrome 視窗只會關掉介面。重新開啟時執行 `.\Start-LocalAI.ps1`。

執行 `./Install-Startup.ps1 -Remove` 可移除本專案的登入與開始功能表捷徑。下一次登入可改用手動啟動。
