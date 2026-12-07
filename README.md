# 本機程式開發助手

這是個人使用的本機程式開發助手。支援程式碼問答、除錯與程式碼審查，交易所案例作為既有測試資料。完整環境狀態與驗收證據見 [進度](docs/PROGRESS.md)、[安裝計畫](docs/INSTALL_PLAN.md) 及 [離線報告](reports/PHASE1_FINAL_REPORT.html)。

日常聊天使用 Docker 部署的 [Open WebUI](http://127.0.0.1:3000/)，它連到 Windows 原生 Ollama。見 [Docker 對接操作](docs/OPEN_WEBUI_DOCKER.md)。FastAPI 研發與測試見 [Windows 原生安裝及驗證](docs/WINDOWS_NATIVE.md)。搬到其他電腦請看 [專案搬遷與 Git](docs/PORTABILITY.md)。下方是 Ubuntu 路線。

## 從教材開始

- [實作教材](docs/COURSE.md) 從 Windows、Docker 與 Ollama 的分工，走到 API、串流、測試與效能。
- [動手實驗](docs/LABS.md) 提供可執行指令、觀察點與驗收問題。沒有 GPU 時可先做單元和安全測試。
- [AI Engineering 學習筆記](docs/AI_ENGINEERING_LEARNING_NOTES.md) 對照 Java／Spring Boot 技術棧。

## Ubuntu 選修環境

1. Windows 執行 `scripts/windows/check_environment.ps1`。取得核准後用 `scripts/windows/setup_wsl.ps1 -Apply` 安裝缺少的 Ubuntu。首次啟動建立 Linux 使用者。
2. 把專案複製到 Ubuntu 的 `~/projects/local-coding-assistant`，在專案根目錄執行 `bash scripts/linux/check_environment.sh` 及 `bash scripts/linux/setup_project.sh --apply`。
3. 以 `bash scripts/linux/setup_torch.sh --apply` 安裝獨立 CUDA 環境並執行矩陣測試。
4. 若缺 Ollama，從官方 release 確認 Linux x86-64 安裝包的版本和 SHA-256，再執行 `bash scripts/linux/setup_ollama.sh --apply <vX.Y.Z> <SHA256>`。Ubuntu 需要 curl、zstd、iproute2 及 Git 等工具。遇到需 sudo 安裝的工具，先核准。
5. 執行 `bash scripts/linux/start_services.sh --apply`。確認本機 Ollama 版本、`.models` 路徑、127.0.0.1 listener 和 cloud 設定。取得核准後，由專案根目錄以 `OLLAMA_HOST=127.0.0.1:11434 .tools/ollama/bin/ollama pull qwen2.5-coder:7b` 逐一下載。使用既有 Ollama 時將執行檔替換為 `ollama`。後兩個 tag 為 `qwen2.5-coder:14b` 及 `bge-m3:567m`。
6. 使用 `http://127.0.0.1:8000` 查看監控。執行 `bash scripts/linux/run_tests.sh`，再執行 `bash scripts/linux/run_tests.sh --integration`、`bash scripts/linux/verify_offline.sh` 及 `bash scripts/linux/verify_isolated.sh --run`。隔離測試需要 Linux 支援非特權網路 namespace。
7. 先使用 `bash scripts/linux/run_benchmark.sh --run --contexts 2048 --repeats 1`。確認 GPU 餘裕後測試 4096、8192 及 16384。Benchmark 設定 context 容量，固定短提示詞，結果可用來比較此工作負載下的速度。評分以預先定義的內容準則進行。
8. 執行 `bash scripts/linux/generate_report.sh` 重建 HTML。停止服務用 `bash scripts/linux/stop_services.sh`。

```sh
curl --noproxy '*' -sS -N http://127.0.0.1:8000/api/v1/chat/stream \
  -H 'Content-Type: application/json' \
  -d '{"model":"qwen2.5-coder:7b","messages":[{"role":"user","content":"請解釋交易請求的冪等性"}]}'
```

Gateway 支援 SSE 的 message、done 和 error 事件。保留專案報告後，可停止服務並將專用模型、工具及虛擬環境移到封存位置。WSL 發行版卸載會清除資料，先備份與取得核准。系統防火牆或 WSL 全域設定異動需另外核准。
