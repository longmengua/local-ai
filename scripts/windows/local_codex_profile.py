"""Prepare a project-owned Codex profile for a loopback Ollama Responses server."""

import argparse
import json
import os
import re
from pathlib import Path

import httpx

OLLAMA = f"http://127.0.0.1:{int(os.environ.get('LOCAL_AI_OLLAMA_PORT', '11434'))}"
EFFORT_LABELS = {
    "minimal": "極低", "low": "低", "medium": "中", "high": "高",
    "xhigh": "極高", "max": "最高", "none": "關閉",
}


def reasoning_controls(thinking: dict | None) -> tuple[list[dict[str, str]], str | None]:
    """Expose only Ollama values that Codex can send over the Responses API."""
    if not thinking:
        return [], None
    options = {}
    for value in thinking.get("values", []):
        if value is True:
            options["medium"] = "開啟"
        elif value is False:
            options["none"] = "關閉"
        elif isinstance(value, str) and value in EFFORT_LABELS:
            options[value] = EFFORT_LABELS[value]
    if len(options) < 2:
        return [], None
    default = thinking.get("default")
    if isinstance(default, bool):
        default = "medium" if default else "none"
    presets = [{"effort": effort, "description": label} for effort, label in options.items()]
    return presets, default if isinstance(default, str) and default in options else None


def prepare(model: str, context: int, state: Path, responses_port: int | None = None) -> None:
    with httpx.Client(base_url=OLLAMA, trust_env=False, timeout=10) as client:
        installed = client.get("/api/tags").raise_for_status().json()["models"]
        if not any(entry["name"] == model for entry in installed):
            raise SystemExit(f"Local Ollama model is unavailable: {model}")
        available = client.post("/api/show", json={"model": model}).raise_for_status().json()
    provider_base = OLLAMA if responses_port is None else f"http://127.0.0.1:{responses_port}"
    parameters = available.get("parameters", "") or ""
    assigned_context = re.search(r"(?m)^num_ctx\s+(\d+)$", parameters)
    if assigned_context and context > int(assigned_context[1]):
        raise SystemExit("Codex context exceeds the configured Ollama model context")

    reasoning_levels, default_reasoning = reasoning_controls(available.get("thinking"))
    state.mkdir(parents=True, exist_ok=True)
    catalog = state / "models.json"
    # Codex's model/list uses its own catalog. Advertise the local model and
    # the measured context explicitly so it can be discovered by Open Terminal.
    catalog.write_text(json.dumps({"models": [{
        "slug": model, "display_name": model, "description": "Local Ollama",
        "context_window": context, "max_context_window": context,
        "shell_type": "default", "visibility": "list", "supported_in_api": True,
        "priority": 0, "truncation_policy": {"mode": "bytes", "limit": 10000},
        "input_modalities": ["text"], "base_instructions": "",
        "support_verbosity": True, "default_verbosity": "low",
        "supports_parallel_tool_calls": False, "supports_reasoning_summaries": False,
        "supported_reasoning_levels": reasoning_levels, "default_reasoning_level": default_reasoning,
        "experimental_supported_tools": [],
    }]}, indent=2), encoding="utf-8")
    (state / "config.toml").write_text(
        f'model = {json.dumps(model)}\n'
        'model_provider = "ollama-local"\n'
        f'model_catalog_json = {json.dumps(str(catalog))}\n'
        f'model_context_window = {context}\n'
        'web_search = "disabled"\n'
        'approval_policy = "on-request"\n'
        'sandbox_mode = "workspace-write"\n\n'
        '[windows]\nsandbox = "mxc"\n\n'
        '[sandbox_workspace_write]\nnetwork_access = false\n\n'
        '[model_providers.ollama-local]\n'
        'name = "Local Ollama"\n'
        f'base_url = "{provider_base}/v1"\n'
        'wire_api = "responses"\n'
        'requires_openai_auth = false\n'
        'request_max_retries = 0\n'
        'stream_max_retries = 0\n'
        'stream_idle_timeout_ms = 145000\n', encoding="utf-8",
    )


def verify_tools(model: str) -> None:
    schema = {"type": "object", "properties": {"path": {"type": "string"}},
              "required": ["path"], "additionalProperties": False}
    tools = [{"type": "function", "name": "inspect_fixture",
              "description": "Read the contents of a synthetic fixture.", "parameters": schema}]
    task = {"role": "user", "content": "Use inspect_fixture to read fixture.txt. Reply with its marker."}
    with httpx.Client(base_url=OLLAMA, trust_env=False, timeout=90) as client:
        options = {"model": model, "tools": tools, "store": False, "temperature": 0, "stream": False}
        initial = client.post("/v1/responses", json={**options, "input": [task]}).raise_for_status().json()
        calls = [event for event in initial["output"] if event["type"] == "function_call"]
        if len(calls) != 1 or calls[0].get("name") != "inspect_fixture":
            raise SystemExit("Model failed native tool-call verification")
        call = calls[0]
        if json.loads(call["arguments"]) != {"path": "fixture.txt"}:
            raise SystemExit("Model returned incorrect tool arguments")
        result = {"type": "function_call_output", "call_id": call["call_id"], "output": "Marker ORCHID-628"}
        call_input = {key: call[key] for key in ("type", "name", "arguments", "call_id")}
        final = client.post("/v1/responses", json={
            **options, "input": [task, call_input, result],
        }).raise_for_status().json()
    if not any("ORCHID-628" in part.get("text", "") for item in final["output"]
               if item["type"] == "message" for part in item.get("content", [])):
        raise SystemExit("Model did not use the tool result")
    print("PASS: native function call, typed arguments and result replay", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model")
    parser.add_argument("--context", type=int, default=16384)
    parser.add_argument("--state", type=Path)
    parser.add_argument("--verify-tools", action="store_true")
    parser.add_argument("--responses-port", type=int)
    args = parser.parse_args()
    if not args.state and not args.verify_tools:
        parser.error("Provide --state, --verify-tools, or both")
    if args.verify_tools:
        verify_tools(args.model)
    if args.state:
        prepare(args.model, args.context, args.state.resolve(), args.responses_port)


if __name__ == "__main__":
    main()
