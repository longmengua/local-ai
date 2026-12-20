# Local AI｜Windows 本機開發助手

Local AI 是 Windows 桌面應用程式，可在本機聊天、讀寫專案檔案和執行測試。

1. 執行 `LocalAI-Windows-x64.msi`。
2. 從 Windows 開始功能表開啟 **Local AI**。首次開啟時，依畫面提示準備執行元件或移轉舊資料。
3. 選擇模型與工作區，再按 **開啟聊天**。關閉視窗後，App 會停止自己啟動的服務。

安裝包不含模型。已下載的 Ollama 模型可在 App 裡選取現有資料夾。 [安裝與升級說明](docs/WINDOWS_DESKTOP.md) · [換機與備份](docs/PORTABILITY.md)

桌面版透過本機 Ollama 推論。聊天、讀寫工作區和執行命令共用對話，工具結果可在桌面展開查看。

## 開發與實驗

- [Windows 搭建教材與架構](docs/local-codex-architecture.html)
- [FastAPI 研發與安裝包建置](docs/WINDOWS_NATIVE.md)
- [Gateway、離線實驗與交易所合成案例](docs/COURSE.md)
- [Ubuntu 與環境實驗](docs/INSTALL_PLAN.md) · [動手實驗](docs/LABS.md) · [AI Engineering 學習筆記](docs/AI_ENGINEER_LEARNING_NOTES.md)
