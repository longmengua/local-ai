# Local AI｜Windows 原生研發環境

這份文件保留 Gateway 與早期模型的研發驗證。現行 Codex 和 9B 的安裝見 [Windows 搭建教材](local-codex-architecture.html)。

Windows 11 可原生執行 PyTorch CUDA、Ollama 與 FastAPI。WSL2 提供一套由 Windows 託管的 Linux 環境，可執行 Bash、Linux 套件與網路 namespace，並透過 Windows NVIDIA 驅動取得 GPU。這次先以 Windows 驗證推論基礎，Linux 部署及 namespace 測試仍屬原驗收範圍。

## 版本與來源

- Python 3.12.16、uv 0.13.13。基礎 Gateway 使用專用虛擬環境及 uv.lock。
- PyTorch 2.12.1 CUDA 13.0 為預定的 [官方 Windows wheel](https://pytorch.org/get-started/previous-versions/)。完整下載停滯，官方 CUDA 12.8 備選也未能完成。PyTorch 尚未成功安裝。
- Ollama v0.40.21 採 [官方 Windows AMD64 release](https://github.com/ollama/ollama/releases/tag/v0.40.21) 的可攜壓縮包。SHA-256 為 `fa72024c5efea1161a595d09838e045f2a100feb8ab0c01f4d5b3c9d92c64130`。解壓到工作目錄，無需系統管理員或開機自啟動。

## 重現測試與啟動

從專案根目錄執行，路徑替換為實際工作目錄的專用環境及 Ollama 安裝位置。

```powershell
& $gpuPython benchmarks/pytorch_gpu.py
& $apiPython scripts/windows/verify_native.py $ollamaExe $modelFolder
```

安裝模型後，可在同一個 PowerShell 視窗啟動兩個服務並實測 7B：

```powershell
& $apiPython scripts/windows/verify_native.py $ollamaExe $modelFolder --test-7b --serve
```

開啟 `http://127.0.0.1:8000/` 即可使用 7B 本機對話。結束時按 Ctrl+C。這個啟動選項不會下載模型。

Smoke test 會啟動、驗證及停止兩個本機程序。持續操作時，在個別 PowerShell 視窗執行下列指令，使用 Ctrl+C 停止服務。

```powershell
$env:OLLAMA_HOST = '127.0.0.1:11434'
$env:OLLAMA_NO_CLOUD = '1'
$env:OLLAMA_NUM_PARALLEL = '1'
$env:OLLAMA_MAX_LOADED_MODELS = '1'
$env:OLLAMA_MODELS = $modelFolder
& $ollamaExe serve
```

```powershell
& $apiPython -m uvicorn local_ai.main:app --host 127.0.0.1 --port 8000 --no-access-log
```

需另行核准後才可使用 Ollama pull 下載模型。Windows 原生方案的 OS 級出站隔離仍待驗證。Loopback、禁用 Ollama 雲端功能及 Gateway 固定上游是目前的應用層設定。

## 維護桌面安裝包

在裝有 .NET 8 SDK 的開發電腦，使用 `desktop/Build-Installer.ps1` 建置。建置工具取得固定版本的 WiX、編譯 x64 桌面程式，再將 MSI 輸出至 `dist/`。發行更新時同步修改 MSI 與桌面程式版本。
