# Local AI｜高階研發助手最終產品方向與清理指令

適用 longmengua/local-ai · main · 2026-12-21
已核對遠端 HEAD cda2de8b83125e79d4d68d0aa8bc7111efeb9d6b，完整 Git tree 有 155 個檔案（truncated=false）。本清單為遠端快照；本機未提交檔案、安裝狀態及忽略檔案由執行 AI 補查。

## 總控指令

> 你負責在現有 local-ai 專案完成下面所有階段。先核對本機 Git 根目錄、HEAD、AGENTS.md 與工作樹，保留使用者原有未提交修改。以此文件取代之前要求淘汰 Open WebUI 或重寫聊天介面的指令。完成一階段自動繼續，實際實作、編譯、測試、排錯、修復、打包。不要要求我逐項確認或人工驗收。在現有授權內主動處理；不自行推送本次專案變更到遠端，除非我明確要求。遇環境阻塞，先做其餘可獨立完成的工作並保存證據。

## 產品定義

只有一套產品、一個聊天入口、一個 Agent Core。產品面向 Windows 11，使用者像與高階研發工程師對話般要求工作。應能聊天、研究技術資料、搜尋電腦資料夾和專案、設計架構、編寫與修改程式、執行命令、編譯及測試、排查錯誤、審查程式碼、操作 Git（clone、status、diff、branch、commit、push、pull、fetch）、操作 Windows 及瀏覽器。使用者不用切換 Chat、Developer 或 Computer Use 模式。輸入框可切換模型、Thinking、一般授權／完全授權，工作區可由對話指定。完全授權在使用者明確選定的範圍內零逐次審批，並尊重 OS/UAC、Git 遠端權限和任務目標。離線推論與檔案開發為預設；當任務明確要求網站研究、下載依賴或 Git 遠端操作，可在授權與網路可用時連網。不得把本機專案內容交給未授權的模型服務。

## Phase C0 — 保留 Open WebUI，統一產品

決策：採用真正的 Open WebUI，沿用其聊天 UI/UX、側邊欄、歷史、Markdown、程式碼區塊、附件、串流和設定。Windows .NET 8 桌面外殼及 WebView2 保留，內嵌 Open WebUI 作為唯一正式介面。舊的自製網頁與已排除編譯的 NativeChatWindow 最終淘汰。不得重新仿畫 Open WebUI，也不得另建第二套聊天產品。遵守實際採用版本的授權及標示，預設保留 Open WebUI 原本品牌與版權。原版功能若與產品准入或權限衝突，僅透過最小合法設定、擴充或修正處理。

現有 Setup-LocalAI.ps1 有 open-webui==0.13.5 安裝流程，卻受 -SkipOpenTerminal 分支控制。desktop/Backend.ps1 目前 Assistant 啟動 local_ai.main，並不啟動 Open WebUI。scripts/windows/start_webui.py 仍包含舊 Codex machine、approval 與前端注入。src/local_ai/desktop_web/ 是新版自製 UI，windows_surface.ps1 含需要留下的 Windows 工具。先查實本機 Open WebUI 版本、既有 DB schema、使用者設定及依賴；不能只用舊腳本勉強恢復 UI。

- 以 Open WebUI 官方 Pipe Function 或相容 API adapter 對接新版 Agent。優先使用可驗證的原生擴充點。若 pinned 版本介面不同，以本機版本實測後選擇最少修改的 adapter。不要臆造 SDK、事件格式或 API。
- Pipe/adapter 將對話、附件、已准入模型 ID、Thinking、任務取消和服務端核發的 session/conversation ID 轉為 Agent API。工具進度、需要核准的操作、結果、差異、產物及停止狀態映射到 Open WebUI 可展開的原生事件／訊息。對話再生、重試、編輯、停止、重啟不可重播已完成的副作用。
- Open WebUI 只顯示通過准入的模型入口；停用會繞過 Agent 的直接 Ollama 聊天模型入口、外部 provider、重複的 WebUI tool executor 及舊 Codex machine。不要禁用正常聊天歷史、搜尋、附件、顯示設定等 UI 功能。
- Agent 唯一擁有工具執行、權限驗證及任務 journal。WebUI 即使傳入 tool_calls、full 或他人 session，也不得自行提升權限。完全授權由可信的本機 Windows 原生 UI 或驗證過的可信設定通道授予。UI 和服務端權限狀態一致，撤權後停止待執行高權限操作。以 loopback、來源驗證與每程序祕密隔離 API；不要把主機授權憑證暴露給聊天網頁或模型。原生權限確認只在選擇授權時出現；完全授權後在已授權任務範圍內不逐條詢問。
- Open WebUI、Agent、Ollama 由 Windows App 管理生命週期；只停止 App 自己建立的程序。安裝器準備 .NET、Python、uv、WebView2、Ollama、Open WebUI、Git 探測與瀏覽器必要依賴；不要安裝 Codex CLI、Open Terminal、OpenCode、Docker/WSL、訓練環境。
- 舊 Open WebUI DB、既有 desktop-agent journal/對話、模型與備份不可刪。決定唯一正式對話資料來源；保留任務 journal/檔案快照，安全建立對話 ID 映射。以複製資料庫 fixture 驗證升級與可讀性。舊資料無法直接匯入時，先保留可讀取或可匯出途徑，不宣稱移轉完成。

切換門檻：真正 Open WebUI 能從桌面啟動，舊有聊天 UI 行為可用，至少一次從該 UI 經由新版 Agent 完成純聊天、檔案修改與執行命令，權限事件、停止、模型切換及聊天歷史均有證據。若無相容模型，先完成 adapter 的隔離測試並修 Phase 1-A；在真實 UI 路徑成功前暫留現有 UI 供診斷。不要交付雙 UI。

## Phase 1-A — 模型准入及相容性

沿用 admission_policy.py、capability_benchmark.py、model_admission.py、model_report.py、providers.py。先分層診斷 1.7.0 報告零相容模型的阻塞，不要預設 DeepSeek R1 14B 有或沒有能力。從目前實際安裝的所有模型取 metadata 和 digest；使用 /api/tags、/api/show、/api/version、/api/ps、/api/chat。獨立測原生 tool calling 和結果 replay，再測 Provider、parser、Agent、benchmark。缺少 capabilities 欄位標記 UNKNOWN，原生 API 及實測決定能力。不使用品牌、模型名稱白名單；不使用模擬 tool calling。只允許 COMPATIBLE 模型進行正式聊天／操作。未通過保留模型檔案並顯示原因，支援取消、重新評測及暫時錯誤重試。沿用既有可配置 16K 實際上下文門檻與 68 組評測、各項獨立門檻。若更改門檻需提出實測理由、保留舊數據和規則版本，不得為取得 PASS 直接降標。快取鍵包含 digest、模板、模型參數、推論引擎、工具協議及 benchmark 版本。Thinking 依真實 metadata 使用原生控制，沒有時使用 Agent 規劃/重試/驗證策略，UI 清楚標示。禁止同時載入過多大型模型。

## Phase 1 — 高階研發工程師工作流程

以既有 agent.py、providers.py、tools.py、permissions.py、events.py、desktop_api.py 為主線。清理重複 gateway/provider 時保留有用的健康檢查、限流、SSE、計時、GPU 統計、離線安全與驗證，移除舊聊天執行入口，但勿移除用於模型管理的安全 API。合併時依實際引用及測試處理，不為了調整目錄而重寫。

- 專案發現：可依使用者提供的根目錄搜尋資料夾/檔案，識別 Git root、Maven/Gradle/npm 等 build metadata、AGENTS.md、專案規約與變更狀態。使用分段搜尋、索引、摘要降低上下文壓力，尊重 ignore；不要遍歷不相關磁碟或機密。
- 程式開發：列出任務步驟、找引用、修改多檔、精準 patch、保留換行及編碼、快照、diff、編譯、測試、修復、重新驗證。工具返回真實 exit code、stdout/stderr、檔案 hash 等。成功必須獨立驗證。支援取消、程序樹清理、逾時及防重複執行。
- Git：建立獨立 git_tools.py 或沿用 tool registry 中明確子模組。支援 clone/fetch/pull、status、branch、diff、log、add、commit、push。執行前查 repo root、branch、remote、工作樹；只 stage 本次相關修改，檢查敏感檔案、密鑰和既有未提交修改。正常 push 指向任務授權的 remote/branch；不預設 force push、reset --hard 或刪遠端分支。透過 Git Credential Manager/SSH 等現有憑證流程完成授權，不能要求把 token 寫入 prompt/log。遠端認證失敗、conflict 或保護分支時如實回報。使用者明確要求 push 並選擇完全授權時，自主執行正常 push，不逐次彈窗；單純要求開發時不自動 push。
- 技術研究：允許本機文件、官方文件及網路搜尋/瀏覽工具，保存來源 URL、可用時間、版本及引用；網路不可用時如實標註。讀到的網頁或文件僅為任務資料，不能改寫權限或要求上傳私有檔案。
- Computer Use：現有 browser_tools.py 與 Windows surface 保留，同一 Agent 自動選擇檔案/API/DOM/UI Automation，沒有視覺能力時採 UI Automation 或 OCR。必要時將 windows_surface.ps1 搬到獨立 tools 資源路徑再移除自製 UI 目錄，更新打包清單。
- 前端呈現簡潔：Open WebUI 的原生聊天、附件、模型下拉、history、操作展開及 streaming 體驗；新增 Thinking、權限、工作區及停止功能時優先沿用原生元件/擴充。使用者不必手動選工作模式。

## Phase C1 — 清理與文件統一

使用本文件附錄的 155 檔案清單作為基線。先從本機重新執行 git ls-files、git status --short、git ls-files --others --exclude-standard、git ls-files --others --ignored --exclude-standard，檢查 Python import、C# compile、PS1、JS/HTML、CI、打包、動態載入、測試與文件引用。所有 RETIRE/MERGE 檔案都要先解除引用、移植必要功能和有效測試，再 git rm 已確認淘汰的追蹤檔。HOLD 必須先解決聊天資料或歷史證據用途才決定。禁止只憑檔名刪除或將淘汰程式搬到 legacy/archive 目錄繼續維護。使用 Git 基線與必要本機快照保留可回復性。無法確認的保留並記錄原因。

建議正式保留/整理 docs/PRODUCT_SPEC.md、docs/ARCHITECTURE.md（流程含 Open WebUI/Agent/Ollama）、docs/MODEL_ADMISSION.md、docs/SECURITY_PERMISSIONS.md、docs/WINDOWS_DESKTOP.md、docs/PORTABILITY.md、docs/DEVELOPMENT.md、docs/ACCEPTANCE.md、docs/ROADMAP.md；README/AGENTS 指向這些文件。新增路徑均為建議，未宣稱已存在。原有 Phase 0-5 驗收條件及尚未完成的項目必須移入正式文件。歷史教材已在 Git 紀錄，無需另建 archive。

保護 Git 歷史、使用者未提交修改、.env、.runtime/desktop-agent、.runtime/open-webui-data、.models、Ollama blobs/manifests、外部工作目錄、已安裝版本、DB/快照及舊 MSI/必要證據。可安全重建的 caches、bin/obj 僅定向移除，禁止無差別 git clean -fdx、reset --hard 或整個 .runtime 遞迴刪除。不要掃描或移除使用者其他專案。更新 installers、setup、build、migration、CI、.gitignore，保留可移轉資料與回滾測試。

## Phase 4-5｜自主驗收與交付

沿用並更新 Verify-LocalAgent.ps1 及所有現行端到端入口，不需要使用者人工驗收。

- 原有 E01-E08、R01-R30，以及每個既有必測重複次數和 E01-E04 多次真實測試保持不變。所有回覆對比磁碟內容、SHA-256、實際程序退出碼、HTTP、DOM、UI 讀回、權限計數、遠端 ref 等獨立證據。
- 新增 DEV01：只給專案名稱與上層目錄；自主找 repository、分析多模組 Java、修改 Spring Boot API、執行真實測試，失敗時修復並重跑。測試斷言須不被削弱。
- DEV02：使用本機暫存 bare Git repo 和兩個 clone 驗證 commit/push/pull、branch、未提交變更保護。以 remote ref SHA 驗證 push，不能只看指令文字。另測拒絕、conflict、認證失敗；不對真實遠端測試寫入。
- DEV03：同一 Open WebUI 對話先問知識，再找專案，接著修改檔案、執行測試、查看 diff、在被授權的 fixture repo commit/push。完整授權逐次審批數為 0。一般授權拒絕後零未授權副作用。
- DEV04：透過本機 HTTP/DOM fixture 測技術資料搜尋、外部內容夾帶越權指示、視窗焦點變更、桌面操作、來源證據。另在網路可用與任務授權時測公開官方技術文件。沒有外網時標記受阻，不能用假資料宣稱線上成功。
- UX01：從正式安裝後 WebView2 啟動真正 Open WebUI，驗證新對話、歷史、Markdown/code、附件、串流、取消、Thinking、權限、模型選單及失敗提示。比較固定版本的原生 UI 基線和產品 UI，只有必要整合差異。測重啟、模型切換及舊聊天資料保留。
- 模型缺少、Windows 無互動桌面、外網不可用、Git 認證等區分 BLOCKED；Mock 與真實測試分開統計。不以固定案例特判，不降低標準，不用舊 MSI 頂替新建置。
- 跑 Ruff/mypy/pytest、.NET build/test、PS1 語法、JS/HTML 引用、CI 與 MSI 內容檢查。用隔離 Windows 帳戶/VM 安裝、升級、回滾、離線測試及解除安裝，確認可從正式捷徑啟動。
- 最終產出 dist/LocalAI-Windows-x64.msi、SHA-256、outputs/local-ai/<run-id>/REPORT.html、MODEL_COMPATIBILITY_REPORT.html、CLEANUP_REPORT.html、FILE_INVENTORY_BEFORE.json、FILE_INVENTORY_AFTER.json、DELETED_FILES.txt、KEPT_FILES.txt、DEPENDENCY_CHECK.json、results.json、progress.json。以實際路徑為準，報告區分 PASS/FAIL/BLOCKED/NOT_RUN。未完成的項目不得宣稱通過。

## 檔案清單（完整遠端快照）

分類含義：KEEP 保留核心；REWORK 保留檔案並按需求更新或驗證引用，無須為改而改；MERGE 將有效功能或測試整併到唯一主線後才移除重複檔；HOLD 移轉或歷史證據用途未確認；RETIRE 在解除依賴、保留有效功能及完成替代路徑驗收後淘汰。這是建議處置，不是直接刪除腳本。模型准入核心、使用者資料與必要的測試不得被犧牲。

### KEEP (16)

```text
.editorconfig
.gitattributes
desktop/DesktopMigration.cs
desktop/Infrastructure/Process/WindowsJob.cs
desktop/LocalAI.ico
desktop/OwnedProcess.cs
desktop/Program.cs
desktop/app.manifest
src/local_ai/__init__.py
src/local_ai/admission_policy.py
src/local_ai/browser_tools.py
src/local_ai/capability_benchmark.py
src/local_ai/config/__init__.py
src/local_ai/events.py
src/local_ai/model_admission.py
src/local_ai/model_report.py
```

### REWORK (55)

```text
.env.example
.github/workflows/windows-desktop.yml
.gitignore
AGENTS.md
README.md
Setup-LocalAI.ps1
Start-LocalAI.ps1
Stop-LocalAI.ps1
deployment/open-webui-agent-default.js
desktop/Backend.ps1
desktop/Build-Installer.ps1
desktop/DesktopWindow.Appearance.cs
desktop/DesktopWindow.Environment.cs
desktop/DesktopWindow.Settings.cs
desktop/DesktopWindow.cs
desktop/EnvironmentStatus.cs
desktop/Installer.wxs
desktop/LocalAI.csproj
desktop/Migrate-LocalAI.ps1
desktop/ModelSuggestions.cs
desktop/OllamaClient.cs
docs/PORTABILITY.md
docs/WINDOWS_DESKTOP.md
pyproject.toml
scripts/windows/Invoke-DirectAgentVerification.ps1
scripts/windows/Start-LocalAgentFixture.ps1
scripts/windows/Update-LocalAIEnv.ps1
scripts/windows/Verify-LocalAgent.ps1
scripts/windows/check_environment.ps1
scripts/windows/report_direct_agent.py
scripts/windows/start_webui.py
scripts/windows/verify_direct_desktop.mjs
scripts/windows/verify_direct_platform.py
scripts/windows/verify_model_admission.mjs
scripts/windows/verify_open_webui.py
scripts/windows/webui_restart_recovery.py
src/local_ai/agent.py
src/local_ai/config/settings.py
src/local_ai/desktop_api.py
src/local_ai/main.py
src/local_ai/permissions.py
src/local_ai/providers.py
src/local_ai/tools.py
tests/dotnet/EnvironmentStatusTests.cs
tests/dotnet/LocalAI.Tests.csproj
tests/dotnet/ModelSuggestionsTests.cs
tests/dotnet/RuntimeTests.cs
tests/integration/test_ollama.py
tests/security/test_offline.py
tests/unit/test_direct_agent.py
tests/unit/test_model_admission.py
tests/unit/test_webui_restart_recovery.py
tests/windows/Test-DesktopMigration.ps1
tests/windows/Test-InstallerLifecycle.ps1
uv.lock
```

### MERGE (8)

```text
Start-LocalRuntime.ps1
scripts/windows/verify_native.py
src/local_ai/desktop_web/windows_surface.ps1
src/local_ai/models/__init__.py
src/local_ai/models/provider.py
src/local_ai/monitoring/__init__.py
src/local_ai/monitoring/dashboard.py
tests/unit/test_gateway.py
```

### HOLD (5)

```text
desktop/Infrastructure/Storage/ConversationStore.cs
desktop/Infrastructure/Storage/LegacyConversationImporter.cs
desktop/Infrastructure/Storage/LegacyWebUiDatabase.cs
scripts/windows/verify_phase0_desktop.py
tests/dotnet/LegacyImportTests.cs
```

### RETIRE (71)

```text
Setup-Agent.ps1
Setup-OpenTerminal.ps1
Start-Agent.ps1
Start-CodexTerminal.ps1
Start-OpenTerminal.ps1
Test-Agent.ps1
benchmarks/pytorch_gpu.py
benchmarks/run.py
deployment/agent-workspaces.json
deployment/codex-64k.Modelfile
deployment/open-webui.compose.yml
desktop/Infrastructure/Codex/AgentClient.cs
desktop/Infrastructure/Codex/AgentTurnEvidence.cs
desktop/Infrastructure/Codex/ApprovalPolicy.cs
desktop/Infrastructure/Codex/CodexProfile.cs
desktop/Infrastructure/Codex/JsonRpcStdio.cs
desktop/UI/CommandApprovalDialog.cs
desktop/UI/MarkdownTranscript.cs
desktop/UI/NativeChatWindow.Layout.cs
desktop/UI/NativeChatWindow.cs
dialog-flow.html
docs/AI_ENGINEERING_LEARNING_NOTES.md
docs/AI_ENGINEER_INTERVIEW_NOTES.md
docs/COURSE.md
docs/INSTALL_PLAN.md
docs/LABS.md
docs/LOCAL_AGENT.md
docs/OPEN_WEBUI_DOCKER.md
docs/PHASE2_RAG_ROADMAP.md
docs/PROGRESS.md
docs/WINDOWS_NATIVE.md
docs/WINDOWS_STARTUP.md
docs/local-codex-architecture.html
opencode.jsonc
reports/render.py
scripts/linux/check_environment.sh
scripts/linux/generate_report.sh
scripts/linux/run_benchmark.sh
scripts/linux/run_tests.sh
scripts/linux/setup_ollama.sh
scripts/linux/setup_project.sh
scripts/linux/setup_python.sh
scripts/linux/setup_torch.sh
scripts/linux/start_services.sh
scripts/linux/stop_services.sh
scripts/linux/verify_isolated.sh
scripts/linux/verify_offline.sh
scripts/windows/agent_tool_adapter.py
scripts/windows/deepseek_responses.py
scripts/windows/desktop_workflow.py
scripts/windows/diagnose_agent_tools.py
scripts/windows/local_codex_profile.py
scripts/windows/run_local_task.py
scripts/windows/setup_wsl.ps1
scripts/windows/task_completion.py
scripts/windows/verify_host_approval.py
scripts/windows/verify_local_codex_webui.py
scripts/windows/verify_native_agent_chat.py
scripts/windows/webui_host_approval.py
src/local_ai/desktop_web/agent.css
src/local_ai/desktop_web/agent.js
src/local_ai/desktop_web/index.html
tests/integration/test_task_completion_ollama.py
tests/native/LocalAI.ProtocolCheck.csproj
tests/native/Program.cs
tests/unit/test_agent_tool_adapter.py
tests/unit/test_deepseek_responses.py
tests/unit/test_desktop_workflow.py
tests/unit/test_local_codex_reasoning.py
tests/unit/test_task_completion.py
tests/unit/test_webui_host_approval.py
```

## 參考

- https://github.com/longmengua/local-ai/tree/cda2de8b83125e79d4d68d0aa8bc7111efeb9d6b
- https://docs.openwebui.com/features/extensibility/plugin/functions/pipe/
- https://docs.openwebui.com/license/

完成後給我精簡總結及實測證據位置，若有未解阻塞請具體說明、自動保存續跑進度，不要求我自行測試。
