# Local AI 專案規則

Local AI（`local-ai`）是一套個人用的 Windows 本機程式開發助手。EAEP（Exchange AI Engineering Platform）是早期教材的專案名稱。現有程式、Windows 啟動器與教材都在這個儲存庫。`src/eaep` 是沿用的 Python 套件路徑。

目前的 Windows 搭建入口是 `Setup-LocalAI.ps1` 和 `Start-LocalAI.ps1`。完整的架構、模型準備和驗收步驟在 `docs/local-codex-architecture.html`。使用者指定其他專案時，以該專案工作目錄和實際檔案為準。

- Python 3.12，使用 uv.lock 與專案專用虛擬環境。提交前執行 Ruff、mypy 與 pytest。
- Gateway 負責驗證輸入、限流、統計及 SSE。Provider 負責模型協定。保留 src/eaep 下的 API、設定、模型、監控、安全及評估區域。
- 研發 Gateway 的 Phase 1 實驗使用 OFFLINE 與 loopback Ollama。Gateway 不配置外部 Provider、公司儲存庫、憑證、生產系統或上傳資料。
- Gateway 不在應用程式日誌記錄提示詞、模型輸出或請求內容，也不執行模型生成的程式碼。開發代理透過 Codex 的工作區與工具核准機制執行任務。測試使用合成資料。
- 下載模型、提高權限、重啟及變更防火牆需人工核准。報告保留實際證據及被阻擋的檢查。
