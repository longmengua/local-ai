"""Verify Open WebUI's local Ollama connection with synthetic text."""
import json
from pathlib import Path
from time import perf_counter

import httpx

BASE = "http://127.0.0.1:3000"
MODEL = "qwen2.5-coder:7b"
REPORT = Path(__file__).resolve().parents[2] / "reports/open_webui_smoke.json"


def main():
    with httpx.Client(base_url=BASE, trust_env=False, timeout=120) as client:
        page = client.get("/")
        page.raise_for_status()
        assert "Open WebUI" in page.text
        config = client.get("/api/config").raise_for_status().json()
        assert config["version"] == "0.13.5"
        assert config["features"]["auth"] is False
        # 目前為 loopback 單人模式。這裡取得臨時 session token 供後續 API 驗證。
        session = client.post("/api/v1/auths/signin", json={
            "email": "local-ai-smoke@example.com", "password": "synthetic-single-user-check",
        }).raise_for_status().json()
        client.headers["Authorization"] = f"Bearer {session['token']}"
        models = client.get("/api/models").raise_for_status().json()["data"]
        assert MODEL in {item["id"] for item in models}
        request = {"model": MODEL, "messages": [
            {"role": "user", "content": "Reply with the word READY."},
        ], "stream": True}
        started = perf_counter()
        chunks = 0
        completed = False
        with client.stream("POST", "/api/chat/completions", json=request) as stream:
            stream.raise_for_status()
            assert stream.headers["content-type"].startswith("text/event-stream")
            for line in stream.iter_lines():
                if line == "data: [DONE]":
                    completed = True
                    break
                if line.startswith("data: "):
                    data = json.loads(line[6:])
                    for choice in data.get("choices", []):
                        chunks += bool(choice.get("delta", {}).get("content"))
                        completed |= bool(choice.get("finish_reason"))
        assert completed and chunks > 0
    report = {
        "status": "PASS", "open_webui_version": config["version"], "model": MODEL,
        "page_http": page.status_code, "stream_chunks": chunks,
        "latency_seconds": round(perf_counter() - started, 3),
    }
    REPORT.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
