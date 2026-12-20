import time
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from local_ai.admission_policy import AdmissionPolicy
from local_ai.capability_benchmark import BenchmarkCaseGenerator, check_call
from local_ai.desktop_api import install_desktop
from local_ai.model_admission import CompatibleModelRegistry
from local_ai.providers import LocalProvider


def test_benchmark_generates_distinct_inputs_and_rejects_stringified_parameters():
    generator = BenchmarkCaseGenerator(144)
    cases = [generator.generate("parameters") for _ in range(10)]
    assert len({case.prompt for case in cases}) == 10
    name, arguments, _ = cases[0].calls[0]
    invalid = {**arguments, "revision": str(arguments["revision"])}
    response = {"tool_calls": [{"function": {"name": name, "arguments": invalid}}]}
    assert not check_call(response, name, arguments, "parameters")[0]
    assert not check_call({"content": '{"tool":"find_record"}'}, name, arguments, "native")[0]


class Catalog(LocalProvider):
    digest = "first"
    template = "template"

    async def inventory(self):
        return [{"name": "fixture:1", "digest": self.digest, "size": 1, "details": {"quantization_level": "Q4"}}]

    async def version(self):
        return "1.0"

    async def running(self):
        return []

    async def metadata(self, model):
        return {"capabilities": ["tools"], "template": self.template}


@pytest.mark.asyncio
async def test_registry_reuses_verified_fingerprint_after_restart_and_revokes_on_update(tmp_path):
    provider = Catalog(11434)
    policy = AdmissionPolicy()
    original = CompatibleModelRegistry(provider, tmp_path, policy)
    await original.scan()
    name = "fixture:1"
    assert not original.compatible(name)
    key = original.catalog[name]["key"]
    original.cache.records[key] = {"status": "COMPATIBLE", "checked": time.time()}
    original.cache.write()

    reopened = CompatibleModelRegistry(provider, tmp_path, policy)
    await reopened.scan()
    assert reopened.compatible(name)
    provider.digest = "updated"
    await reopened.scan()
    assert not reopened.compatible(name)
    assert reopened.catalog[name]["key"] != key


def test_desktop_rejects_authenticated_direct_submission_for_unverified_model(tmp_path, monkeypatch):
    workspace = tmp_path / "source"
    workspace.mkdir()
    for name, value in {
        "LOCAL_AI_DESKTOP_ACCESS": "ui-token",
        "LOCAL_AI_DESKTOP_HOST": "host-token",
        "LOCAL_AI_WORKSPACE": str(workspace),
        "LOCAL_AI_DESKTOP_STATE": str(tmp_path / "state"),
        "LOCAL_AI_OLLAMA_PORT": "11434",
    }.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr("local_ai.desktop_api.LocalProvider", Catalog)
    monkeypatch.setattr(CompatibleModelRegistry, "schedule", lambda _self: None)
    app = FastAPI()
    install_desktop(app)
    headers = {"Authorization": "Bearer ui-token"}
    with TestClient(app, client=("127.0.0.1", 5000)) as client:
        model_list = client.get("/api/local-ai/desktop", headers=headers)
        assert model_list.status_code == 200
        assert model_list.json()["models"] == []
        assert model_list.json()["admission"]["models"][0]["status"] == "PENDING"
        response = client.post(f"/api/local-ai/desktop/{uuid4()}/turn", headers=headers,
                               json={"task": str(uuid4()), "model": "fixture:1", "prompt": "Read a file"})
        assert response.status_code == 409
        assert "尚未通過" in response.json()["detail"]
    assert list(workspace.iterdir()) == []


@pytest.mark.asyncio
async def test_registry_requires_context_and_all_benchmark_groups(tmp_path, monkeypatch):
    calls = []
    context_pass = False

    class VirtualRunner:
        def __init__(self, *_args):
            pass

        async def run(self, category):
            calls.append(category)
            return {"pass": True, "metrics": [], "reason": ""}

        async def context_probe(self, _digest):
            return {"pass": context_pass, "context": 16384}

        async def optional(self, _declared, _thinking):
            return {"validated_thinking": [], "vision": "UNKNOWN"}

    monkeypatch.setattr("local_ai.model_admission.BenchmarkRunner", VirtualRunner)
    registry = CompatibleModelRegistry(Catalog(11434), tmp_path, AdmissionPolicy())
    await registry.scan()
    await registry.evaluate_queue()
    name = "fixture:1"
    assert registry.view(name)["status"] == "BENCHMARK_FAILED"
    assert len(calls) == 7
    context_pass = True
    await registry.control(name, "retry")
    await registry.worker
    assert registry.compatible(name)
    assert sum(map(len, registry.view(name)["stage_b"].values())) == 68
    assert [item["status"] for item in registry.view(name)["attempt_log"]] == ["BENCHMARK_FAILED", "COMPATIBLE"]
