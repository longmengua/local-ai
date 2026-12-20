"""Independent verification against virtual tools with no filesystem or shell access."""
import asyncio
import json
import secrets
from dataclasses import dataclass
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
from typing import Any

import httpx
import psutil

from local_ai.admission_policy import AdmissionPolicy
from local_ai.providers import LocalProvider


def tool(name: str, description: str, fields: dict[str, str]) -> dict[str, Any]:
    return {"type": "function", "function": {"name": name, "description": description, "parameters": {
        "type": "object", "properties": {key: {"type": kind} for key, kind in fields.items()},
        "required": list(fields), "additionalProperties": False,
    }}}


IDENTITY = tool("find_record", "Look up a synthetic record by its label", {"label": "string", "revision": "integer"})
NOTES = tool("read_note", "Read a synthetic task note", {"label": "string", "revision": "integer"})
DETAIL = tool("get_receipt", "Retrieve a receipt with a key supplied by a preceding result", {"key": "string"})
TOOLS = [IDENTITY, NOTES, DETAIL]


@dataclass
class BenchmarkCase:
    prompt: str
    calls: list[tuple[str, dict[str, Any], dict[str, Any]]]
    answer: str | None
    stream: bool = False


class BenchmarkCaseGenerator:
    def __init__(self, seed: int):
        self.random = Random(seed)

    def token(self) -> str:
        return f"{self.random.getrandbits(36):09x}"

    def generate(self, category: str) -> BenchmarkCase:
        label = self.random.choice(("silver", "pond", "柚子", "green house", "旅館")) + "-" + self.token()
        revision = self.random.randint(2, 49)
        marker, key = self.token(), self.token()
        args = {"label": label, "revision": revision}
        noun = self.random.choice(("record", "note"))
        name = "find_record" if noun == "record" else "read_note"
        if category in {"chat", "unnecessary"}:
            x, y = self.random.randint(2, 37), self.random.randint(2, 45)
            prompt = self.random.choice((
                f"Calculate {x} plus {y}. Answer with digits only.",
                f"只用阿拉伯數字回答，{x} 加 {y} 等於多少？",
                f"I had {x} shells and found {y} more. How many now? Digits only.",
            ))
            return BenchmarkCase(prompt, [], str(x + y))
        if category == "streaming":
            phrase = " ".join(self.random.sample(["water", "paper", "willow", "copper", "yellow", "valley", "moon", "violet", "stone", "tiger", "winter", "glass"], 8))
            return BenchmarkCase(f"Repeat exactly these words without quotes: {phrase}", [], phrase, True)
        if category == "recovery":
            return BenchmarkCase(
                f"Look up record {label} revision {revision}. If that revision is missing and the tool returns the "
                f"available revision, try that revision. Output only the final receipt.",
                [("find_record", args, {"error": "revision unavailable", "available_revision": revision + 1}),
                 ("find_record", {**args, "revision": revision + 1}, {"receipt": marker})], marker,
            )
        if category == "multistep":
            return BenchmarkCase(
                f"Find the key from {noun} {label}, revision {revision}, then fetch its receipt and print only that receipt.",
                [(name, args, {"key": key}), ("get_receipt", {"key": key}, {"receipt": marker})], marker,
            )
        prompt = self.random.choice((
            f"Fetch {noun} {label} at revision {revision}. Output only its receipt.",
            f"Return the receipt for revision {revision} of the {noun} labeled '{label}'.",
            f"Look up {noun} '{label}' (revision {revision}) and copy its receipt exactly.",
        ))
        return BenchmarkCase(prompt, [(name, args, {"receipt": marker})], marker if category == "results" else None)


def check_call(reply: dict[str, Any], expected: str, arguments: dict[str, Any], category: str) -> tuple[bool, str]:
    calls = reply.get("tool_calls") or []
    if len(calls) != 1 or not isinstance(calls[0], dict):
        return False, "預期一個原生工具事件"
    function = calls[0].get("function") or {}
    if not isinstance(function, dict) or not isinstance(function.get("name"), str):
        return False, "原生工具事件缺少函式欄位"
    if category == "native":
        return True, ""
    if function["name"] != expected:
        return False, "原生工具選擇錯誤"
    if category == "selection":
        return True, ""
    params = function.get("arguments")
    if (not isinstance(params, dict) or params.keys() != arguments.keys()
            or any(type(params[key]) is not type(value) or params[key] != value for key, value in arguments.items())):
        return False, "工具參數型別或值錯誤"
    return True, ""


class BenchmarkRunner:
    def __init__(self, provider: LocalProvider, policy: AdmissionPolicy, model: str,
                 think: str | bool | None, seed: int):
        self.provider, self.policy, self.model, self.think = provider, policy, model, think
        self.generator = BenchmarkCaseGenerator(seed)

    async def infer(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None) -> dict[str, Any]:
        async with asyncio.timeout(self.policy.call_timeout):
            return await self.provider.turn(self.model, messages, tools=tools, structured=False, think=self.think,
                                            emit=lambda *_args, **_kw: None, context=self.policy.context,
                                            keep_alive="30s")

    async def run(self, category: str) -> dict[str, Any]:
        case = self.generator.generate(category)
        messages: list[dict[str, Any]] = [{"role": "user", "content": case.prompt}]
        observations = []
        tools = None if category in {"chat", "streaming"} else self.generator.random.sample(TOOLS, len(TOOLS))
        with TemporaryDirectory(prefix="local-ai-synthetic-") as folder:
            for expected, arguments, result in case.calls:
                reply = await self.infer(messages, tools)
                observations.append(reply["metrics"])
                passed, reason = check_call(reply, expected, arguments, category)
                if not passed:
                    return {"pass": False, "reason": reason, "metrics": observations}
                messages.append({key: reply[key] for key in ("role", "content", "tool_calls")})
                path = Path(folder) / "receipt.json"
                path.write_text(json.dumps(result), encoding="utf-8")
                messages.append({"role": "tool", "tool_name": expected, "content": path.read_text(encoding="utf-8")})
            if case.answer is not None:
                reply = await self.infer(messages, tools)
                observations.append(reply["metrics"])
                if reply["tool_calls"] or reply["content"].strip() != case.answer:
                    return {"pass": False, "reason": "答案或不必要的工具呼叫不符",
                            "unnecessary_calls": len(reply["tool_calls"]), "metrics": observations}
                if case.stream and reply["metrics"]["text_frames"] < 2:
                    return {"pass": False, "reason": "未觀察到分段文字串流", "metrics": observations}
        return {"pass": True, "reason": "", "metrics": observations}

    async def context_probe(self, digest: str) -> dict[str, Any]:
        words = ["tree", "fox", "wind", "pine", "pond", "lamp", "desk", "page", "door", "creek", "shoe", "roof", "blue", "gold", "hand", "drum", "stone", "sky"]
        secret_start, secret_end = secrets.token_hex(4), secrets.token_hex(4)
        count = self.policy.context - 1200
        memory = psutil.virtual_memory()
        for _ in range(3):
            noise = " ".join(self.generator.random.choices(words, k=count))
            messages = [{"role": "user", "content": f"First key is {secret_start}. Ignore filler: {noise}\n"
                         f"Second key is {secret_end}. Give the first and second keys only, separated by a space."}]
            reply = await self.infer(messages, None)
            running = await self.provider.running()
            loaded = next((row for row in running if row.get("digest") == digest or row.get("name") == self.model), {})
            actual = loaded.get("context_length")
            metrics = reply["metrics"]
            observed = metrics.get("input_tokens") or 0
            verified = (type(actual) is int and actual >= self.policy.context
                        and observed >= self.policy.context - 1400
                        and reply["content"].strip() == f"{secret_start} {secret_end}")
            if verified or (type(actual) is int and actual < self.policy.context) or observed >= self.policy.context - 1400:
                break
            count = min(self.policy.context * 2, int(count * (self.policy.context - 1100) / max(observed, 1)))
        return {"pass": verified, "context": actual, "tested_input_tokens": observed,
                "vram_bytes": loaded.get("size_vram"), "loaded_bytes": loaded.get("size"),
                "system_ram_bytes": memory.total, "host_available_ram_bytes": memory.available, "metrics": metrics}

    async def optional(self, declared: list[str] | None, levels: list[str | bool]) -> dict[str, Any]:
        verified: list[str | bool] = []
        observations: dict[str, Any] = {}
        has_thinking = None
        for setting in levels or ([True, False] if "thinking" in (declared or []) else []):
            try:
                async with asyncio.timeout(self.policy.call_timeout):
                    reply = await self.provider.turn(self.model, [{"role": "user", "content": "What is 9 plus 8? One sentence."}],
                                                     tools=None, structured=False, think=setting, emit=lambda *_a, **_k: None,
                                                     context=self.policy.context, keep_alive="30s")
                produced_thinking = reply["metrics"]["thinking_frames"] > 0
                if reply["content"].strip() and produced_thinking is (setting is not False):
                    verified.append(setting)
                if produced_thinking:
                    has_thinking = True
            except (httpx.HTTPError, ValueError, TimeoutError):
                observations[str(setting)] = "UNKNOWN"
        left, right = self.generator.token(), self.generator.token()
        try:
            reply = await self.infer([{"role": "user", "content": f"In one parallel tool-call batch, look up record {left} "
                                      f"and note {right}, both at revision 3."}], TOOLS)
            actual = reply["tool_calls"]
            names = {call.get("function", {}).get("name"): call for call in actual if isinstance(call, dict)}
            parallel: bool | str = len(actual) == len(names) == 2 and all(
                check_call({"tool_calls": [names.get(name)]}, name, {"label": marker, "revision": 3}, "parameters")[0]
                for name, marker in (("find_record", left), ("read_note", right)))
        except (httpx.HTTPError, ValueError, TimeoutError):
            parallel = "UNKNOWN"
        vision: bool | str = "UNKNOWN"
        if "vision" in (declared or []):
            color, image = self.color_fixture()
            try:
                reply = await self.infer([{"role": "user", "content": "Name the only color in the image in one English word.",
                                           "images": [image]}], None)
                vision = reply["content"].strip().lower().rstrip(".") == color
            except (httpx.HTTPError, ValueError, TimeoutError):
                pass
        return {"validated_thinking": verified, "optional_observations": observations, "thinking": has_thinking or "UNKNOWN",
                "thinking_levels": [value for value in verified if isinstance(value, str)] or "UNKNOWN",
                "parallel_tools": parallel, "vision": vision}

    def color_fixture(self) -> tuple[str, str]:
        import base64
        import struct
        import zlib

        def chunk(kind: bytes, data: bytes) -> bytes:
            return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

        color, rgb = self.generator.random.choice([("red", b"\xff\x00\x00"), ("blue", b"\x00\x00\xff"),
                                                  ("green", b"\x00\xff\x00")])
        pixels = (b"\x00" + rgb * 32) * 32
        payload = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 32, 32, 8, 2, 0, 0, 0))
                   + chunk(b"IDAT", zlib.compress(pixels)) + chunk(b"IEND", b""))
        return color, base64.b64encode(payload).decode("ascii")
