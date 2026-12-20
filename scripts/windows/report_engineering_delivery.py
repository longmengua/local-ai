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


STATUSES = ("PASS", "FAIL", "BLOCKED", "NOT_RUN")
REQUIRED_CASES = {
    **{f"E{number:02}": 3 if number <= 4 else 1 for number in range(1, 9)},
    **{f"R{number:02}": 1 for number in range(1, 31)},
    **{f"DEV{number:02}": 1 for number in range(1, 5)}, "UX01": 1,
}


def assessed_case(case, minimum, evidence, blocked_reason=None):
    rows = evidence.get(case, [])
    real = [row for row in rows if row.get("kind") == "real" and row.get("status") in STATUSES
            and isinstance(row.get("proof"), str) and row["proof"].strip()]
    passed = {row["proof"] for row in real if row["status"] == "PASS"}
    failed = next((row for row in real if row["status"] == "FAIL"), None)
    blocker = next((row for row in real if row["status"] == "BLOCKED"), None)
    if failed:
        return "FAIL", failed["proof"]
    if len(passed) >= minimum:
        return "PASS", "；".join(sorted(passed))
    if blocker:
        return "BLOCKED", blocker["proof"]
    if blocked_reason:
        return "BLOCKED", blocked_reason
    return "NOT_RUN", f"已取得 {len(passed)}／{minimum} 份必要實測證據。"


def result_exit(counts, has_package):
    if counts["FAIL"]:
        return 1
    if counts["BLOCKED"] or counts["NOT_RUN"] or not has_package:
        return 2
    return 0


def report(repo, output, desktop, msi, baseline="HEAD"):
    output.mkdir(parents=True, exist_ok=True)
    trial = load(desktop / "open-webui-real.json", {})
    platform = load(output / "platform/platform.json", {})
    install = load(output / "installer-lifecycle.json", {})
    diagnostics = load(output / "native-model-diagnostics.json", {})
    thinking = load(output / "native-thinking-diagnostics.json", {})
    public_docs = load(output / "official-doc-browser.json", {})
    cases = []

    def record(key, status, description, evidence=None):
        cases.append({"id": key, "status": status, "description": description, "evidence": evidence})

    assets = trial.get("native", {}).get("upstreamAssets")
    record("C0-ASSETS", "PASS" if assets else "FAIL" if assets is not None else "NOT_RUN",
           "隔離 WebView2 載入 Open WebUI 原生前端及登入後的歷史端點。", "open-webui-real.json")
    statuses = (trial.get("directModelStatus"), trial.get("legacyOllamaStatus"))
    record("C0-ADMISSION-GATE", "PASS" if statuses == (403, 403) else "FAIL" if None not in statuses else "NOT_RUN",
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
    head = git(repo, "rev-parse", "HEAD")[0]
    manifest = load(output / "case-evidence.json", {})
    evidence = manifest.get("cases", {}) if manifest.get("git_sha") == head else {}
    admission = trial.get("admission", {})
    inspected = admission.get("models") or []
    terminal = {"INCOMPATIBLE", "BENCHMARK_FAILED", "RESOURCE_LIMIT", "TIMEOUT", "PROVIDER_ERROR"}
    confirmed_missing = bool(inspected and trial.get("models") == [] and
                             all(item.get("status") in terminal for item in inspected))
    absence = "實際桌面模型選單為空，模式准入不允許執行此正式案例。" if confirmed_missing else None
    for subcase, minimum in (("C0-POSITIVE", 1), ("1-A-FULL", 1), *REQUIRED_CASES.items()):
        blocker = absence if subcase not in {"DEV02", "DEV04"} else None
        status, detail = assessed_case(subcase, minimum, evidence, blocker)
        record(subcase, status, detail, "case-evidence.json" if subcase in evidence else None)
    observations = [item for item in diagnostics.get("models", []) if isinstance(item.get("result"), dict)]
    record("1-A-PROBE", "PASS" if observations and not any("error_type" in row["result"] for row in observations)
           else "FAIL" if observations else "NOT_RUN",
           "原始 Ollama 串流與 Provider 解析，人工工具回送樣本另外標示。", "native-model-diagnostics.json")
    if thinking.get("models"):
        samples = [row for model in thinking["models"] for row in model["result"]]
        matched = sum(bool(row.get("parameters_match")) for row in samples)
        tested = [row for row in samples if isinstance(row.get("native_events"), int)]
        record("1-A-THINKING", "PASS" if len(tested) == len(samples) and tested else "FAIL",
               f"Thinking 探測取得 {len(tested)} 份實測回包，符合工具參數的回包 {matched} 份。",
               "native-thinking-diagnostics.json")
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
        record("MSI-BUILD", "PASS", "取得指定 MSI 並計算 SHA-256。", msi.name)
    else:
        record("MSI-BUILD", "NOT_RUN", "找不到 1.8.0 安裝候選檔。")
    paths = sorted(set(git(repo, "ls-files")) | set(git(repo, "ls-files", "--others", "--exclude-standard")))
    changes = git(repo, "diff", "--name-status", baseline, "--")
    deleted = [line.split("\t", 1)[1] for line in changes if line.startswith("D\t")]
    dump(output / "FILE_INVENTORY_AFTER.json", {"head": git(repo, "rev-parse", "HEAD")[0], "paths": paths,
                                               "changes": changes, "untracked": git(repo, "ls-files", "--others", "--exclude-standard")})
    (output / "DELETED_FILES.txt").write_text("\n".join(deleted) + "\n", encoding="utf-8")
    (output / "KEPT_FILES.txt").write_text("\n".join(paths) + "\n", encoding="utf-8")
    checks = load(output / "DEPENDENCY_CHECK.json", {})
    packages = "、".join(f"{key} {value}" for key, value in checks.items())
    counts = {key: sum(item["status"] == key for item in cases) for key in ("PASS","FAIL","BLOCKED","NOT_RUN")}
    code = result_exit(counts, checksum is not None)
    verdict = {0: "必要驗收已通過", 1: "驗收有失敗，候選版未達正式交付", 2: "必要案例仍缺證據"}[code]
    dump(output / "results.json", {"verdict": verdict, "exit_code": code, "git_sha": head, "counts": counts, "cases": cases,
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
         f"<p>與指定 Git 基線比對，移除 {len(deleted)} 個檔案。</p>"
         f"<ul>{''.join(f'<li>{escape(item)}</li>' for item in deleted)}</ul>"
         f"<p>{link(output, '原始清單',output / 'FILE_INVENTORY_BEFORE.json')}　"
         f"{link(output, '目前清單',output / 'FILE_INVENTORY_AFTER.json')}　"
         f"{link(output, '依賴檢查',output / 'DEPENDENCY_CHECK.json')}</p>")
    return code


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for argument in ("output", "desktop", "msi"):
        parser.add_argument(argument, type=Path)
    parser.add_argument("--baseline", default="HEAD")
    args = parser.parse_args()
    raise SystemExit(report(Path(__file__).resolve().parents[2], args.output.resolve(), args.desktop.resolve(),
                            args.msi.resolve(), args.baseline))
