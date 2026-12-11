# Local AI 初期安裝計畫

這是早期選擇 Ubuntu 的實驗紀錄。Local AI 的新電腦安裝流程見 [Windows 搭建教材](local-codex-architecture.html)。

Windows 盤點顯示 WSL2 已存在，只有停止中的 docker-desktop。經核准後執行 scripts/windows/setup_wsl.ps1 -Apply，再以 wsl -d Ubuntu-24.04 首次初始化 Linux 使用者。專案移到 ~/projects/exchange-ai-platform，使用 Linux 原生檔案系統。先測 /dev/dxg、/usr/lib/wsl/lib/nvidia-smi、記憶體、核心數、Swap 與磁碟。

Windows 驅動 621.24 回報 CUDA UMD 13.5。PyTorch 計畫採官方 2.12.1 CUDA 13.0 wheel，前提是官方提供 Python 3.12 Linux wheel 且 WSL 實測通過。使用獨立 .venv-gpu。Windows 驅動提供 WSL CUDA，Phase 1 不需安裝 Linux NVIDIA 驅動或編譯工具鏈。執行張量核心運算後才判定相容。

估計 Ubuntu 5–10 GiB、Python 開發環境與快取 1–3 GiB、PyTorch 與快取 10–20 GiB、Ollama 2–5 GiB、模型權重約 14.9 GB（13.9 GiB）。預留 45–65 GiB 供快取、暫存及 VHDX 成長。本機 C: 在盤點時有約 364 GiB 可用。安裝前再次檢查可用空間。

先觀察 WSL 實際資源。若 Windows 與 Ubuntu 爭用資源，再評估約 16 GiB RAM、8 個邏輯核心與 4 GiB swap 作為調校起點。變更前備份 .wslconfig，確認其他發行版的影響及重啟時機。

優先在 Ubuntu 單獨啟動 Ollama，使用 Linux 專案目錄下的專用模型路徑。依序下載經授權的模型，先驗證 7B，再驗證 14B 及 embedding。每組權重加上 KV cache 與運算緩衝才是實際 VRAM 用量。以 2K 起測，觀察 GPU residency 並逐步增加 context。

| 模型 | 權重與 context | 授權與用途 | 16 GB 評估 |
|---|---|---|---|
| Qwen2.5-Coder 7B | 4.7 GB，32K，預設 Q4_K_M | Apache 2.0，本地程式碼基準。中文與工具呼叫須以實際案例驗證 | 最先測試，保留較多 KV cache 空間 |
| Qwen2.5-Coder 14B | 9.0 GB，32K，預設 Q4_K_M | Apache 2.0，本地程式碼基準。中文與工具呼叫須以實際案例驗證 | 先測 2K，再驗證 4K 至 16K |
| BGE-M3 | 1.2 GB，8K，567M | MIT，多語 embedding，適用中文文件，無聊天與工具呼叫 | 單獨測試 embedding |
| Qwen3.5 9B | 約 6–8 GB，依量化標籤，長 context | Apache 2.0，多語、工具呼叫、通用與程式碼 | 後續候選，固定實際 GGUF 標籤後再比較 |
| Qwen3-Coder 30B | 預設約 19 GB，256K | Apache 2.0，程式碼與工具呼叫 | 預設權重已超過實測 VRAM，不納入初次下載 |

Apache 2.0 與 MIT 允許商用，散布時須遵守授權與聲明條款。部署時從 Ollama API 留存完整 digest 與量化資訊。參考 [Ubuntu 官方安裝](https://ubuntu.com/wsl/docs/stable/howto/install-ubuntu-wsl2/)、[PyTorch 官方版本](https://pytorch.org/get-started/previous-versions/)、[Qwen2.5 Coder](https://ollama.com/library/qwen2.5-coder/tags)、[BGE-M3](https://ollama.com/library/bge-m3)、[Qwen3.5 9B](https://ollama.com/library/qwen3.5:9b)、[Qwen3-Coder](https://ollama.com/library/qwen3-coder)。
