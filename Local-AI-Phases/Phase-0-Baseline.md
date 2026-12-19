# Phase 0｜建立可重現的基線

1. 先追蹤桌面啟動到模型回覆的實際呼叫鏈。下表是審查時的定位點，若本機版本不同，以實際搜尋結果為準。

| 現有檔案 | 必查內容及修改方向 |
|---|---|
| desktop/DesktopWindow.cs、desktop/OllamaClient.cs | 追蹤「只聊天」、工具能力和模型選擇。移除必須選功能模式的分支。 |
| desktop/Backend.ps1、Setup-LocalAI.ps1、Start-LocalAI.ps1 | 檢查元件下載、啟動條件、服務埠、工作區和預設模型。拆開主線與可選舊依賴。 |
| src/local_ai/main.py、src/local_ai/models/provider.py | 沿用現有 Provider、串流和錯誤處理，確認開發 Gateway 在桌面版確實會啟動。 |
| scripts/windows/start_webui.py、deployment/open-webui-agent-default.js | 追蹤 UI 到後端的真實請求。移除寫死的 Codex 預選，保留舊聊天入口。 |
| scripts/windows/webui_host_approval.py、task_completion.py（同目錄） | 盤點既有 full 判斷、執行證據及完成規則。新路徑不能僅依賴聊天 metadata 取得完整權限。 |
| Start-CodexTerminal.ps1、scripts/windows/local_codex_profile.py | 將 Codex 專屬設定隔離，不能只改 desktop/browser 開關就視為完工。 |
| desktop/Build-Installer.ps1、desktop/Installer.wxs | 核對打包白名單、前端資源、工具、版本及安裝後路徑。 |

2. 盤點 Python、uv、.NET SDK、Ollama、WebView2、瀏覽器和 GPU。從實際啟動參數取得 Ollama 位址，分清桌面預設 11534 與獨立服務 11434。不得殺掉使用者已啟動的服務。
3. 在隔離目錄跑既有測試、靜態檢查與桌面建置。新增 scripts/windows/Verify-LocalAgent.ps1 作為統一驗收入口，後續階段持續補齊。預先記錄既有失敗，禁止靠刪除測試或放寬斷言取得綠燈。

**通過條件** — 有可重跑的基線報告、啟動鏈、實際版本及測試資料目錄。已能分辨環境問題與新增回歸。

## 階段交接

更新 progress.json 與 phase-0.md，標記受影響的待重測項目。自動繼續 [Phase-1-Agent.md](Phase-1-Agent.md)。若受阻則依 [總控](START-HERE.md) 繼續獨立工作。
