# Local AI 專案規則

Local AI（`local-ai`）是一套個人用的 Windows 本機程式開發助手。Python 程式位於 `src/local_ai`，Windows 啟動器、部署設定和教材都在同一個儲存庫。

Windows 的日常使用入口是 `LocalAI-Windows-x64.msi` 與開始功能表的 Local AI 桌面程式。研發架構及驗收步驟見 docs/ARCHITECTURE.md 和 docs/ACCEPTANCE.md。以 Local-AI-Engineering-Agent-Final-Plan.md 為產品開發規格。使用者指定其他專案時，以該專案工作目錄和實際檔案為準。

- Python 3.12，使用 uv.lock 與專案專用虛擬環境。提交前執行 Ruff、mypy 與 pytest。
- Gateway 負責驗證輸入、限流、統計及 SSE。Provider 負責模型協定。保留 `src/local_ai` 下的 API、設定、模型、監控、安全及評估區域。
- 研發 Gateway 的 Phase 1 實驗使用 OFFLINE 與 loopback Ollama。Gateway 不配置外部 Provider、公司儲存庫、憑證、生產系統或上傳資料。
- Gateway 不在應用程式日誌記錄提示詞、模型輸出或請求內容，也不執行模型生成的程式碼。Agent 經 Open WebUI Pipe，以工作區與工具核准機制執行任務。測試使用合成資料。
- 下載模型、提高權限、重啟及變更防火牆需人工核准。報告保留實際證據及被阻擋的檢查。
- 後續開發直接在 main 分支進行。需要新增分支時，以使用者的指示為準。

## 永久交付紀錄

- 每次開發、修復、測試或交付結束，覆寫 docs/ENGINEERING_STATUS.md 作為唯一最新報告。歷史由 Git 保留。
- 先提交程式碼，再對該提交驗證。報告填寫時間、產品版本、實際受測 Commit SHA、各 Phase 進度、變更檔案及原因、相容模型和探測數據、測試指令、數量、退出碼與關鍵輸出。
- 報告涵蓋 E01–E08、R01–R30、DEV01–DEV04、UX01、完全授權實測彈窗次數、GitHub Actions 結果與連結、MSI 版本與 SHA-256、已知缺陷、阻塞及下一階段。區分真實、模擬及靜態檢查，缺證據記為 BLOCKED 或 NOT_RUN。關鍵證據在報告內摘要，移除憑證、Token 和私人專案內容。
- 推送已驗證的程式碼、此規則及報告，確認遠端可讀；如有驗收未完成，照實記錄，保留原門檻。
