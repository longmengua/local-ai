# Local AI 架構

Windows .NET 8 桌面程式使用 WebView2 顯示原版 Open WebUI 0.13.5，並管理三個回送介面程序。

| 本機元件 | 職責 |
| --- | --- |
| Open WebUI（3100） | 帳戶、可見聊天紀錄、附件和串流。保留上游前端與品牌。 |
| FastAPI Agent（3101） | 模型准入、原生工具、權限、命令與檔案快照、任務紀錄。 |
| Ollama（11534） | 本機模型清單和推論。禁止雲端回退。 |

Open WebUI 使用伺服器端 Pipe 轉接 Agent。WebUI 驗證對話所有權，將帳戶和對話映射到 Agent 的會話。以原始使用者訊息識別工具任務，重新生成回覆時可重播證據。一般授權的限制操作會用原生 Open WebUI 確認事件。完全授權由桌面控制項送到只接受主機權杖的 Agent 端點。

規格見 [最終計畫](../Local-AI-Engineering-Agent-Final-Plan.md)。交付判定見 [驗收標準](ACCEPTANCE.md)。
