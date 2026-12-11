# 本機程式開發助手實作教材

這套教材適合熟悉 Java／Spring Boot、想理解本機 LLM 應用的開發者。從 API 請求、模型推論、串流到驗收數據，可以在程式裡追到每一步。交易所案例是合成練習素材，其他領域也可以沿用同一套架構。

## 學習順序

| 單元 | 要學會的事 | 建議閱讀與操作 |
|---|---|---|
| 1. 本機部署 | 畫出 Windows、Docker、模型和 GPU 的邊界 | 本頁架構圖、[Docker 對接操作](OPEN_WEBUI_DOCKER.md)、[實驗 1](LABS.md#lab-1) |
| 2. API 與模型 | 從 DTO 追到 Ollama，再從模型 JSON 追到 HTTP 回應 | [設定](../src/local_ai/config/settings.py)、[Gateway](../src/local_ai/main.py)、[Provider](../src/local_ai/models/provider.py) |
| 3. 串流與併發 | 說明 NDJSON 與 SSE 的邊界、錯誤和限流 | [實驗 2](LABS.md#lab-2) 與 [測試](../tests/unit/test_gateway.py) |
| 4. 安全與測試 | 用測試證據區分瀏覽器限制、應用程式政策和 OS 級隔離 | [實驗 3](LABS.md#lab-3) |
| 5. 效能與交付 | 讀懂首字延遲、模型駐留與端到端基準 | [實驗 4](LABS.md#lab-4)、[Git 與移植](PORTABILITY.md) |

可先完成單元 2 至 4 的測試觀察。其單元測試使用假 Provider 或 HTTP transport 替身，可以在沒有 Ollama 和 GPU 的機器操作。

## 1. 兩條請求路徑

```mermaid
flowchart LR
    Browser["瀏覽器"] -->|"127.0.0.1:3000"| WebUI["Docker Open WebUI"]
    Browser -->|"127.0.0.1:8000"| Gateway["Windows FastAPI Gateway"]
    WebUI -->|"host.docker.internal:11434"| Ollama["Windows Ollama"]
    Gateway -->|"127.0.0.1:11434"| Ollama
    Ollama --> GPU["GPU 模型推論"]
    WebUI --> SQLite["本機 SQLite 聊天資料"]
```

- Open WebUI 有多輪聊天和會話紀錄。它直接呼叫 Ollama，因此它的請求不會計入自研 Gateway 的統計。暫停 Docker 只會影響 Open WebUI 路徑。
- Gateway 提供易讀的 Python 範例及 API 合約。它會限流、驗證輸入並轉換串流格式。日常聊天和 API 教學共享同一個模型伺服器及 GPU。
- Docker 的 `127.0.0.1:3000:8080` 映射是 Windows host 的 3000 到容器的 8080。容器連回 Windows 時使用 `host.docker.internal`。容器裡自己的 loopback 指向容器本身。
- 三種資料有不同生命週期。聊天存在 `.runtime/open-webui-data`，模型權重存在 `.runtime/ollama-models`，Gateway 統計則隨程序重啟歸零。這也是 Git 只提交程式及部署宣告的原因。

## 2. 從 DTO 追到模型回覆

以 `POST /api/v1/chat` 為例。

1. **輸入邊界**。Pydantic 將 JSON 轉成 `Chat` 和 `Message`。模型欄位要求有明確 tag，角色限定為 system、user、assistant。長度限制按字元計算，模型的上下文限制則按 token 計算。
2. **生命週期和依賴**。`create_app()` 建立一個 app。其 lifespan 在開始服務時開啟非同步 HTTP client，在結束時關閉。測試可直接注入符合 `Provider` 介面的替身。這相當於 Spring 的服務介面與依賴注入，但實例生命週期在這裡由 lifespan 管理。
3. **限流和逾時**。同一個 app 內的 chat 與 stream 共用 semaphore。額度用滿就回 429，呼叫者可稍後再試。模型清單與健康檢查仍可讀取。HTTPX 控制網路操作逾時，外層另外限制單次推論總時間。
4. **本機 Provider**。Provider 只使用固定的 Ollama loopback URL。它會先查本機模型清單，再傳 `POST /api/chat`。使用者提供的是模型 tag，不能提供任意上游 URL。
5. **回覆與觀測**。非串流回覆會檢查 Ollama 的完成訊號。上游錯誤轉成簡短訊息，應用程式 log 只記 request ID、方法和狀態。生成速度用模型回報的生成 token 數除以生成時間計算。

`GET /health` 只表示 Gateway 可以處理 HTTP 請求。若要判斷模型鏈路正常，先打 `GET /api/v1/models`，再發一個實際 chat。

| 現象 | 代表的觀測點 |
|---|---|
| 422 | Pydantic 請求驗證失敗，請檢查模型 tag 或 messages |
| 404 | 正常格式的 tag 不在本機模型清單，或被 cloud tag 規則拒絕 |
| 429 | Gateway 的推論額度已用滿 |
| 502 | 本機模型服務連線、HTTP 狀態或回覆格式出錯 |
| 504 | 非串流請求超過逾時預算 |
| SSE `error` | 串流已送出 HTTP headers，後續錯誤透過事件回傳 |

## 3. NDJSON、SSE 與非同步

Ollama 串流回覆是 **NDJSON**，一個完整 JSON 物件佔一行。Provider 逐行讀取，識別 `done` 和錯誤。Gateway 將它轉成 **SSE**，每個事件含 `event:` 和 `data:`，以空行結束。瀏覽器的 `fetch()` 一次可能讀到半個事件或多個事件，頁面會先把資料放進緩衝區，找到空行後才解析。

本案的串流端點用 POST 傳送訊息陣列，所以頁面透過 `fetch()` 讀取串流。從 Java 的角度看，非同步生成器類似逐筆交付的 `Flux`。在 Python 端，`async for` 每次等待下一筆資料，`yield` 將已收到的片段交給下游。在串流進行期間 semaphore 名額仍被占用。

## 4. 安全設定與測試證據

| 機制 | 可以證明什麼 |
|---|---|
| Uvicorn 和 Docker host 端綁定 loopback | 同一台電腦可連入，服務沒有直接監聽區網位址 |
| Gateway 的 Host、Origin 檢查 | 拒絕指定的 Host 或來源不符的瀏覽器 POST |
| 固定上游、`trust_env=False`、停用重導 | Gateway 的 HTTP client 不走環境代理，也不會跟隨 Ollama 的重導 |
| Ollama 停用雲端、Open WebUI 關閉 OpenAI 和網搜 | 目前部署使用本機模型供應路徑 |
| OS 級出站隔離 | 本機部署暫緩此項。要驗證需觀察實際網路規則及受控環境內的連線結果 |

測試用的假網域用來驗證拒絕流程，無需連到該網域。類似 Spring MockMvc 的 `TestClient` 驗證 ASGI 回應，`httpx.MockTransport` 測上游 HTTP，整合測試才接觸真實 Ollama。

## 5. 如何判讀效能

- **冷啟動與暖機**。Benchmark 在每對試跑前要求 Ollama 卸載模型，先跑 cold，再跑 warm。冷啟動包括重新載入模型的開銷，作業系統的磁碟快取可能仍在。
- **首字延遲**。TTFT 是送出請求到第一段非空文本的時間。它回答「使用者等多久開始看到字」。生成 tokens/s 回答「開始後寫多快」。
- **上下文與 VRAM**。可配置的上下文上限影響 KV cache 所需的記憶體。把 `num_ctx` 設為 8192 只是設定容量，短提示詞也可在該設定下試跑。若要觀察長提示詞成本，要另用接近上限的輸入。
- **GPU 駐留與峰值**。Ollama 的 `size_vram` 描述該模型的 GPU 駐留，benchmark 取樣的 GPU 用量涵蓋整張顯卡上的程序。定期取樣有可能漏過短暫的高峰。
- **正確性與統計**。案例規則檢查預期字詞，適合當快速回歸訊號。複雜程式碼仍要人工審閱和獨立測試。在試跑很少時 P95 很接近樣本最大值，先讀樣本數再比較。

PyTorch 矩陣測試是獨立的進階單元，用來驗證 CUDA kernel 執行和數值誤差。Ollama 已可用並不代表 Python PyTorch 已安裝。完整的技術對照見 [AI Engineering 學習筆記](AI_ENGINEERING_LEARNING_NOTES.md)。
