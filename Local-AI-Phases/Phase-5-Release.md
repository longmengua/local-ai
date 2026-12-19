# Phase 5｜打包、乾淨安裝與交付

完成統一入口。以下是你要實作並執行的命令介面，不能假設新腳本已存在。腳本需可從任意目錄呼叫，從自身路徑解析倉庫根目錄。示例從專案根目錄執行。

~~~powershell
powershell.exe -NoProfile -File .\scripts\windows\Verify-LocalAgent.ps1 -Suite All -BuildInstaller
~~~

1. 在腳本內執行相依檢查、既有及新增的 Python 測試、Ruff、mypy、.NET Release 建置及實際測試專案、真實模型、桌面與瀏覽器案例。透過 desktop/Build-Installer.ps1 產生 MSI。檢查每一條原生命令退出碼，設定逾時，在 finally 清理測試資源。支援 -Suite Unit、Integration、Desktop、All 和 -Resume。
2. 讓新路徑的首次安裝不強制下載 Codex 或 Open Terminal。檢查新前端資源、Python 模組、Windows 依賴和瀏覽器執行元件都能從安裝位置解析。MSI 不得包含模型、金鑰、聊天紀錄或測試資料。
3. 在可用的拋棄式 Windows VM 或隔離測試帳戶安裝 MSI，從安裝後的捷徑啟動，停用開發目錄依賴，執行 E01、E04、重啟及解除安裝。確認保留測試模型及對話資料。依賴與模型準備好後，再測離線聊天及檔案工作。不能用原始碼啟動成功代替安裝測試。
4. 每次執行都產生下列交付物。HTML 以繁體中文撰寫，可離線開啟。報告不得包含真實個資、密鑰、無關視窗內容或完整模型推理文字。

| 交付路徑 | 內容 |
|---|---|
| dist/LocalAI-Windows-x64.msi | 成功建置的安裝包，另附 SHA-256，禁止以舊包充數 |
| outputs/local-ai/<run-id>/REPORT.html | 首屏列出能否交付、失敗與受阻項目。可展開各案例、耗時、重試、差異及脫敏證據 |
| outputs/local-ai/<run-id>/results.json | 每案 id、狀態、真實或模擬、嘗試次數、斷言、耗時、退出碼及證據路徑 |
| outputs/local-ai/<run-id>/progress.json | 完成階段、未解問題、恢復位置、基準 SHA 和變更摘要 |
| docs/WINDOWS_DESKTOP.md、README.md | 同步實際操作、授權有效期、Thinking 限制、離線需求和回滾方式 |

### 完成判定與最終答覆

只有所有必要案例及安裝驗收都通過，才能標示「完整驗收通過」。任何必要項目未跑、跳過或缺證據都不得標綠。統一腳本退出碼 0 表示全數通過，1 表示有失敗，2 表示無失敗但仍受阻。失敗優先。報告必須與退出碼一致。

最後只給我一份精簡交付摘要，列出成品及報告的本機絕對路徑、實測模型、通過／失敗／受阻數、完全授權實測彈窗次數、仍有的限制。若受阻，附上 AI 可自行續跑的準確指令及尚缺的環境。不要附一份要求我親自操作的驗收清單。

## 實作參考

- [現有專案](https://github.com/longmengua/local-ai)
- [Ollama 工具調用](https://docs.ollama.com/capabilities/tool-calling)
- [Ollama Thinking 能力探索](https://docs.ollama.com/capabilities/thinking)
- [Windows UI Automation](https://learn.microsoft.com/en-us/dotnet/framework/ui-automation/ui-automation-overview)

## 階段交接

更新 progress.json 與 phase-5.md，標記受影響的待重測項目。彙整最終交付結果，列出絕對路徑及未通過項目。若受阻則依 [總控](START-HERE.md) 繼續獨立工作。
