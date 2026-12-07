import html
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPORTS = {
    "phase1a_environment": ("環境盤點", HERE / "phase1a_environment.json"),
    "pytorch_gpu_benchmark": ("PyTorch GPU 驗證", HERE / "pytorch_gpu_benchmark.json"),
    "model_benchmark": ("Ollama 模型 Benchmark", HERE.parent / "benchmarks/results.json"),
    "PHASE1_FINAL_REPORT": ("Phase 1 驗收報告", HERE / "PHASE1_FINAL_REPORT.json"),
}


def table(data):
    if isinstance(data, dict):
        return '<dl>' + ''.join(
            f'<div><dt>{html.escape(str(key))}</dt><dd>{table(value)}</dd></div>'
            for key, value in data.items()
        ) + '</dl>'
    if isinstance(data, list):
        return '<ul>' + ''.join(f'<li>{table(item)}</li>' for item in data) + '</ul>' if data else '—'
    escaped = html.escape('—' if data is None else str(data))
    if escaped in {"PASS", "FAIL", "WARNING", "BLOCKED", "SKIPPED"}:
        return f'<strong class="{escaped}">{escaped}</strong>'
    return escaped.replace('\n', '<br>')


def render(title, data):
    return f"""<!doctype html>
<html lang="zh-Hant"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title} | EAEP</title>
<style>
:root{{color-scheme:dark;background:#0b1320;color:#e8eff8;font:16px system-ui;line-height:1.65}}
body{{max-width:1100px;margin:0 auto;padding:clamp(1rem,4vw,3rem)}}
header{{border-bottom:1px solid #355267;margin-bottom:1.25rem}}
h1{{font-size:clamp(1.8rem,5vw,3rem);margin:.2em 0 .5em}}
small,dt{{color:#a8c5d8}} dl{{margin:0}} main>dl{{display:grid;gap:.8rem}}
main>dl>div{{background:#132237;border:1px solid #2a425e;border-radius:.6rem;padding:.9rem 1rem}}
dt{{font-weight:650}} dd{{margin:0 0 .3rem;overflow-wrap:anywhere}} dd dl{{padding-left:1rem;border-left:2px solid #34546e}}
strong{{border-radius:.3rem;padding:.1em .45em;background:#233349}}
.PASS{{color:#92eab4}}.FAIL{{color:#ff9b9b}}.WARNING,.BLOCKED{{color:#ffd284}}
</style></head><body>
<header><small>Exchange AI Engineering Platform · 2026-12-07</small><h1>{title}</h1></header>
<main>{table(data)}</main></body></html>"""


for name, (title, source) in REPORTS.items():
    raw = json.loads(source.read_text(encoding="utf-8-sig"))
    (HERE / f"{name}.html").write_text(render(title, raw), encoding="utf-8")
