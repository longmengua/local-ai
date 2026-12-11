"""Compare tool-call transport paths using one harmless synthetic tool."""
import argparse
import json

import httpx

MODEL = "qwen2.5-coder:7b"
TOOLS = [{"type": "function", "function": {
    "name": "read_file", "description": "Read the synthetic fixture",
    "parameters": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]},
}}]
PROMPTS = (
    "Use the read_file tool to read greeting.py.",
    (
        'Call read_file with path greeting.py. Use its declared tool protocol. '
        'If using tool tags, return <tool_call>{"name":"read_file","arguments":'
        '{"path":"greeting.py"}}</tool_call> with no surrounding prose.'
    ),
)


def inspect(client, endpoint, prompt, stream):
    native = endpoint == "/api/chat"
    body = {
        "model": MODEL, "messages": [{"role": "user", "content": prompt}],
        "tools": TOOLS, "stream": stream,
    }
    body.update({"options": {"temperature": 0}} if native else {"temperature": 0})
    pieces = []
    calls = []
    with client.stream("POST", endpoint, json=body) as response:
        response.raise_for_status()
        for line in response.iter_lines():
            line = line.removeprefix("data: ").strip()
            if not line or line == "[DONE]":
                continue
            event = json.loads(line)
            if native:
                message = event.get("message", {})
            else:
                choices = event.get("choices", [])
                message = choices[0].get("delta" if stream else "message", {}) if choices else {}
            pieces.append(message.get("content") or "")
            calls.extend(message.get("tool_calls") or [])
    return {"endpoint": endpoint, "stream": stream, "structured_calls": calls,
            "content": "".join(pieces)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=11434)
    args = parser.parse_args()
    with httpx.Client(base_url=f"http://127.0.0.1:{args.port}", trust_env=False, timeout=60) as client:
        for number, prompt in enumerate(PROMPTS, 1):
            for endpoint in ("/api/chat", "/v1/chat/completions"):
                for stream in (False, True):
                    print(json.dumps({"prompt": number, **inspect(client, endpoint, prompt, stream)}),
                          flush=True)
