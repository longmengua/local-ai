"""Run reproducible local Ollama inference without executing model output."""
import argparse
import csv
import json
import math
import re
import shutil
import statistics
import subprocess
import threading
import time
from pathlib import Path

import httpx
import psutil

ROOT = Path(__file__).resolve().parents[1]
MODELS = ("qwen2.5-coder:7b", "qwen2.5-coder:14b")
CASES = {
    "中文技術問答": ("解釋 Python asyncio 的 event loop 與阻塞 I/O。", ("event loop", "阻塞")),
    "Python": ("寫 Python 純函式，使用 set 去除重複 ID 並保留順序。", ("def ", r"set\(")),
    "Spring Boot": ("分析 @Transactional 方法被同一物件內其他方法呼叫的行為。", ("proxy|代理", "self.invocation|自我|內部")),
    "SQL": ("以 SQL 查出 payment 表內重複 request_id。", ("group by", "having")),
    "Redis": ("解釋 SET NX PX 分散式鎖與安全釋放方式。", ("nx", "lua|原子")),
    "Kafka": ("Kafka DB commit 成功後 offset commit 前中斷，如何防重？", ("offset", "冪等|idemp")),
    "交易所扣款": ("設計同一 withdraw_id 重送時僅扣款一次的機制。", ("unique|唯一", "transaction|交易|事務")),
    "併發扣款": ("兩筆扣款同時檢查餘額，使用 SQL 防止超扣。", ("update", "where|鎖|lock")),
    "資料庫事務": ("說明扣款與 Kafka 通知如何使用 transactional outbox。", ("outbox", "transaction|交易|事務")),
    "防禦性程式審查": ("合成程式把 name 直接拼入 SQL。指出問題並提供安全寫法。", ("注入|injection", "參數|parameter")),
    "單元測試": ("為 add(a, b) 寫 pytest 測試，覆蓋零與負數。", ("def test_", "assert")),
}


class Sampler:
    """定期取樣與記錄觀測峰值，避免阻塞串流量測的主執行緒。"""

    def __init__(self):
        self.stop = threading.Event()
        self.peak = {}
        fallback = Path("/usr/lib/wsl/lib/nvidia-smi")
        self.binary = shutil.which("nvidia-smi") or (str(fallback) if fallback.is_file() else None)
        self.thread = threading.Thread(target=self.sample, daemon=True)

    def sample(self):
        while not self.stop.is_set():
            values = {"cpu_pct": psutil.cpu_percent(), "ram_mib": psutil.virtual_memory().used / 2**20}
            if self.binary:
                try:
                    output = subprocess.check_output([
                        self.binary, "--query-gpu=memory.used,utilization.gpu,temperature.gpu",
                        "--format=csv,noheader,nounits", "-i", "0",
                    ], text=True, timeout=2, stderr=subprocess.DEVNULL)
                    columns = output.splitlines()[0].split(",")
                    for key, value in zip(("vram_mib", "gpu_pct", "temperature_c"), columns, strict=True):
                        if value.strip().isdigit():
                            values[key] = float(value)
                except (OSError, subprocess.SubprocessError, ValueError, IndexError):
                    pass
            for key, value in values.items():
                self.peak[key] = max(self.peak.get(key, 0), value)
            self.stop.wait(0.5)

    def __enter__(self):
        self.thread.start()
        return self.peak

    def __exit__(self, *_):
        self.stop.set()
        self.thread.join()


def rate(count, ns):
    return round(count * 1e9 / ns, 2) if ns else None


def trial(client, model, context, prompt, criteria):
    """執行一次本機生成，從實測時間與 Ollama 統計組出可比較的一列。"""
    started = time.perf_counter()
    answer = []
    # 收到 headers 和開始看到模型文字是兩個時間點，TTFT 使用後者。
    first = None
    final = None
    body = {"model": model, "messages": [{"role": "user", "content": prompt}],
            "stream": True, "keep_alive": "5m",
            "options": {"num_ctx": context, "num_predict": 256, "temperature": 0, "seed": 42}}
    transport_error = None
    with Sampler() as peak:
        try:
            with client.stream("POST", "/api/chat", json=body) as response:
                if response.status_code != 200:
                    response.read()
                    raise ValueError(response.text)
                for line in response.iter_lines():
                    if not line:
                        continue
                    chunk = json.loads(line)
                    if chunk.get("error"):
                        raise ValueError(chunk["error"])
                    token = chunk.get("message", {}).get("content", "")
                    if token:
                        first = first if first is not None else time.perf_counter() - started
                        answer.append(token)
                    if chunk.get("done"):
                        final = chunk
                        break
            if final is None:
                raise ValueError("Incomplete stream")
        except httpx.TimeoutException:
            transport_error = "TIMEOUT"
        except (httpx.HTTPError, ValueError) as exc:
            transport_error = (
                "OOM" if re.search("out of memory|requires more system memory|failed to allocate",
                                   str(exc), re.IGNORECASE) else "ERROR"
            )
        elapsed = time.perf_counter() - started
    row = {"latency_s": round(elapsed, 4), **{f"peak_{key}": value for key, value in peak.items()}}
    if transport_error:
        return {**row, "status": transport_error}
    prompt_count, output_count = final.get("prompt_eval_count", 0), final.get("eval_count", 0)
    return {**row, "status": "PASS", "ttft_s": first, "prompt_tokens": prompt_count,
            "output_tokens": output_count, "prompt_tps": rate(prompt_count, final.get("prompt_eval_duration")),
            "generation_tps": rate(output_count, final.get("eval_duration")),
            "criteria_pass": all(re.search(rule, "".join(answer), re.IGNORECASE) for rule in criteria)}


def summary(rows):
    """依成功樣本計算速度與延遲，並保留失敗計數供比較。"""
    good = [row for row in rows if row["status"] == "PASS"]
    result = {"runs": len(rows), "criterion_pass_rate": (
        sum(row["criteria_pass"] for row in good) / len(rows) if rows else None),
        **{f"{status.lower()}_count": sum(row["status"] == status for row in rows)
           for status in ("OOM", "TIMEOUT", "ERROR")}}
    for metric in ("latency_s", "ttft_s", "prompt_tps", "generation_tps", "peak_vram_mib",
                   "peak_gpu_pct", "peak_cpu_pct", "peak_ram_mib", "peak_temperature_c"):
        values = sorted(row[metric] for row in good if row.get(metric) is not None)
        if values:
            result[metric] = {"mean": statistics.mean(values), "median": statistics.median(values),
                              "p95": values[math.ceil(0.95 * len(values)) - 1]}
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--contexts", nargs="+", type=int, default=[2048, 4096, 8192],
                        choices=[2048, 4096, 8192, 16384])
    parser.add_argument("--repeats", type=int, choices=range(1, 11), default=3)
    options = parser.parse_args()
    rows = []
    blocked = []
    with httpx.Client(base_url="http://127.0.0.1:11434", timeout=120, trust_env=False) as client:
        try:
            response = client.get("/api/tags")
            response.raise_for_status()
            installed = {model["name"]: model for model in response.json()["models"]}
        except (httpx.HTTPError, ValueError):
            installed = {}
        stop = False
        for model in MODELS:
            if model not in installed or stop:
                blocked.append(model)
                continue
            release = installed[model]
            for context in options.contexts:
                if stop:
                    break
                for name, (prompt, criteria) in CASES.items():
                    for index in range(options.repeats):
                        # 先卸載權重測 cold，再保持模型已載入測 warm。
                        unload = client.post("/api/generate", json={"model": model, "keep_alive": 0})
                        unload.raise_for_status()
                        for start in ("cold", "warm"):
                            row = trial(client, model, context, prompt, criteria)
                            rows.append({"model": model, "context": context, "case": name,
                                         "digest": release.get("digest"),
                                         "quantization": release.get("details", {}).get("quantization_level"),
                                         "start": start, "repeat": index + 1, **row})
                            if row["status"] == "OOM":
                                stop = True
                                break
                            if row["status"] != "PASS":
                                break
                        if stop:
                            break
                    if stop:
                        break
    groups = {}
    for row in rows:
        group = "/".join(str(row[key]) for key in ("model", "context", "start"))
        groups.setdefault(group, []).append(row)
    output = {"status": "BLOCKED" if not rows else (
        "PARTIAL" if blocked or any(row["status"] != "PASS" for row in rows) else "PASS"),
        "missing_or_unrun_models": blocked,
        "method": "Configured context, fixed short inputs, static answer criteria; no generated code execution.",
        "rows": rows, "summary": {key: summary(group) for key, group in groups.items()}}
    (ROOT / "benchmarks/results.json").write_text(json.dumps(output, indent=2, ensure_ascii=False),
                                                 encoding="utf-8")
    fields = list(dict.fromkeys(key for row in rows for key in row)) or ["model", "context", "status"]
    with (ROOT / "benchmarks/results.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fields)
        writer.writeheader()
        writer.writerows(rows)
    print(output["status"])
    return 0 if output["status"] == "PASS" else 2


if __name__ == "__main__":
    raise SystemExit(main())
