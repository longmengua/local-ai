# Local AI Windows 桌面安裝版

## 在新電腦上安裝

1. 在 Windows 10 22H2 或 Windows 11 x64 上執行 `LocalAI-Windows-x64.msi`。安裝器以目前帳戶安裝，並在開始功能表建立 **Local AI** 捷徑。
2. 第一次開啟 App 時，按 **安裝執行元件**。App 會從官方來源下載並安裝 Ollama、Codex CLI、Python、Open Terminal 和 Open WebUI。如果系統缺少 WebView2，首次開啟聊天時會補裝。這些步驟需要網路。
3. 從清單選擇模型，或到 [Ollama 模型庫](https://ollama.com/library) 找到名稱並輸入。按 **下載模型** 後才會取得模型。已有模型的話，按 **選擇模型資料夾**，指定包含 Ollama `blobs` 和 `manifests` 的目錄。
4. 若要讓開發代理操作專案，按 **選擇工作區** 並選擇專案的根目錄。按 **開啟聊天** 進入獨立視窗。App 依模型的 Ollama 工具能力決定是否載入開發代理。也可勾選 **只聊天**。

在聊天畫面按 **模型設定** 可以回到模型選擇。關閉桌面視窗會停止該 App 啟動的程序和進行中的任務。可從開始功能表重新開啟。

## 了解安裝後的元件

| 元件 | 工作 |
| --- | --- |
| Windows 桌面程式 | 顯示安裝和模型選擇畫面，管理本次開啟的程式與服務 |
| WebView2 | 在原生視窗內顯示 Open WebUI |
| Ollama | 列出本機模型、依選擇下載模型，在本機運算 |
| Open Terminal 與 Codex CLI | 連接支援工具的模型，在所選工作區執行開發操作 |

安裝包包含桌面程式、.NET 基礎執行庫和啟動腳本。模型由 Ollama 透過模型庫另外下載。桌面版沿用 `%LOCALAPPDATA%\LocalCodingAssistant`，讓更名後的版本直接使用既有執行環境、對話和模型。模型和聊天放在 `backend\.runtime` 下的 `ollama-models` 和 `open-webui-data`。解除安裝會保留使用者下載的模型和聊天資料。已選外部模型資料夾會繼續保存在原處。

桌面版使用本機 loopback 的 `3100`（聊天）、`11534`（Ollama）和 `11541`（使用開發代理時）。程式以 Windows Job Object 管理各組子程序，視窗關閉或程式異常結束時由 Windows 清理。

## 重建安裝包

在裝有 .NET 8 SDK 的開發電腦，從專案根目錄執行

```powershell
.\desktop\Build-Installer.ps1
```

建置腳本會取得固定版本的 WiX、編譯 x64 桌面程式，依程式碼清單建立安裝包，將 MSI 輸出至 `dist/`。首次建置需要網路。發行更新時，於 `desktop/Installer.wxs` 遞增安裝版版本號。
