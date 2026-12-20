"""Offline model compatibility report. Evidence contains synthetic metrics and no prompt contents."""
import json
from datetime import UTC, datetime
from html import escape
from pathlib import Path
from typing import Any

LABELS = {
    "native": "原生工具", "chat": "文字對話", "selection": "工具選擇", "parameters": "參數正確性",
    "results": "結果理解", "unnecessary": "避免不必要工具", "multistep": "多步驟", "recovery": "錯誤恢復",
    "streaming": "串流",
}


def write_report(folder: Path, snapshot: dict[str, Any]) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    snapshot = {**snapshot, "generated": datetime.now(UTC).isoformat()}
    json_path = folder / "MODEL_COMPATIBILITY_RESULTS.json"
    temporary = json_path.with_suffix(".tmp")
    temporary.write_text(json.dumps(snapshot, indent=2, ensure_ascii=False), encoding="utf-8")
    temporary.replace(json_path)
    sections = []
    for model in snapshot["models"]:
        stage = model.get("stage_a", {})
        trials = model.get("stage_b", {})
        matrix = model.get("capabilities", {})
        observations = [data for case in [*stage.values(), *(trial for cases in trials.values() for trial in cases)]
                        for data in case.get("metrics", [])]
        rates = [point for data in observations if (point := data.get("tokens_per_sec")) is not None]
        latency = [point for data in observations if (point := data.get("first_ms")) is not None]
        rate_summary = f"{sum(rates)/len(rates):.1f} tokens/s" if rates else "未知"
        latency_summary = f"{sum(latency)/len(latency):.0f} ms" if latency else "未知"
        resource = model.get("context_probe") or model.get("resources") or {}
        vram = resource.get("vram_bytes")
        ram = resource.get("host_available_ram_bytes") or resource.get("ram_available")
        attempts = model.get("attempt_log", [])
        rows = []
        for category, (count, threshold) in snapshot["rules"].items():
            outcomes = trials.get(category, [])
            passes = sum(item["pass"] for item in outcomes)
            actual = f"{passes}/{len(outcomes)}" if outcomes else "未執行"
            unnecessary = f"（不必要呼叫 {sum(item.get('unnecessary_calls', 0) for item in outcomes)}）" if category == "unnecessary" and outcomes else ""
            rows.append(f"<tr><td>{escape(LABELS[category])}</td><td>{actual}{unnecessary}</td><td>{count} 次，{threshold}%</td></tr>")
        quick = "、".join(f"{LABELS[key]} {'通過' if row['pass'] else row['reason']}" for key, row in stage.items())
        summary = (f"量化 {model.get('quantization', '未知')}｜實際上下文 {resource.get('context', resource.get('context_loaded')) or '未知'}"
                   f"｜VRAM {vram if vram is not None else '未知'} bytes｜主機可用 RAM {ram or '未知'} bytes"
                   f"｜平均輸出 {rate_summary}｜首個文字或工具結果 {latency_summary}｜耗時 {model.get('elapsed_ms', '未知')} ms")
        sections.append(f"<section><h2>{escape(model['name'])} · {escape(model['status'])}</h2>"
                        f"<p>{escape(model.get('reason', '等待驗證'))}</p><p>{escape(summary)}</p>"
                        f"<p>實測來源 {'真實 Ollama 推論' if model.get('real') else '尚無真實結果'}。工具為合成隔離工具。</p>"
                        f"<p>快速檢測 {escape(quick or '未執行')}。</p>"
                        f"<details><summary>能力矩陣</summary><pre>{escape(json.dumps(matrix, ensure_ascii=False, indent=2))}</pre></details>"
                        "<table><thead><tr><th>評測</th><th>實測</th><th>門檻</th></tr></thead><tbody>"
                        + "".join(rows) + "</tbody></table><details><summary>驗證與錯誤紀錄</summary><pre>"
                        + escape(json.dumps(attempts, ensure_ascii=False, indent=2)) + "</pre></details></section>")
    page = ('<!doctype html><html lang="zh-Hant"><meta charset="utf-8"><title>Local AI 模型相容性</title>'
            '<style>body{font:16px/1.55 system-ui;max-width:960px;margin:2rem auto;padding:0 1rem;color:#183342}'
            'section{border-top:1px solid #c1d5df;margin-top:2rem}th,td{padding:.45rem 1rem;text-align:left}'
            'pre{white-space:pre-wrap;color:#334e60}</style><h1>Local AI 模型相容性報告</h1>'
            '<p>必要能力採用原生 Ollama 串流、獨立斷言與合成資料驗證。</p>'
            f'<p>規則版本 {escape(snapshot["benchmark_version"])}｜工具協議 {escape(snapshot["tool_protocol_version"])}'
            f'｜上下文門檻 {snapshot["context_required"]} tokens。</p>'
            f'<p>{escape(snapshot.get("provider_error") or "")}</p>'
            '<p><a href="MODEL_COMPATIBILITY_RESULTS.json">JSON 測試結果</a></p>'
            + ("".join(sections) or "<p>沒有發現可供驗證的本機模型。</p>"))
    (folder / "MODEL_COMPATIBILITY_REPORT.html").write_text(page, encoding="utf-8")
