"""Verify local Windows services without downloading a model."""
import argparse
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import psutil

ROOT = Path(__file__).resolve().parents[2]


def verify_inference(client, gateway):
    """以合成問題確認 Gateway 回覆、SSE 完成與實際 GPU 駐留。"""
    model = "qwen2.5-coder:7b"
    body = {"model": model, "messages": [
        {"role": "user", "content": "請用一個短段落說明 Python 字典如何查找鍵。"}
    ]}
    start = time.perf_counter()
    response = client.post(f"{gateway}/api/v1/chat", json=body, timeout=180)
    response.raise_for_status()
    result = response.json()
    if not result["done"] or not result["message"]["content"].strip():
        raise RuntimeError("Non-streaming model reply was empty or incomplete")
    nonstream_latency = time.perf_counter() - start
    first = None
    final = None
    start = time.perf_counter()
    with client.stream("POST", f"{gateway}/api/v1/chat/stream", json=body, timeout=180) as events:
        events.raise_for_status()
        if not events.headers["content-type"].startswith("text/event-stream"):
            raise RuntimeError("Unexpected streaming content type")
        for line in events.iter_lines():
            if line == "event: error":
                raise RuntimeError("Streaming model error")
            if not line.startswith("data: "):
                continue
            chunk = json.loads(line[6:])
            if first is None and chunk.get("message", {}).get("content"):
                first = time.perf_counter() - start
            if chunk.get("done"):
                final = chunk
    if first is None or final is None:
        raise RuntimeError("Streaming model reply was empty or incomplete")
    resident = client.get("http://127.0.0.1:11434/api/ps")
    resident.raise_for_status()
    running = next(item for item in resident.json()["models"] if item["name"] == model)
    if running["size_vram"] <= 0:
        raise RuntimeError("Ollama reports no model VRAM allocation")
    duration = final.get("eval_duration", 0)
    return {
        "model": model, "nonstream_latency_seconds": round(nonstream_latency, 3),
        "stream_ttft_seconds": round(first, 3), "stream_output_tokens": final["eval_count"],
        "stream_tokens_per_second": round(final["eval_count"] * 1e9 / duration, 2) if duration else None,
        "ollama_resident_bytes": running["size"], "ollama_vram_bytes": running["size_vram"],
        "context_length": running.get("context_length"),
    }


def wait_for(client, url, process):
    deadline = time.monotonic() + 45
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"Service exited. See the log in {ROOT / 'logs'}.")
        try:
            response = client.get(url, timeout=1)
            response.raise_for_status()
            return response.json()
        except (httpx.ConnectError, httpx.TimeoutException):
            time.sleep(0.2)
    raise TimeoutError(url)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("executable", type=Path)
    parser.add_argument("models", type=Path)
    parser.add_argument("--pull-7b", action="store_true")
    parser.add_argument("--test-7b", action="store_true")
    parser.add_argument("--serve", action="store_true")
    args = parser.parse_args()
    executable = args.executable.resolve(strict=True)
    models = args.models.resolve()
    if args.pull_7b and shutil.disk_usage(models.parent).free < 8 * 2**30:
        raise RuntimeError("Insufficient free space for the 7B model")
    models.mkdir(parents=True, exist_ok=True)
    # 啟動前先探查固定埠，避免接到前一個程序而誤判成功。
    for port in (11434, 8000):
        with socket.socket() as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            probe.bind(("127.0.0.1", port))
    env = {
        **os.environ, "OLLAMA_HOST": "127.0.0.1:11434", "OLLAMA_NO_CLOUD": "1",
        # Agent instructions, tool schemas and file results share this context window.
        "OLLAMA_CONTEXT_LENGTH": os.environ.get("OLLAMA_CONTEXT_LENGTH", "16384"),
        "OLLAMA_NUM_PARALLEL": "1", "OLLAMA_MAX_LOADED_MODELS": "1", "OLLAMA_MODELS": str(models),
    }
    commands = [
        ("ollama", [str(executable), "serve"], env),
        ("gateway", [sys.executable, "-m", "uvicorn", "local_ai.main:app", "--host",
                     "127.0.0.1", "--port", "8000", "--no-access-log"], os.environ),
    ]
    processes = []
    ollama_log = ROOT / "logs/native-ollama.log"
    log_offset = ollama_log.stat().st_size if ollama_log.exists() else 0
    try:
        (ROOT / "logs").mkdir(exist_ok=True)
        for name, command, environment in commands:
            with (ROOT / "logs" / f"native-{name}.log").open("ab") as log:
                processes.append(subprocess.Popen(
                    command, cwd=ROOT, env=environment, stdin=subprocess.DEVNULL,
                    stdout=log, stderr=subprocess.STDOUT,
                    creationflags=subprocess.CREATE_NO_WINDOW,
                ))
        gateway = "http://127.0.0.1:8000"
        with httpx.Client(trust_env=False, follow_redirects=False) as client:
            version = wait_for(client, "http://127.0.0.1:11434/api/version", processes[0])
            health = wait_for(client, f"{gateway}/health", processes[1])
            if args.pull_7b:
                print("Downloading qwen2.5-coder:7b from the Ollama library", flush=True)
                with (ROOT / "logs/native-model-pull.log").open("ab") as log:
                    pull = subprocess.run(
                        [str(executable), "pull", "qwen2.5-coder:7b"],
                        env=env, check=False, timeout=1800, stdout=log, stderr=subprocess.STDOUT,
                    )
                if pull.returncode:
                    raise RuntimeError(f"Model pull failed with exit code {pull.returncode}")
            inventory = client.get(f"{gateway}/api/v1/models")
            inventory.raise_for_status()
            dashboard = client.get(gateway)
            dashboard.raise_for_status()
            inference = verify_inference(client, gateway) if args.test_7b else None
        listeners = {}
        # Ollama 模型 runner 可能另外打開本機埠，也一起檢查其綁定位址。
        for (name, _, _), process, port in zip(commands, processes, (11434, 8000), strict=True):
            own = psutil.Process(process.pid)
            addresses = {(item.laddr.ip, item.laddr.port)
                         for child in (own, *own.children(recursive=True))
                         for item in child.net_connections(kind="inet")
                         if item.status == psutil.CONN_LISTEN}
            if (("127.0.0.1", port) not in addresses
                    or any(address != "127.0.0.1" for address, _ in addresses)
                    or (name == "gateway" and len(addresses) != 1)):
                raise RuntimeError(f"Unexpected {name} listeners: {addresses}")
            listeners[name] = sorted(addresses)
        with ollama_log.open("rb") as log:
            log.seek(log_offset)
            startup_log = log.read().decode(errors="replace")
        cloud_disabled = bool(re.search(
            r"(?:Ollama cloud disabled:\s*true|OLLAMA_NO_CLOUD:true)", startup_log, re.IGNORECASE,
        ))
        data = {"status": "PASS", "ollama": version, "gateway": health,
                "dashboard_http": dashboard.status_code, "listeners": listeners,
                "models": inventory.json()["models"], "cloud_disabled_log": cloud_disabled,
                "rtx_5060_ti_cuda_detected": any(
                    "RTX 5060 Ti" in line and "library=CUDA" in line
                    for line in startup_log.splitlines()
                )}
        if inference is not None:
            data["inference"] = inference
        report = json.dumps(data, indent=2)
        print(report)
        (ROOT / "reports/windows_native_smoke.json").write_text(report, encoding="utf-8")
        if args.serve:
            print("Local AI API ready at http://127.0.0.1:8000. Press Ctrl+C to stop.", flush=True)
            while all(process.poll() is None for process in processes):
                time.sleep(0.5)
            raise RuntimeError("A local service exited")
    except KeyboardInterrupt:
        pass
    finally:
        for process in reversed(processes):
            if process.poll() is None:
                for child in reversed(psutil.Process(process.pid).children(recursive=True)):
                    try:
                        child.terminate()
                    except psutil.NoSuchProcess:
                        pass
                process.terminate()
            process.wait(timeout=10)


if __name__ == "__main__":
    main()
