# EAEP 專案規則

- Python 3.12，使用 uv.lock 與專案專用虛擬環境。提交前執行 Ruff、mypy 與 pytest。
- Gateway 負責驗證輸入、限流、統計及 SSE。Provider 負責模型協定。保留 src/eaep 下的 API、設定、模型、監控、安全及評估區域。
- Phase 1 僅允許 OFFLINE 與 loopback Ollama。禁止配置外部 Provider、公司儲存庫、憑證、生產系統或上傳資料。
- 不記錄提示詞、模型輸出或請求內容。測試使用合成資料。禁止自動執行模型生成的程式碼。
- 下載模型、提高權限、重啟及變更防火牆需人工核准。報告保留實際證據及被阻擋的檢查。
