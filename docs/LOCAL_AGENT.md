# OpenCode 本機代理實驗

這份文件保存早期 OpenCode 與 7B 的測試過程。Local AI 使用 Open WebUI、Windows Codex 和本機模型。安裝與移植請看 [Windows 搭建教材](local-codex-architecture.html)。

## 瀏覽器入口

Ollama 啟動後，在專案根目錄執行 `./Start-Agent.ps1 -Web`，再開啟 [OpenCode Web](http://127.0.0.1:4096/)。
若出現登入提示，帳號為 `opencode`，本機密碼放在 Git 忽略的 `.runtime/opencode/web-password.txt`。請在畫面選擇本專案後交代任務。這個網址連到 Windows 上的 OpenCode，會根據問題選擇工具；改檔與命令依專案設定請求核准。

Open WebUI 的舊聊天仍在 3000。OpenCode Web 的代理工作階段在 4096。

## 架構

OpenCode 在 Windows 的專案目錄執行，透過 loopback 把推論交給 Ollama。檔案工具和 PowerShell 在同一台 Windows 主機運行。Open WebUI 目前仍使用獨立的聊天路徑。

## 重現

1. 啟動既有 Ollama 並確認本機模型清單。
2. 在專案根目錄執行 `./Setup-Agent.ps1`。它下載官方 OpenCode Windows ZIP，校驗 SHA-256，再放到 Git 忽略的 `.runtime/opencode`。
3. 使用 `./Test-Agent.ps1` 測試預設 7B，或使用 `./Test-Agent.ps1 -Model <本機模型標籤>` 測試既有模型。每次建立新的合成 Git 工作目錄，證據留於 `.runtime/agent-pilot`。
4. 使用 `./Start-Agent.ps1` 啟動相容層和互動式 OpenCode。專案設定讓修改與命令等待確認，拒絕外部路徑、網頁搜尋與 Git push。這些是代理工具規則，命令本身仍以當前 Windows 使用者執行。

## 驗收與目前結果

合成案例要求代理讀取兩個小檔、只修改實作、呼叫指定的 unittest 命令。腳本保留 Git diff 和工具事件，並獨立重跑測試。模型宣稱「已執行」不算完成。

OpenCode 2.5.0 可呼叫本機 Qwen2.5-Coder 7B 並收到回覆。兩次試跑中，模型將讀檔參數輸出為普通文字，未產生可執行的讀檔、改檔或測試事件。腳本獨立驗證仍失敗，因此目前只驗證到連線與回覆，Open WebUI 派工尚未接上。

### 工具呼叫除錯

使用 `./.venv/Scripts/python.exe scripts/windows/diagnose_agent_tools.py`，可直接比較 Ollama 原生 API 和 OpenAI 相容 API，各測試兩種提示及串流、非串流。在 Ollama 0.40.21 與現有 Qwen2.5-Coder 7B 上，8 項請求都只在訊息正文得到讀檔參數，沒有結構化的 `tool_calls`。以臨時 loopback 程序關閉 Go template 再做 8 項對照，結果相同。這表示問題在資料送進 OpenCode 前就已經出現。

診斷時另用 Ollama JSON Schema 模式測得符合 schema 的合成動作資料。該診斷只驗證輸出格式，以下實驗接著驗證實際改檔和重跑測試。

## 用現有 7B 完成固定開發流程

從專案根目錄啟動 Ollama 後執行：

```powershell
./.venv/Scripts/python.exe scripts/windows/run_local_task.py --demo
```

實驗會建立兩個合成檔，先確認既有測試失敗，再向原本的 7B 要求一筆 JSON Schema 修改提案。程式檢查修改唯一對應的原文、顯示 diff，並確認結果與預先核准的合成答案完全相同，才套用和重跑測試。實測原先 1 項失敗，改後 1 項通過。

操作本專案時，使用 `--file` 選一個 Python 檔、`--task` 交代任務，並可用 `--reference` 選一個相關測試檔。腳本預設只顯示提案，輸入 `APPLY` 才寫入。加上 `--verify` 可在寫入後選擇輸入 `TEST`，由程式執行固定的單元與安全測試。模型只能提交文字替換，檔案位置與測試命令由使用者和程式決定。入口目前是 PowerShell。

## 用相容層啟用 OpenCode 工具

OpenCode 連到 `127.0.0.1:11436`，相容層再連到原本的 Ollama。若模型回傳的整段文字是單一工具呼叫 JSON，且名稱與必要參數對應 OpenCode 宣告的工具，相容層會把它轉為結構化事件。實際工具執行和審批都由 OpenCode 處理。這條路徑會先緩衝單次模型回覆，才送出 OpenAI 相容的串流事件，因此畫面可能晚一點更新。

```powershell
./Start-Agent.ps1 -AdapterOnly
./Test-Agent.ps1 -UseAdapter
```

實測 OpenCode 能讀取合成檔案、修改問候字串、執行預先核准的單元測試命令，並留下一份可查驗的 diff。省略 `-UseAdapter` 可重現 Ollama 直連的對照案例。Open WebUI 尚未接上這條派工路徑。

參考 [OpenCode 設定](https://opencode.ai/docs/config/)與 [Ollama 整合](https://docs.ollama.com/integrations/opencode)。
