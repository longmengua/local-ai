# AI Engineering 學習筆記

| 技術 | 原理與本案實作 | Java 生態對照 |
|---|---|---|
| uv、pyproject、uv.lock | uv 解算執行環境及套件，從 lock 重建 .venv；源碼採 src layout | 類似 Maven POM 與可重建的解析結果。虛擬環境是直譯器與套件邊界 |
| FastAPI、Pydantic、Uvicorn | ASGI server 交給 FastAPI 路由，Pydantic 在邊界檢查 JSON 與設定 | 對照 Spring MVC、Bean Validation 與高並發的 servlet 或 Netty runtime |
| asyncio、HTTPX、SSE | coroutine 在 I/O 等待時讓出執行權，HTTPX 串行讀 NDJSON，Gateway 轉成 SSE | 對照 Reactor WebClient 與 Flux。需處理取消、讀取時限、並行限制 |
| Ollama 與 Provider | Model runner 管理權重與 KV cache；Provider 封裝本機 API 協定 | 對照 Java SPI／介面分離。Gateway 只依賴 Provider 契約 |
| 量化與 context | 低位元權重降低 VRAM 和帶寬需求。KV cache 隨 context 增加 | 類似顯式容量規劃，權重與 KV cache 分開看，常駐權重也會占空間 |
| WSL2 與 CUDA | Windows 驅動透過 WSL 介面可供 Linux 使用。PyTorch CUDA wheel 提供 GPU 計算所需 runtime | 類似有 native library 的 JNI app。API 版本可用與機器碼可執行需分別驗證 |
| FP32／FP16／BF16 | 以相同輸入比較 GPU 矩陣運算與 CPU 參考值。BF16 指數範圍較大，尾數精度較低 | 類似比較浮點演算法，驗證誤差界限與同步後計時 |
| pytest、Ruff、mypy | pytest 驗證契約與錯誤路徑，Ruff 驗證規則，mypy 驗證型別 | JUnit、Checkstyle，以及部分 Java 編譯器檢查 |
| 離線隔離 | loopback、禁代理／重導、停用 cloud，使用獨立 Linux 網路 namespace 驗證 | 類似服務出站政策與網路 namespace；驗證監聽位址及無出站路由 |
| Benchmark | TTFT、生成率、總延遲、P95 與峰值資源，分模型與 cold/warm | 類似 JMH，需區分暖機、方法、資料分佈及設備狀態 |
