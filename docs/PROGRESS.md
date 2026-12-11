# Local AI Phase 1 早期驗證紀錄

這份文件保存開發初期的機器和模型驗證。Local AI 的 Windows、Codex 與 9B 路線見 [Windows 搭建教材](local-codex-architecture.html)。

## Windows 原生分支

應使用者要求先採 Windows 原生路線，暫緩作業系統級隔離。套件來源、路徑設定與重跑指令見 [Windows 原生環境](WINDOWS_NATIVE.md)。本輪採用 Qwen2.5-Coder 7B，14B 與 BGE-M3 留待後續。

Ollama v0.40.21 Windows 可攜版已安裝並通過 SHA-256 驗證。實際啟動確認 CUDA 後端辨識 RTX 5060 Ti、雲端功能關閉、兩個服務僅監聽 loopback、Gateway 可讀取本機模型清單。測試結束後已停止兩個程序。證據見 [Windows 啟動驗證](../reports/windows_native_smoke.json)。

Windows PyTorch 安裝為 BLOCKED。官方 CUDA wheel 的完整下載多次停滯，已停止本次下載程序。保留 Windows 隔離 GPU 虛擬環境，待可完整取得且校驗官方 wheel 再安裝並執行 GPU 張量測試。

Qwen2.5-Coder 7B Q4_K_M 已下載至當時工作目錄的 `work/ollama-models`。Windows 實測非串流、SSE、真實 Ollama 整合測試與 GPU 駐留通過。4K 暖機串流首字延遲 0.033 秒，生成 87.69 tokens/s，Ollama 回報模型駐留 4.43 GiB，全部在 GPU。依使用者指示暫緩 OS 級隔離。現行專案使用 `./Start-LocalRuntime.ps1` 啟動研發閘道及 Ollama，使用 `./Start-LocalAI.ps1` 開啟 WebUI。

日常聊天已改用 [Open WebUI](http://127.0.0.1:3000/)。Docker v0.13.5 Slim 透過 `host.docker.internal` 連到 Windows Ollama，已驗證模型清單與真實串流。操作見 [Docker 對接](OPEN_WEBUI_DOCKER.md)，證據見 [端到端驗證](../reports/open_webui_smoke.json)。

目前階段為 Phase 1-A 已完成，Phase 1-B 等待 Ubuntu 安裝授權。C、F、G、H、I、J 已並行交付可延續的程式、測試與報告。

| 階段 | 狀態 | 證據與後續 |
|---|---|---|
| A 環境盤點 | PASS | 實測 Windows、RTX、WSL runtime、可用容量及原始報告 |
| B WSL/GPU | BLOCKED | 只有 docker-desktop。待核准安裝 Ubuntu，再檢查 GPU passthrough、Linux 核心與資源 |
| C Python | PASS | Windows 專案隔離環境以 3.12.16 安裝，鎖定 35 個套件，離線重建專案套件成功。Ubuntu 重裝待 B |
| D PyTorch | BLOCKED | CUDA kernel、精度與 VRAM 測試待 B |
| E Ollama | PASS | Windows Ollama 已安裝，7B 於 RTX 5060 Ti 推論。14B、BGE-M3 留待後續 |
| F Gateway | PASS | Windows Gateway 呼叫 Ollama 模型清單、chat、SSE 均成功 |
| G 離線 | WARNING | 真實本機推論、loopback、禁用雲端功能驗證通過。OS 級隔離依使用者指示暫緩 |
| H Benchmark | WARNING | 7B 已取得實測資料。14B 與完整 context 比較留待後續 |
| I UI | WARNING | 本機監控介面 HTTP 200，四份 HTML 內嵌樣式，可離線開啟。Open WebUI 延後以減少額外服務和依賴，尚未測量其資源 |
| J 測試 | PASS | Windows Ruff、mypy、13 項非整合測試與 1 項真實 Ollama 整合測試通過 |

## 下一次接手

1. 讀取 reports/PHASE1_FINAL_REPORT.json 與 docs/INSTALL_PLAN.md，確認授權狀態。
2. 取得授權後執行 Windows 安裝腳本，初始化 Ubuntu，將專案複製至 Linux 原生檔案系統，執行盤點。
3. 依 README 執行 Python 鎖定重建、CUDA 與 Ollama 驗證，逐一下載經授權的模型。
4. 先跑 2K，再評估 4K、8K、16K，分別執行整合與 namespace 離線測試。
5. 用實測數據更新 JSON、Markdown 與 HTML，然後重新比對所有驗收條件。

## 已知問題

Starlette 整合用 TestClient 在本次版本組合有 httpx transport 棄用警告。Windows Git 可用來源是 Codex 隨附的版本。Linux bash 腳本仍待 Ubuntu 驗證。WSL 的受控網路 namespace 也可能受 Ubuntu/AppArmor 政策限制，有此情況應保留 BLOCKED 證據。
