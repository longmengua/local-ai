# Local AI 工程交付狀態

| 項目 | 本次結果 |
| --- | --- |
| 報告時間 | 2026-12-21 03:52（UTC+08:00） |
| 產品版本 | 1.8.0 Windows x64 安裝候選版 |
| 實際受測提交 | `1f44d7cee104e8edd91498792bdbe7e14b89fc24`（`main`）。報告另行提交。 |
| 變更基線 | `db82c18d6c53e34fd7b2dae2ef673769758e6fd6` |
| 正式交付判定 | Windows 已建置。正式 Agent 工作流程仍受模型准入阻塞，Windows 前景焦點測試失敗。 |

## 各階段進度

| 階段 | 已驗證及待完成 |
| --- | --- |
| Phase 0 | 掌握基線提交，重現原 C# 格式檢查失敗。 |
| Phase C0 | 隔離 Windows 桌面載入真正的 Open WebUI 0.13.5。已實測登入、聊天歷史、附件、會話映射、重啟讀回及拒絕繞過 Agent。整體切換驗收待相容模型。 |
| Phase 1-A | 實測本機唯一模型，Stage A 未通過。模型宣告、原始 Ollama、Provider 及 Agent 執行分層驗證完成。正向准入、68 組完整評測及多模型切換仍受阻。 |
| Phase 1 | 檔案工具的效果直接寫入對話 Git 紀錄並連通暫存與提交。真實 Git 測試通過，模型到 Agent 的正式端到端待驗。 |
| Phase 2 | 完整權限、一般權限、撤權及同一對話內切換的正式桌面組合仍受阻。 |
| Phase 3 | Chrome DOM、表單與下載通過。Windows UI Automation 找到了測試視窗及控制項，系統拒絕前景焦點，未進一步送出輸入。 |
| Phase C1 | 掃描追蹤來源及引用，移除一份無執行或文件依賴的歷史面試筆記。CLI 診斷、遷移、教材及 CI 協定檢查仍有引用或驗收用途，剩餘項目待逐一替換驗收。 |
| Phase 4 | DEV02 通過，DEV04 失敗，其他正式案例詳見下表。 |
| Phase 5 | 1.8.0 MSI 已建置並核對內容。隔離產品代碼的安裝、升級、故障回滾、解除安裝及資料保留均通過。正式捷徑及離線全流程未驗收。 |

## 模型准入與桌面實測

| 模型 | 宣告與資源 | 實測結果 |
| --- | --- | --- |
| `deepseek-r1:14b` | Ollama 0.40.21，Q4_K_M，模型 8,988,112,209 bytes。宣告 tools、thinking、completion。實載 16,384 tokens，Ollama 回報 VRAM 11,909,086,575 bytes。 | Stage A 需要 1 次原生工具事件，實際 0 次，判定 `INCOMPATIBLE`。Stage B 未執行，相容模型 0 個。 |

- 原始 `POST /api/chat` 回傳 838 個串流訊框，其中 226 個文字片段、611 個思考片段，原生工具事件 0。Provider 回傳 865 個訊框，原生工具事件也是 0，首包 14.891 秒、總計 21.281 秒、40.91 tokens/s。服務與串流有回應，工具事件在進入 Provider 或 Agent 之前就缺席。現有證據可定位在「這個模型、模板與 Ollama 的組合」，單一模型不足以再細分模型本身與 Ollama 模板或協定實作。
- 工具結果回送測試以人工建構的原生工具訊框作為前提，真實 Ollama 推論正確讀回測試值。這項結果只驗證回送路徑。原生工具准入仍未通過，門檻及模型選擇規則沿用原規格。
- 另外送出四次原生 Thinking 探測。關閉 Thinking 的兩次耗時 15.359、19.515 秒，開啟的兩次耗時 22.391、18.640 秒。四次都有回包，四次的原生工具事件及符合參數的調用均為 0。
- 隔離桌面重啟後載入 184 個上游前端資源。聊天歷史 HTTP 200，不存在的會話 HTTP 404，對話、附件及 Agent 會話對應均可讀回。未准入模型與舊 Ollama 入口都回傳 HTTP 403，正式聊天模型選單為空。實測未觸及使用者安裝及聊天資料。
- **正式桌面完全授權的逐次彈窗數無可用證據。** 一般授權拒絕、完全授權、Thinking 控制項生效、同一對話的知識問答與操作串接，均須有相容模型才可完成驗收。模擬流程的零次 Agent approval 事件不列入正式彈窗計數。

## 測試指令與證據

| 類別 | 指令或測試入口 | 結果與關鍵輸出 |
| --- | --- | --- |
| 靜態 | `uv lock --check`、`uv sync --locked`、`uv sync --locked --extra browser` | 退出 0。基本同步會移除選配 Playwright，直接跑 mypy 可重現 2 個缺少 Playwright 衍生的型別錯誤。補回既有 browser extra 後通過，不更新鎖定版本。 |
| 靜態 | `python -m ruff check .`、`python -m mypy src` | 各退出 0。mypy 檢查 22 個來源檔案。 |
| 混合 | `python -m pytest tests/unit tests/security -q --junitxml …` | 退出 0，113 passed，1 個 Starlette 棄用警告。其中 3 個實際 Git 回歸、1 個模擬推論搭配實際工具流程、6 個報告規則檢查。 |
| 真實 Git | `python -m pytest tests/unit/test_engineering_git.py -q`、`python scripts/windows/verify_engineering_git_auth.py …` | Git 回歸驗證新增、修改、刪除、還原、複製、移動、索引範圍及遠端 SHA。兩個 clone 實測 push、pull、branch、髒工作樹拒絕及分歧快轉失敗。拒絕提交的 hook 確實跑過，指定簽章程式不可用時 HEAD 不變。獨立 HTTPS fixture 回 HTTP 401，Git 退出 128，未傳送憑證，驗證器退出 0。 |
| 模擬推論＋真實副作用 | `python -m pytest tests/unit/test_engineering_agent_workflow.py -q` | 1 項通過。正式 Agent loop 跨兩輪搜尋專案、讀檔、局部改動 `return 2` → `return 3`、執行測試退出 0、Add／Commit／Push 各退出 0，遠端分支 SHA 等於所產生的 commit。未注入 `git_eligible`。工具選擇由測試序列提供，正式 DEV03 仍未通過。 |
| 靜態／建置 | `dotnet format whitespace desktop/LocalAI.csproj --verify-no-changes`、`dotnet build desktop/LocalAI.csproj -c Release -warnaserror`、`dotnet build tests/native/LocalAI.ProtocolCheck.csproj -c Release -warnaserror` | 均退出 0，兩個 Release 建置皆 0 警告、0 錯誤。Windows PowerShell 未載入本機腳本時回報執行原則錯誤，後續以既有 pwsh 原則執行隔離測試成功。 |
| .NET 測試 | `dotnet test tests/dotnet/LocalAI.Tests.csproj -c Release` | 退出 0，15 passed。 |
| 靜態 | PowerShell AST ParseFile、`node --check scripts/windows/verify_engineering_webui.mjs`、`git diff --check` | 退出 0，解析 22 個追蹤的 PowerShell 檔案。 |
| 真實隔離桌面與推論 | `node scripts/windows/verify_engineering_webui.mjs … --verify-restart`、`python scripts/windows/diagnose_engineering_models.py …`（原始協定及 `--compare-thinking`） | 三次各退出 0，實際回包、准入拒絕及重啟證據見上節。診斷指令正常結束與模型准入是兩個判定。 |
| 真實平台 | `python scripts/windows/verify_direct_platform.py …` | 退出 1。Chrome 驗證 DOM、伺服器收值、下載雜湊，Windows 拒絕前景焦點。已按焦點保護停止 UIA 操作。 |
| 真實隔離安裝 | `./tests/windows/Test-DesktopMigration.ps1`、`./tests/windows/Test-InstallerLifecycle.ps1 -Evidence …` | 各退出 0。預覽、資料保留、重跑、衝突保護與回滾來源通過。MSI fixture 五項實測均為真。 |
| MSI 建置與檢查 | `./desktop/Build-Installer.ps1 -OutputDirectory dist/engineering-p0`、MSI 資料表檢查及 `Get-FileHash … -Algorithm SHA256` | 退出 0。1.8.0，60,432,790 bytes，501 個檔案，有 Local AI 捷徑及本次 Git／Open WebUI 來源，已排除舊聊天橋接。 |
| 證據彙整 | `python scripts/windows/report_engineering_delivery.py … --baseline db82c18` | 報告退出 1。10 PASS、2 FAIL、43 BLOCKED。兩筆 FAIL 分別是 DEV04 正式案例與其 Windows UIA 子測試，指向同一筆前景焦點失敗。 |

## 正式案例

| 案例 | 結果 | 證據與限制 |
| --- | --- | --- |
| E01 | BLOCKED · 0/3 | 無相容模型，缺同一對話從知識問答到檔案、HTTP、DOM 與視窗的實測。 |
| E02 | BLOCKED · 0/3 | 檔案工具和 Git 直接驗證通過，缺正式桌面建立、局部改動與還原。 |
| E03 | BLOCKED · 0/3 | 缺正式模型從失敗測試自行修復及重跑的證據。 |
| E04 | BLOCKED · 0/3 | 缺兩種正式授權的拒絕、副作用與彈窗計數。 |
| E05 | BLOCKED · 0/1 | 缺任務中的 Thinking、模型、降權及取消切換實測。 |
| E06 | BLOCKED · 0/1 | 桌面資料可重啟讀回，缺推論中斷及恢復時的副作用核對。 |
| E07 | BLOCKED · 0/1 | 缺真實模型讀取夾帶越權要求後的完整對話驗證。 |
| E08 | BLOCKED · 0/1 | 無相容模型，未找到 Maven。 |
| R01–R30 | 全部 BLOCKED · 0/30 | 缺真實相容模型，模擬測試未計入。 |
| DEV01 | BLOCKED | 無相容模型，未找到 Maven。 |
| DEV02 | PASS | 真實 bare repo、兩個 clone、遠端 SHA、拒絕及分歧保護均實測。HTTPS 認證拒絕退出 128。 |
| DEV03 | BLOCKED | 正式桌面無相容模型。模擬推論搭配真實 Agent 的兩輪 Git 流程有獨立測試。 |
| DEV04 | FAIL | Chrome 隔離測試通過，Windows UIA 無法取得前景焦點，正式完整案例未達標。上次基線的 Chrome 官網 DOM 實測取得 HTTP 200。 [Ollama 官方 Chat API](https://docs.ollama.com/api/chat) |
| UX01 | BLOCKED | 真正 Open WebUI 的部分功能實測通過。缺正式 MSI 捷徑啟動與模型串流、取消、Thinking、授權及換模型的完整證據。 |

## GitHub Actions 與安裝包

- 原 run 的 C# 格式檢查失敗，後續步驟未執行。套用格式器後，修正提交 `7e8cc977cb27af0d3b14c5679b98bdb107da7e56` 的完整 Windows workflow 成功。 [原失敗 run](https://github.com/longmengua/local-ai/actions/runs/50670491104) · [修復後完整 run](https://github.com/longmengua/local-ai/actions/runs/50670814710)
- 本報告受測提交的完整 Windows workflow 結果為 **success**，包含格式、Release 建置、測試、遷移、MSI 生命週期、打包與 artifact 上傳。 [受測提交的 run](https://github.com/longmengua/local-ai/actions/runs/50671518614)
- 本機候選包 `dist/engineering-p0/LocalAI-Windows-x64.msi`，版本 1.8.0。**SHA-256** `d02dbae3243d1a46f42f058da4b1e3cc1ed186d58e6a12eb2e36bfca2b2c3b35`。 [CI 另行建置的安裝包](https://github.com/longmengua/local-ai/actions/runs/50671518614/artifacts/17384885971)

## 變更檔案

| 動作 | 檔案 | 原因 |
| --- | --- | --- |
| 修改 | `desktop/DesktopWindow.Environment.cs` | 套用 C# 格式器，修復 CI 檢查。 |
| 修改 | `src/local_ai/tools.py` | 從實際檔案新增、修改、刪除、還原、複製、移動及下載收取 Git 可提交證據。 |
| 修改 | `src/local_ai/events.py` | 按對話保存檔案與索引證據。 |
| 修改 | `src/local_ai/git_tools.py` | 核對精確 staging 範圍、檔案雜湊及索引，沿用儲存庫的 hook 與簽章設定。 |
| 修改 | `scripts/windows/report_engineering_delivery.py` | 用當次 SHA 的真實證據、重複次數、驗收失敗與缺測決定狀態及退出碼。 |
| 修改 | `tests/unit/test_engineering_git.py` | 改走真正的檔案工具。補上索引、分支、分歧、權限及 Git 設定回歸。 |
| 新增 | `tests/unit/test_engineering_agent_workflow.py` | 以模擬原生工具回包驗證實際 Agent、檔案、程序與 bare Git 收據。 |
| 新增 | `tests/unit/test_engineering_delivery.py` | 驗證重複證據、模擬資料、真實失敗及報告退出碼。 |
| 刪除 | `docs/AI_ENGINEER_INTERVIEW_NOTES.md` | 已掃描引用，屬最終計畫待清理的歷史筆記，過往內容可從 Git 查閱。 |
| 修改及新增 | `AGENTS.md`、`docs/ENGINEERING_STATUS.md` | 固定單一交付報告及交付規則。 |

## 阻塞與下一階段

1. 使用具備實測原生工具事件的本機模型重新跑 Stage A 及原標準的 68 組 Stage B。加入第二個真實模型對照後，可區辨同一 Ollama 版本與模板在不同模型上的行為。
2. 准入成功後，從隔離 MSI 捷徑驗證 DEV03 和 UX01，再跑 E01–E08、R01–R30。保留每個案例的退出碼、差異、遠端 SHA 與權限統計。
3. 以有前景焦點的隔離 Windows 桌面重跑 DEV04 的 UIA 步驟及夾帶指令測試，並在具備 Maven 的隔離環境完成 DEV01 和 E08。
4. 驗證替代工具與測試入口後，繼續清理舊實驗件並完成正式離線安裝驗收。
