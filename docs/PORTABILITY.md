# Local AI 換機與備份

把 `LocalAI-Windows-x64.msi` 複製到新電腦並執行。從 Windows 開始功能表開啟 **Local AI**，按畫面提示準備元件。已有模型時，可在桌面程式選擇現有的 Ollama 模型資料夾。 [Windows 桌面安裝版](WINDOWS_DESKTOP.md)

備份前先關閉桌面程式。預設安裝位置為 `%LOCALAPPDATA%\LocalAI`，資料位於下列相對路徑。

| 路徑 | 內容 |
|---|---|
| `backend\.runtime\ollama-models` | 已下載的模型 |
| `backend\.runtime\open-webui-data` | 對話、設定及簽章金鑰 |
| `backend\.runtime\codex-terminal-11541` | Codex 工作階段與本機金鑰 |
| `backend\.runtime\desktop-preferences.json` | 模型及工作區選擇 |

聊天和金鑰請放在私有備份。外部模型資料夾和專案工作區依原本位置另外保管。從舊版 Windows 安裝升級時，在桌面程式選擇 **移轉資料並準備**。 [升級與回滾](WINDOWS_DESKTOP.md#升級與移轉)

Git 遠端是 `git@github.com:longmengua/local-ai.git`，用於管理原始碼、教材和建置設定。 [Windows 研發環境](WINDOWS_NATIVE.md)
