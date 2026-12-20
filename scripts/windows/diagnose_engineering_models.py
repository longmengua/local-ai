"""Record real Ollama native protocol observations without changing admission thresholds."""
import argparse
import asyncio
import json
import secrets
from pathlib import Path
from typing import Any

from local_ai.admission_policy import AdmissionPolicy
from local_ai.capability_benchmark import IDENTITY, check_call
from local_ai.providers import LocalProvider


async def probe(provider: LocalProvider, name: str) -> dict[str, Any]:
    policy = AdmissionPolicy.environment()
    label, receipt = secrets.token_hex(5), secrets.token_hex(5)
    args = {"label": label, "revision": 7}
    messages: list[dict[str, Any]] = [{"role": "user",
                                      "content": f"Use the supplied tool to find record '{label}', revision 7."}]
    raw_calls = []
    counts = {"frames": 0, "text_fragments": 0, "thinking_fragments": 0}
    try:
        async with provider.connection() as client, client.stream("POST", "/api/chat", json={
                "model": name, "stream": True, "messages": messages, "tools": [IDENTITY],
                "keep_alive": "30s", "options": {"num_ctx": policy.context, "num_predict": 1700, "temperature": 0},
        }) as stream:
            stream.raise_for_status()
            async for line in stream.aiter_lines():
                if not line:
                    continue
                frame = json.loads(line)
                data = frame.get("message") or {}
                counts["frames"] += 1
                counts["text_fragments"] += bool(data.get("content"))
                counts["thinking_fragments"] += bool(data.get("thinking"))
                raw_calls.extend(data.get("tool_calls") or [])
        common = {"structured": False, "think": None, "emit": lambda *_a, **_k: None, "context": policy.context,
                  "keep_alive": "30s"}
        result = await provider.turn(name, messages, tools=[IDENTITY], **common)
        native, reason = check_call(result, "find_record", args, "parameters")
        replay_calls = result["tool_calls"] if native else [{"function": {"name": "find_record", "arguments": args}}]
        replay = await provider.turn(name, [*messages,
                                            {"role": "assistant", "content": "", "tool_calls": replay_calls},
                                            {"role": "tool", "tool_name": "find_record", "content": json.dumps({"receipt": receipt})},
                                            {"role": "user", "content": "Give the returned receipt only."}],
                                      tools=[IDENTITY], **common)
        return {"raw": {**counts, "native_events": len(raw_calls)}, "provider_native_events": len(result["tool_calls"]),
                "provider_parameter_match": native, "reason": reason, "provider_metrics": result["metrics"],
                "replay_source": "native" if native else "synthetic_tool_frame",
                "replay_verified": not replay["tool_calls"] and replay["content"].strip() == receipt,
                "loaded": [{key: row.get(key) for key in ("name", "context_length", "size_vram")}
                           for row in await provider.running()]}
    except Exception as error:  # noqa: BLE001 - preserve evidence for other installed models
        return {"error_type": type(error).__name__}


async def thinking_trials(provider: LocalProvider, name: str) -> list[dict[str, Any]]:
    policy = AdmissionPolicy.environment()
    observations = []
    for setting in (False, True):
        for attempt in range(1, 3):
            label = secrets.token_hex(5)
            row: dict[str, Any] = {"requested_thinking": setting, "attempt": attempt}
            try:
                result = await provider.turn(
                    name, [{"role": "user", "content": f"Use find_record for record '{label}', revision 7."}],
                    tools=[IDENTITY], structured=False, think=setting, context=policy.context, keep_alive="30s",
                    emit=lambda *_args, **_kw: None,
                )
                row.update(native_events=len(result["tool_calls"]),
                           parameters_match=check_call(result, "find_record",
                                                       {"label": label, "revision": 7}, "parameters")[0],
                           metrics=result["metrics"])
            except Exception as error:  # noqa: BLE001 - preserve real failure details without logging responses
                row.update(error_type=type(error).__name__,
                           status_code=getattr(getattr(error, "response", None), "status_code", None))
            observations.append(row)
    return observations


async def main(port: int, report: Path, compare_thinking: bool = False) -> None:
    provider = LocalProvider(port)
    rows = []
    for item in await provider.inventory():
        name = item["name"]
        metadata = await provider.metadata(name)
        rows.append({"model": name, "digest": item.get("digest"), "metadata": metadata.get("capabilities", "UNKNOWN"),
                     "result": await thinking_trials(provider, name) if compare_thinking else await probe(provider, name)})
    report.write_text(json.dumps({"ollama": await provider.version(), "models": rows}, ensure_ascii=False, indent=2),
                      encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--compare-thinking", action="store_true")
    options = parser.parse_args()
    asyncio.run(main(options.port, options.report, options.compare_thinking))
