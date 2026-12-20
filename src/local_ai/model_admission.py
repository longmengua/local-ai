"""Model admission is independent of the UI and uses only native Ollama tools."""
import asyncio
import hashlib
import json
import secrets
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import httpx
import psutil

from local_ai.admission_policy import (
    BENCHMARK_VERSION,
    TOOL_PROTOCOL_VERSION,
    AdmissionPolicy,
)
from local_ai.capability_benchmark import BenchmarkRunner
from local_ai.model_report import write_report
from local_ai.providers import LocalProvider

STAGE_A = ("native", "chat", "parameters", "results", "multistep", "streaming", "unnecessary")
TERMINAL = {"COMPATIBLE", "INCOMPATIBLE", "BENCHMARK_FAILED", "RESOURCE_LIMIT", "TIMEOUT", "PROVIDER_ERROR"}
TEMPORARY = {"RESOURCE_LIMIT", "TIMEOUT", "PROVIDER_ERROR"}


def stable_hash(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


@dataclass(frozen=True)
class ModelMetadata:
    name: str
    digest: str
    size: int | None
    quantization: str
    engine: str
    model_info_hash: str
    template_hash: str
    parameters_hash: str
    declared: list[str] | None
    thinking: list[str | bool]
    context_config: int

    def fingerprint(self, policy: AdmissionPolicy) -> str:
        details = asdict(self)
        details.pop("name")
        return stable_hash({"provider": "ollama-local", "model": details, "policy": asdict(policy),
                            "benchmark": BENCHMARK_VERSION, "tools": TOOL_PROTOCOL_VERSION,
                            "host_ram_bytes": psutil.virtual_memory().total})


class CapabilityCache:
    def __init__(self, path: Path):
        self.path = path
        try:
            self.records: dict[str, dict[str, Any]] = json.loads(path.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            self.records = {}

    def write(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        scratch = self.path.with_suffix(".tmp")
        scratch.write_text(json.dumps(self.records, ensure_ascii=False, indent=2), encoding="utf-8")
        scratch.replace(self.path)


def provider_failure(error: BaseException) -> tuple[str, str]:
    if isinstance(error, (TimeoutError, httpx.TimeoutException)):
        return "TIMEOUT", "Ollama 推論逾時，可重新驗證"
    reason = str(error)
    if isinstance(error, httpx.HTTPStatusError):
        try:
            reason = str(error.response.json().get("error") or reason)
        except (ValueError, AttributeError):
            pass
    normalized = reason.lower()
    if any(item in normalized for item in ("does not support tools", "does not support tool", "tool calling is not supported")):
        return "INCOMPATIBLE", "Ollama 在實際推論拒絕原生工具"
    if any(item in normalized for item in ("out of memory", "requires more system memory", "unable to allocate", "cuda error")):
        return "RESOURCE_LIMIT", "Ollama 回報模型載入或記憶體配置失敗"
    return "PROVIDER_ERROR", "本機推論服務或協定異常，可重新驗證"


class CompatibleModelRegistry:
    def __init__(self, provider: LocalProvider, state: Path, policy: AdmissionPolicy,
                 idle: Callable[[], bool] | None = None):
        self.provider, self.policy = provider, policy
        self.state = state
        self.cache = CapabilityCache(state / "model-capabilities.json")
        self.idle = idle or (lambda: True)
        self.catalog: dict[str, dict[str, Any]] = {}
        self.worker: asyncio.Task[None] | None = None
        self.active_name: str | None = None
        self.paused: set[str] = set()
        self.inventory_lock = asyncio.Lock()
        self.provider_status: str | None = None
        self.last_metadata: dict[str, float] = {}

    async def scan(self) -> None:
        async with self.inventory_lock:
            try:
                tags, version = await asyncio.gather(self.provider.inventory(), self.provider.version())
            except (httpx.HTTPError, ValueError):
                self.provider_status = "Ollama 目前無法讀取模型清單"
                write_report(self.state, self.snapshot())
                return
            recovered = self.provider_status is not None
            self.provider_status = None
            catalog = {}
            for row in tags:
                name = row.get("name")
                if not isinstance(name, str) or not name:
                    continue
                existing = self.catalog.get(name)
                if (existing and existing.get("digest") == row.get("digest") and existing.get("engine") == version
                        and existing.get("key") and time.monotonic() - self.last_metadata.get(name, 0) < 60):
                    catalog[name] = existing
                    continue
                try:
                    raw = await self.provider.metadata(name)
                except (httpx.HTTPError, ValueError) as error:
                    status, reason = provider_failure(error)
                    catalog[name] = {"name": name, "digest": row.get("digest"), "status": status, "reason": reason}
                    continue
                digest = row.get("digest")
                if not isinstance(digest, str) or not digest:
                    catalog[name] = {"name": name, "status": "PROVIDER_ERROR", "reason": "模型 Digest 未知"}
                    continue
                declared = raw.get("capabilities")
                thinking = raw.get("thinking")
                levels = thinking.get("values", []) if isinstance(thinking, dict) else []
                levels = [item for item in levels if isinstance(item, (str, bool))] if isinstance(levels, list) else []
                details = raw.get("details") or row.get("details") or {}
                metadata = ModelMetadata(name, digest, row.get("size"), details.get("quantization_level") or "UNKNOWN",
                                         version, stable_hash(raw.get("model_info")), stable_hash(raw.get("template")),
                                         stable_hash(raw.get("parameters")), declared if isinstance(declared, list) else None,
                                         levels, self.policy.context)
                key = metadata.fingerprint(self.policy)
                self.last_metadata[name] = time.monotonic()
                catalog[name] = {**asdict(metadata), "key": key, "status": "PENDING"}
            changed = catalog != self.catalog
            self.catalog = catalog
            if changed or recovered:
                write_report(self.state, self.snapshot())

    def view(self, name: str) -> dict[str, Any]:
        entry = self.catalog[name]
        saved = self.cache.records.get(entry.get("key", ""), {})
        merged = {**entry, **saved, "name": name, "paused": name in self.paused, "cache_key": entry.get("key")}
        if saved.get("status") in TERMINAL and time.time() - saved.get("checked", 0) > self.policy.ttl_hours * 3600:
            merged["status"] = "STALE"
        if saved.get("status") == "TESTING" and name != self.active_name:
            merged["status"] = "PENDING"
        return merged

    def compatible(self, name: str) -> bool:
        return self.provider_status is None and name in self.catalog and self.view(name)["status"] == "COMPATIBLE"

    def snapshot(self) -> dict[str, Any]:
        return {"provider_error": self.provider_status, "models": [self.view(name) for name in sorted(self.catalog)],
                "rules": self.policy.rules, "context_required": self.policy.context,
                "benchmark_version": BENCHMARK_VERSION, "tool_protocol_version": TOOL_PROTOCOL_VERSION}

    def schedule(self) -> None:
        if not self.worker or self.worker.done():
            self.worker = asyncio.create_task(self.evaluate_queue())

    def interrupt(self) -> None:
        if self.worker and not self.worker.done():
            self.worker.cancel()

    async def wait_for_idle(self) -> None:
        while not self.idle():
            await asyncio.sleep(.3)

    async def control(self, name: str, action: str) -> None:
        stopping = action in {"pause", "cancel", "retry"}
        worker = self.worker
        if stopping and worker and self.active_name == name:
            self.interrupt()
            await asyncio.gather(worker, return_exceptions=True)
        if action in {"pause", "cancel"}:
            self.paused.add(name)
        else:
            self.paused.discard(name)
        if action in {"retry", "cancel"}:
            key = self.catalog[name].get("key")
            if key:
                old = self.cache.records.get(key, {})
                self.cache.records[key] = {"attempt_log": old.get("attempt_log", []), "status": "PENDING"}
            self.cache.write()
        self.schedule()

    def pending(self, name: str) -> bool:
        row = self.view(name)
        return name not in self.paused and row.get("key") is not None and (
            row["status"] in {"PENDING", "STALE"} or
            row["status"] in TEMPORARY and time.time() - row.get("checked", 0) >= self.policy.retry_seconds
        )

    async def evaluate_queue(self) -> None:
        try:
            while self.provider_status is None:
                await self.wait_for_idle()
                name = next((name for name in self.catalog if self.pending(name)), None)
                if name is None:
                    return
                self.active_name = name
                try:
                    await self.evaluate(name, self.catalog[name])
                finally:
                    self.active_name = None
        except asyncio.CancelledError:
            pass
        finally:
            self.worker = None

    async def evaluate(self, name: str, installed: dict[str, Any]) -> None:
        key = installed["key"]
        record = self.cache.records.get(key, {})
        if record.get("status") in TERMINAL and (
                record["status"] not in TEMPORARY or time.time() - record.get("checked", 0) > self.policy.ttl_hours * 3600):
            record = {"attempt_log": record.get("attempt_log", [])}
        self.cache.records[key] = record
        record.update(status="TESTING", real=True, seed=record.get("seed") or secrets.randbits(48))
        record.setdefault("stage_a", {})
        record.setdefault("stage_b", {})
        record.setdefault("attempt_log", [])
        record.setdefault("capabilities", {
            "native_tools": "UNKNOWN", "thinking": "UNKNOWN", "thinking_levels": "UNKNOWN",
            "vision": "UNKNOWN", "parallel_tools": "UNKNOWN", "streaming": "UNKNOWN",
        })
        started = time.monotonic()

        async def probe(category: str, index: int) -> dict[str, Any]:
            await self.wait_for_idle()
            runner = BenchmarkRunner(self.provider, self.policy, name, None, record["seed"] + index)
            return await runner.run(category)

        def finish(status: str, reason: str) -> None:
            record.update(status=status, reason=reason, checked=time.time(), elapsed_ms=round((time.monotonic() - started) * 1000))
            record["attempt_log"].append({"status": status, "reason": reason, "checked": record["checked"]})

        try:
            for index, category in enumerate(STAGE_A):
                stage = record["stage_a"]
                if category not in stage:
                    stage[category] = await probe(category, index)
                    if "resources" not in record:
                        loaded = await self.provider.running()
                        sample = next((row for row in loaded if row.get("digest") == installed["digest"]), {})
                        record["resources"] = {"context_loaded": sample.get("context_length"), "vram_bytes": sample.get("size_vram"),
                                               "model_bytes": sample.get("size"), "ram_available": psutil.virtual_memory().available}
                    self.cache.write()
                if not stage[category]["pass"]:
                    if category == "native":
                        record["capabilities"]["native_tools"] = False
                    finish("INCOMPATIBLE", f"快速檢測 {category} 失敗。{stage[category]['reason']}")
                    return
                if category in {"native", "streaming"}:
                    capability = "native_tools" if category == "native" else category
                    record["capabilities"][capability] = True
            if "context_probe" not in record:
                runner = BenchmarkRunner(self.provider, self.policy, name, None, record["seed"] + 100)
                record["context_probe"] = await runner.context_probe(installed["digest"])
            observed = record["context_probe"]
            if not observed["pass"]:
                status = "RESOURCE_LIMIT" if isinstance(observed["context"], int) and observed["context"] < self.policy.context else "BENCHMARK_FAILED"
                finish(status, "未能獨立確認設定的實際上下文及首尾內容")
                return
            failures = []
            for index, (category, (attempts, threshold)) in enumerate(self.policy.rules.items()):
                trials = record["stage_b"].setdefault(category, [])
                while len(trials) < attempts:
                    trials.append(await probe(category, 1000 * (index + 1) + len(trials)))
                    self.cache.write()
                passed = sum(trial["pass"] for trial in trials)
                if passed * 100 < threshold * attempts:
                    failures.append(f"{category} {passed}/{attempts}（門檻 {threshold}%）")
            if failures:
                finish("BENCHMARK_FAILED", "、".join(failures))
            else:
                runner = BenchmarkRunner(self.provider, self.policy, name, None, record["seed"] + 200)
                await self.wait_for_idle()
                optional = await runner.optional(installed["declared"], installed["thinking"])
                record["validated_thinking"] = optional.pop("validated_thinking")
                record["capabilities"].update(optional)
                finish("COMPATIBLE", "原生工具、串流與實際上下文已通過")
        except (httpx.HTTPError, ValueError, TimeoutError) as error:
            status, reason = provider_failure(error)
            if status == "INCOMPATIBLE":
                record["capabilities"]["native_tools"] = False
            finish(status, reason)
        finally:
            self.cache.write()
            write_report(self.state, self.snapshot())
