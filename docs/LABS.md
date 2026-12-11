# 動手實驗

以下命令從專案根目錄執行。Windows 使用 PowerShell。需要模型的實驗請先啟動原生 Ollama 與 Gateway，並確認本機已有 `qwen2.5-coder:7b`。Open WebUI 另外需要 Docker Desktop。換機及安裝步驟見 [Git 與移植](PORTABILITY.md)。

<a name="lab-1"></a>

## 實驗 1：辨識兩條請求路徑

```powershell
Invoke-RestMethod http://127.0.0.1:11434/api/version
(Invoke-RestMethod http://127.0.0.1:11434/api/tags).models | Select-Object name
Invoke-RestMethod http://127.0.0.1:8000/health
Invoke-RestMethod http://127.0.0.1:8000/api/v1/metrics
```

用 [Open WebUI](http://127.0.0.1:3000/) 發一則合成問題，再讀 Gateway 的 metrics。在沒有其他 Gateway 請求的情況下，`completed` 不應改變。接著經 Gateway 發一次請求，觀察計數。

```powershell
$payload = @{
    model = 'qwen2.5-coder:7b'
    messages = @(@{ role = 'user'; content = 'Reply with the word READY.' })
} | ConvertTo-Json -Depth 4 -Compress
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/v1/chat -ContentType 'application/json' -Body $payload
Invoke-RestMethod http://127.0.0.1:8000/api/v1/metrics
```

**驗收**：能指出哪個服務保存聊天歷史、哪個服務在 GPU 上生成、哪條路徑會改變 Gateway 計數。若 health 成功但 models 回 502，先查 Ollama 的 `/api/version`。

<a name="lab-2"></a>

## 實驗 2：追蹤 SSE

沿用實驗 1 的 `$payload`。以標準輸入傳 JSON，避免 PowerShell 對外部命令的引號轉義影響請求。

```powershell
$payload | curl.exe -sS -N -H "Content-Type: application/json" --data-binary "@-" http://127.0.0.1:8000/api/v1/chat/stream
```

在畫面找 `event: message`、與它配對的 `data:`，以及最尾端的 `event: done`。接著換一個格式正確、確定未安裝的 tag（例如 `example-missing:latest`），觀察 `event: error`。比較相同 tag 經非串流端點會收到的 HTTP 狀態。

**驗收**：能從 `Ollama.stream()` 追到 `events()` 和瀏覽器的讀取迴圈，並解釋為什麼 SSE 開始後仍可能出現錯誤事件。

<a name="lab-3"></a>

## 實驗 3：驗證安全政策與測試替身

先確認已在本機建立 `.venv`，例如執行 `./Setup-LocalAI.ps1 -SkipOpenTerminal`。以下不需要啟動模型。

```powershell
..venvScriptspython.exe -m pytest tests/unit tests/security -q
..venvScriptspython.exe -m pytest tests/unit/test_gateway.py -k concurrency -v
..venvScriptspython.exe -m pytest tests/security/test_offline.py -k upstream -v
..venvScriptsuff.exe check src tests benchmarks scripts/windows reports
..venvScriptsmypy.exe src
```

- 找出 `test_concurrency` 怎麼用兩個事件同步兩個請求。第一個請求持有名額時，第二個應明確收到 429。事件讓測試順序可控，避免用固定等待猜測。
- 找出 `test_upstream_policy` 怎麼用 HTTP 307 及假的 `Location`，驗證 client 拒絕跟隨重導。HTTP 來自替身。
- 延伸練習。在假 Provider 的 stream 模擬先送一段，再丟出錯誤。預期結果應包含訊息與錯誤事件，後續請求可以再次取得名額。

**驗收**：能指出單元測試涵蓋的政策、以及仍須用網路環境驗證的範圍。若本機有真實模型，再執行下列整合檢查。

```powershell
..venvScriptspython.exe -m pytest -m integration -q
```

<a name="lab-4"></a>

## 實驗 4：解讀本機模型效能

先確認模型可用，並避免同時透過 Open WebUI 發起其他推論。下列腳本會要求 Ollama 卸載測試模型再執行 cold/warm 測試。

```powershell
..venvScriptspython.exe benchmarks/run.py --contexts 2048 --repeats 1
Get-Content benchmarks/results.json -Raw | ConvertFrom-Json | Select-Object status, missing_or_unrun_models
```

只有 7B 時，整體結果預期顯示 `PARTIAL`，工具用 exit code 2 表示比較未完整。開啟 `benchmarks/results.csv`，對照同一案例的 cold 與 warm，寫下 TTFT、生成速度、峰值 VRAM 差異。4K 或 8K 測試只在資源充足時追加。

**驗收**：能用產出的數據說明首字延遲與生成速度的差別，說出在什麼條件下需要增加試跑次數，並指出結果中哪些資料只代表抽樣或合成案例。

## 綜合練習

挑一個你熟悉的開發任務，使用合成的程式片段當輸入。用兩條入口各問一次，對照產出的回應和 Gateway 指標。寫下三項證據：一則可重現的請求、相關測試結果、一次效能觀測。最後用自己的話解釋，如果將模型換成另一個本機 tag，哪些設定和驗證需要跟著改。
