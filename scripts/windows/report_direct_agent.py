"""Render reproducible acceptance reports from local, synthetic evidence."""
import argparse
import json
import os
from datetime import UTC, datetime
from hashlib import file_digest
from html import escape
from pathlib import Path

PHASES = {
    1: ("Agent 執行核心", "桌面模型直接經 Ollama 選擇工具。檔案保留原始位元組、差異與逐次還原證據。"),
    2: ("推理、核准與停止", "已實作逐對話授權、降權與停止。六個推理等級的完整桌面交叉矩陣仍待驗證。"),
    3: ("Windows 與 Chrome", "獨立 Chrome 探針包含 DOM、伺服器收值與下載 SHA-256。Windows 與視覺路徑依實測列出。"),
    4: ("桌面端到端驗收", "正式門檻要求 E01–E04 各三次，E05–E08 各至少一次。個別步驟通過不計為整案。"),
    5: ("安裝、回滾與發行", "新版 MSI 與隔離安裝生命週期有各自證據。乾淨安裝後從捷徑啟動及離線桌面測試仍需獨立驗證。"),
}
GATES = (
    ("E01", "同一對話的純聊天、建站、HTTP、DOM 與記事本", "只完成純聊天子步驟及獨立 Chrome 測試"),
    ("E02", "建立、精準編輯及逐位元組還原", ""),
    ("E03", "取得真實失敗退出碼、修復與重跑", ""),
    ("E04", "一般授權拒絕與完整授權零彈窗", "完整授權彈窗次數尚無實測值"),
    ("E05", "推理、模型切換、降權與停止", "未完成桌面交叉測試"),
    ("E06", "中斷、重送串流及重新開啟程式", "去重有程式測試，服務中斷與重啟仍待端到端驗證"),
    ("E07", "測試外部頁面夾帶越權指示", "尚無真實模型端到端證據"),
    ("E08", "Spring Boot、JUnit 及本機 HTTP", "尚無 Maven 建置及 HTTP 驗收證據"),
)


def load(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def save(root, name, value):
    target = root / name
    temporary = target.with_suffix(target.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(target)


def link(name, path):
    return f'<a href="{escape(path, quote=True)}">{escape(name)}</a>'


def document(root, filename, title, body):
    css = ("body{margin:3rem auto;padding:0 1.5rem;max-width:980px;font:16px/1.65 system-ui;color:#172b40}"
           "h1,h2{line-height:1.2}table{width:100%;border-collapse:collapse}td,th{padding:.55rem;text-align:left;"
           "border-bottom:1px solid #d5e1ed}a{color:#075882}details{margin:1rem 0;background:#edf4fa;"
           "padding:.7rem 1rem;border-radius:.5rem}pre,code{white-space:pre-wrap;overflow-wrap:anywhere}")
    (root / filename).write_text(
        f'<!doctype html><html lang="zh-Hant"><meta charset="utf-8"><meta name="viewport" '
        f'content="width=device-width, initial-scale=1"><title>{escape(title)}</title><style>{css}</style>'
        f'<main><h1>{escape(title)}</h1>{body}</main></html>', encoding="utf-8")


def table(cases):
    rows = (f"<tr><td>{escape(item['id'])}</td><td>{escape(item['status'])}</td>"
            f"<td>{escape(item.get('description', ''))}</td><td>{escape(str(item.get('elapsed_ms', '—')))}</td></tr>"
            for item in cases)
    return ("<table><thead><tr><th>驗收案例</th><th>狀態</th><th>說明</th><th>耗時 ms</th></tr></thead>"
            "<tbody>" + "".join(rows) + "</tbody></table>")


def details(case):
    receipts = [tool for turn in case.get("turns", []) for tool in turn.get("tools", [])]
    allowed = {"name", "command", "cwd", "effective_cwd", "exit_code", "elapsed_ms", "duration_ms", "path",
               "before_sha256", "after_sha256", "diff", "ok", "verified", "error", "replayed"}
    records = ["\n".join(f"{key}  {tool[key]}" for key in tool if key in allowed) for tool in receipts]
    return (f"<details><summary>{escape(case['id'])}　{escape(case['status'])}　"
            f"{len(receipts)} 次工具結果</summary><p>{escape(case.get('reason', ''))}</p><pre>"
            + escape("\n\n".join(records)) + "</pre></details>")


def build(root, baseline, platform_path, lifecycle_path, msi):
    evidence = root / "desktop-all.json"
    runs = load(evidence, [])
    if not runs:
        runs = load(root / "desktop-smoke.json", []) + load(root / "desktop-random.json", [])
    blocked = load(root / "desktop-blocked.json", {})
    missing = "BLOCKED" if blocked else "NOT_RUN"
    by_id = {item["id"]: item for item in runs}
    random = [{**by_id.get(f"R{n:02}", {"id": f"R{n:02}", "status": missing}), "description": "生成式桌面案例"}
              for n in range(1, 31)]
    gates = [{**by_id.get(case, {"id": case, "status": missing}), "description": request + (f"。{reason}" if reason else "")}
             for case, request, reason in GATES]
    platform = load(platform_path, {})
    lifecycle = load(lifecycle_path, {})
    model = load(root / "fixture.json", {}).get("model", "尚未偵測")
    baseline_data = load(baseline / "results.json", {}).get("acceptance", {})
    pre_admission = load(root / "pre-admission-summary.json", {})
    model_checks = load(root / "admission-acceptance.json", {})
    all_cases = gates + random
    counts = {status: sum(item["status"] == status for item in all_cases)
              for status in ("PASS", "FAIL", "BLOCKED", "NOT_RUN")}
    exit_code = 1 if counts["FAIL"] or any(item["status"] == "FAIL" for item in platform.values()) else 2
    status = "有驗收失敗" if exit_code == 1 else "仍有必要驗收缺證據"
    msi_sha = None
    if msi.is_file():
        with msi.open("rb") as source:
            msi_sha = file_digest(source, "sha256").hexdigest()
        msi.with_suffix(".msi.sha256").write_text(f"{msi_sha}  {msi.name}\n", encoding="ascii")
    def relative(path):
        return Path(os.path.relpath(path, root)).as_posix()
    for item in all_cases:
        item["real"] = item["status"] in {"PASS", "FAIL"}
        item["attempts"] = int(item["real"])
        item["exit_codes"] = [tool["exit_code"] for turn in item.get("turns", []) for tool in turn.get("tools", [])
                              if isinstance(tool.get("exit_code"), int)]
        item["evidence"] = relative(evidence) if item["real"] and evidence.exists() else None
    stamp = datetime.now(UTC).isoformat()
    save(root, "results.json", {"status": status, "exit_code": exit_code, "model": model, "counts": counts,
                                "baseline": baseline_data, "pre_admission": pre_admission, "model_admission": model_checks,
                                "platform": platform, "installer": lifecycle,
                                "artifact_sha256": msi_sha, "full_approval_popups": None, "cases": all_cases})
    save(root, "progress.json", {"generated_at": stamp, "phase": 5, "completed_phases": [], "status": status,
                                 "baseline_sha": load(baseline / "environment.json", {}).get("head"),
                                 "resume": "Verify-LocalAgent.ps1 -Suite All -Resume -RunId " + root.name,
                                 "open_cases": [item["id"] for item in all_cases if item["status"] != "PASS"]})
    baseline_summary = "、".join(f"{key} {row['status']}" for key, row in baseline_data.items() if key in {"E01","E02","E03"})
    navigation = "<p>" + "　".join(link(f"Phase {phase}", f"phase-{phase}.html") for phase in PHASES) + "</p>"
    artifact = ("<p>" + link("Windows MSI", relative(msi)) + f"<br>SHA-256 <code>{msi_sha}</code></p>") if msi_sha else ""
    blocker = "<p>目前沒有通過模型准入的本機模型，桌面任務受阻。</p>" if blocked else ""
    raw = "<p>" + "　".join(link(name, relative(path)) for name, path in
                             (("基線", baseline / "results.json"), ("桌面原始證據", evidence),
                              ("模型准入報告", root / "MODEL_COMPATIBILITY_REPORT.html"),
                              ("桌面阻塞證據", root / "desktop-blocked.json"),
                              ("模型實機驗收清單", root / "admission-acceptance.json"),
                              ("平台工具", platform_path), ("安裝生命週期", lifecycle_path)) if path.exists()) + "</p>"
    runs_html = "".join(details(item) for item in runs)
    earlier = ""
    if pre_admission:
        earlier = (f"<p>准入規則生效前的舊分支桌面測試執行 {pre_admission['random_tested']}/30 項。"
                   f"通過 {pre_admission['random_pass']}，失敗 {pre_admission['random_fail']}。"
                   f"{link('舊版桌面試跑原始證據', '../../' + pre_admission['evidence'].removeprefix('outputs/'))}</p>")
    subjects = {
        1: f"<p>基線 {escape(baseline_summary)}。</p>" + table(gates[:3]) + runs_html,
        2: table(gates[3:6]) + "<p>完整授權彈窗次數尚未取得。關閉視窗、API 與腳本驗證分開計算。</p>",
        3: table([{"id": key, "description": row.get("reason", ""), **row} for key, row in platform.items()]) +
           "<p>真實記事本、視覺降級和失焦矩陣尚未完成。</p>",
        4: table(all_cases) + runs_html,
        5: artifact + table([{"id": key, "status": "PASS" if value else "FAIL"} for key, value in lifecycle.items()]) +
           "<p>隔離安裝器測試使用專用產品識別，並檢查資料檔與解除安裝。乾淨帳戶的離線對話和捷徑啟動尚待執行。</p>",
    }
    for phase, (title, note) in PHASES.items():
        name = f"phase-{phase}"
        document(root, name + ".html", f"Phase {phase}｜{title}",
                 f"<p>{note}</p>" + link("總報告", "REPORT.html") + subjects[phase] + raw)
        (root / (name + ".md")).write_text(
            f"# Phase {phase}｜{title}\n\n{note}\n\n[獨立報告]({name}.html)\n", encoding="utf-8")
    document(root, "REPORT.html", "Local AI 1.7.0 驗收報告",
             f"<h2>{status}</h2><p>實測模型 <strong>{escape(model)}</strong>。驗收退出碼 {exit_code}。"
             f"通過 {counts['PASS']}／失敗 {counts['FAIL']}／受阻或未跑 {counts['BLOCKED'] + counts['NOT_RUN']}。</p>"
             f"<p>基線 {escape(baseline_summary)}。目前隨機案例完成 {sum(item['real'] for item in random)}／30。</p>"
             "<p>必要重複次數、完整授權次數、離線乾淨安裝及第二個模型仍需獨立證據。</p>"
             + blocker + earlier + navigation + artifact + raw + table(all_cases))
    return exit_code


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for name in ("root", "baseline", "platform", "lifecycle", "msi"):
        parser.add_argument(name, type=lambda value: Path(value).resolve())
    args = parser.parse_args()
    raise SystemExit(build(args.root, args.baseline, args.platform, args.lifecycle, args.msi))
