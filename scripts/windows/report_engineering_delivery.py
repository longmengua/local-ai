"""Publish the final-plan evidence without claiming unavailable end-to-end passes."""
import argparse
import json
import os
import subprocess
from datetime import UTC, datetime
from hashlib import file_digest
from html import escape
from pathlib import Path


def load(path, default=None):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        return default


def dump(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def git(repo, *args):
    return subprocess.check_output(["git", "-c", "core.quotepath=false", *args], cwd=repo).decode("utf-8").splitlines()


def html(path, title, body):
    style = ("body{font:16px/1.65 system-ui;color:#193146;max-width:980px;margin:3rem auto;padding:0 1.25rem}"
             "table{border-collapse:collapse;width:100%}td,th{padding:.5rem .65rem;text-align:left;border-bottom:1px solid #ccd8e3}"
             ".FAIL{color:#9f231c}.BLOCKED{color:#894b02}.PASS{color:#126353}code{overflow-wrap:anywhere}")
    path.write_text(f'<!doctype html><html lang="zh-Hant"><meta charset="utf-8"><title>{escape(title)}</title>'
                    f'<style>{style}</style><main><h1>{escape(title)}</h1>{body}</main></html>', encoding="utf-8")


def link(output, label, target):
    if not target.exists():
        return ""
    rel = Path(os.path.relpath(target, output)).as_posix()
    return f'<a href="{escape(rel, quote=True)}">{escape(label)}</a>'


def report(repo, output, desktop, msi):
    output.mkdir(parents=True, exist_ok=True)
    trial = load(desktop / "open-webui-real.json", {})
    platform = load(output / "platform/platform.json", {})
    install = load(output / "installer-lifecycle.json", {})
    diagnostics = load(output / "native-model-diagnostics.json", {})
    thinking = load(output / "native-thinking-diagnostics.json", {})
    authentication = load(output / "git-auth.json", {})
    public_docs = load(output / "official-doc-browser.json", {})
    cases = []

    def record(key, status, description, evidence=None):
        cases.append({"id": key, "status": status, "description": description, "evidence": evidence})

    record("C0-ASSETS", "PASS" if trial.get("native", {}).get("upstreamAssets") else "NOT_RUN",
           "隔離 WebView2 載入 Open WebUI 原生前端及登入後的歷史端點。", "open-webui-real.json")
    record("C0-ADMISSION-GATE", "PASS" if trial.get("directModelStatus") == trial.get("legacyOllamaStatus") == 403 else "NOT_RUN",
           "未准入模型與舊 Ollama 入口被拒絕。", "open-webui-real.json")
    storage = trial.get("storage", {})
    if storage:
        record("C0-STORAGE", "PASS" if storage.get("persistedChat") and storage.get("attachmentReadback")
               and storage.get("sessionBound") and storage.get("nonexistentChatStatus") == 404 else "FAIL",
               "Open WebUI 實際建立及讀回對話、上傳及下載附件，並核對對話識別碼映射。", "open-webui-real.json")
    if storage.get("restartReadback"):
        state = storage["restartReadback"]
        record("C0-RESTART", "PASS" if all(state.values()) else "FAIL",
               "重開隔離桌面後，讀回同一對話、附件及原 Agent 對話映射。", "open-webui-real.json")
    if public_docs.get("verified"):
        record("DEV04-PUBLIC-DOCS", "PASS", "本機 Chrome 工具從公開官方文件讀回 DOM 並記錄來源與時間。",
               "official-doc-browser.json")
    record("C0-POSITIVE", "BLOCKED", "缺通過模型，純聊、檔案、命令、原生核准與取消無正式端到端證據。")
    record("1-A-PROBE", "PASS" if diagnostics.get("models") else "NOT_RUN",
           "比較原始 Ollama 串流、Provider 解析及工具結果回送。模擬工具事件回送另有標示。", "native-model-diagnostics.json")
    record("1-A-FULL", "BLOCKED", "本機唯一模型未通過原生工具快速檢測，68 組評測依原規則未開始。")
    if thinking.get("models"):
        trials = [row for model in thinking["models"] for row in model["result"]]
        matched = sum(bool(row.get("parameters_match")) for row in trials)
        record("1-A-THINKING", "PASS", f"實際切換 Thinking，共 {len(trials)} 次，符合原生工具參數的事件為 {matched} 次。",
               "native-thinking-diagnostics.json")
    for key, description in {
        "DEV01": "Maven 及相容模型缺失，無法驗收 Spring Boot 完整工作流程。",
        "DEV03": "缺相容模型，未取得同一 Open WebUI 對話的開發流程及零審批證據。",
        "DEV04": "獨立 Chrome DOM 與本機下載通過。真實模型研究、外部內容測試和視窗焦點未完成。",
        "UX01": "隔離桌面可啟動真正 Open WebUI。正式捷徑、相容模型工具與完整離線操作未驗收。",
    }.items():
        record(key, "BLOCKED", description)
    git_log = output / "git-fixture.log"
    git_passed = git_log.exists() and "passed" in git_log.read_text(encoding="utf-8-sig")
    record("DEV02", "PASS" if git_passed and authentication.get("status") == "PASS" else "BLOCKED",
           "隔離 bare repo 與兩個 clone 驗證 commit、push、pull、branch、分歧拒絕及遠端 SHA。"
           "隔離 HTTPS 401 核對 Git 退出碼並確認未提交憑證。", "git-auth.json")
    for number in range(1, 9):
        record(f"E{number:02}", "BLOCKED", "保留原驗收斷言與重複次數。缺相容模型，正式流程未執行。")
    for number in range(1, 31):
        record(f"R{number:02}", "BLOCKED", "缺相容模型，未執行正式隨機桌面工作。")
    for key, value in platform.items():
        record(key, value["status"], value.get("reason") or "獨立 Chrome DOM、伺服器收值與下載雜湊。",
               "platform/platform.json")
    if install:
        record("MSI-LIFECYCLE", "PASS" if all(install.values()) else "FAIL",
               "隔離產品代碼安裝、升級、中途失敗回滾、解除安裝及測試資料保留。", "installer-lifecycle.json")
    else:
        record("MSI-LIFECYCLE", "NOT_RUN", "新來源的隔離 MSI 安裝驗收證據尚未收集。")
    checksum = None
    if msi.is_file():
        with msi.open("rb") as stream:
            checksum = file_digest(stream, "sha256").hexdigest()
    else:
        record("MSI-BUILD", "NOT_RUN", "找不到 1.8.0 安裝候選檔。")
    paths = sorted(set(git(repo, "ls-files")) | set(git(repo, "ls-files", "--others", "--exclude-standard")))
    changes = git(repo, "diff", "--name-status", "HEAD")
    deleted = [line.split("\t", 1)[1] for line in changes if line.startswith("D\t")]
    dump(output / "FILE_INVENTORY_AFTER.json", {"head": git(repo, "rev-parse", "HEAD")[0], "paths": paths,
                                               "changes": changes, "untracked": git(repo, "ls-files", "--others", "--exclude-standard")})
    (output / "DELETED_FILES.txt").write_text("\n".join(deleted) + "\n", encoding="utf-8")
    (output / "KEPT_FILES.txt").write_text("\n".join(paths) + "\n", encoding="utf-8")
    checks = load(output / "DEPENDENCY_CHECK.json", {})
    packages = "、".join(f"{key} {value}" for key, value in checks.items())
    counts = {key: sum(item["status"] == key for item in cases) for key in ("PASS","FAIL","BLOCKED","NOT_RUN")}
    verdict = "驗收有失敗，候選版未達正式交付" if counts["FAIL"] else "必要案例仍缺證據"
    dump(output / "results.json", {"verdict": verdict, "counts": counts, "cases": cases,
                                  "artifact": str(msi), "sha256": checksum, "fully_approved_popup_count": None,
                                  "dependency_checks": checks})
    dump(output / "progress.json", {"checked_at": datetime.now(UTC).isoformat(), "verdict": verdict,
                                   "resume": "pwsh -File scripts/windows/Verify-LocalAgent.ps1 -Suite All -BuildInstaller",
                                   "pending": [item["id"] for item in cases if item["status"] != "PASS"]})
    report_links = "　".join(filter(None, [
        link(output, "模型相容性", output / "MODEL_COMPATIBILITY_REPORT.html"),
        link(output, "清理清單", output / "CLEANUP_REPORT.html"),
        link(output, "模型診斷", output / "native-model-diagnostics.json"),
        link(output, "Thinking 實測", output / "native-thinking-diagnostics.json"),
        link(output, "Git 認證拒絕", output / "git-auth.json"),
        link(output, "官方文件 DOM 證據", output / "official-doc-browser.json"),
        link(output, "Git 隔離工作流", output / "git-fixture.log"),
        link(output, "實際 Open WebUI 證據", desktop / "open-webui-real.json"),
        link(output, "結果 JSON", output / "results.json"),
        link(output, "安裝候選檔", msi),
        link(output, "SHA-256", msi.with_suffix(".msi.sha256")),
    ]))
    rows = "".join(f"<tr><td>{escape(item['id'])}</td><td class={item['status']}>{item['status']}</td>"
                   f"<td>{escape(item['description'])}</td></tr>" for item in cases)
    html(output / "REPORT.html", "Local AI 1.8.0 工程代理驗收報告",
         f"<h2>{verdict}</h2><p>{escape(json.dumps(counts))}</p><p>{report_links}</p>"
         "<p>現有安裝與使用者資料未套用候選版。完全授權彈窗次數仍無正式實測。</p>"
         f"<p>{escape(packages)}</p><table><tr><th>案例</th><th>狀態</th><th>證據範圍</th></tr>{rows}</table>")
    html(output / "CLEANUP_REPORT.html", "Local AI 清理與依賴報告",
         f"<p>移除 {len(deleted)} 個原生聊天視窗元件。Windows UI Automation 指令、資料遷移工具、舊版診斷"
         "與仍被測試或基線引用的程式保留。MSI 的固定清單已排除舊聊天頁及 Codex 橋接。</p>"
         f"<ul>{''.join(f'<li>{escape(item)}</li>' for item in deleted)}</ul>"
         f"<p>{link(output, '原始清單',output / 'FILE_INVENTORY_BEFORE.json')}　"
         f"{link(output, '目前清單',output / 'FILE_INVENTORY_AFTER.json')}　"
         f"{link(output, '依賴檢查',output / 'DEPENDENCY_CHECK.json')}</p>")
    return 1 if counts["FAIL"] else 2


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for argument in ("output", "desktop", "msi"):
        parser.add_argument(argument, type=Path)
    args = parser.parse_args()
    raise SystemExit(report(Path(__file__).resolve().parents[2], args.output.resolve(), args.desktop.resolve(), args.msi.resolve()))
