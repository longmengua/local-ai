# Local AI Windows 桌面安裝

執行 Windows x64 MSI，從開始功能表開啟 **Local AI**。首次準備 Open WebUI、Ollama、Python 及 WebView2 需要網路。安裝包不含模型。可以在桌面模型設定指定既有模型資料夾或下載模型。只有實際通過能力評測的模型會出現在聊天下拉選單。

桌面保留上游 Open WebUI 的帳戶和聊天資料。使用預設安裝路徑時，Open WebUI 資料位於 backend\.runtime\open-webui-data，Agent 任務證據和檔案快照位於 backend\.runtime\desktop-agent。升級前保留原版安裝檔，關閉桌面程式並執行既有備份流程。

**模型驗證**可查看模型是否通過。已存取的對話可從原生桌面 **工具權限**授予或撤銷完全授權。選擇工作區時，該目錄限定檔案及專案操作的範圍。關閉 App 時會停止它自己建立的服務。

[架構](ARCHITECTURE.md) · [換機與備份](PORTABILITY.md) · [驗收](ACCEPTANCE.md)
