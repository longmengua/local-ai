import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from eaep.config.settings import Settings
from eaep.main import create_app
from eaep.models.provider import Ollama


@pytest.mark.parametrize("name,value", [("EAEP_PROVIDER", "openai"), ("EAEP_MODE", "HYBRID"),
                                        ("EAEP_MODE", "RESEARCH"), ("EAEP_MODE", "SANDBOX")])
def test_disabled_configuration(monkeypatch, name, value):
    monkeypatch.setenv(name, value)
    with pytest.raises(ValidationError):
        Settings()


def test_browser_network_policy():
    with TestClient(create_app(), base_url="http://localhost") as client:
        assert client.get("/health", headers={"host": "unapproved.invalid"}).status_code == 400
        assert client.post("/api/v1/chat", headers={"origin": "https://example.invalid"}).status_code == 403


async def test_upstream_policy(monkeypatch):
    real_client = httpx.AsyncClient

    # 用 MockTransport 觀察 HTTP 請求，測試期間無需連線到假網域。
    def make_client(**settings):
        assert settings["base_url"] == "http://127.0.0.1:11434"
        assert settings["trust_env"] is False
        assert settings["follow_redirects"] is False

        def redirect(request):
            assert request.url.host == "127.0.0.1"
            return httpx.Response(307, headers={"Location": "https://example.invalid"})

        return real_client(transport=httpx.MockTransport(redirect), **settings)

    monkeypatch.setattr(httpx, "AsyncClient", make_client)
    async with Ollama.connection(1) as provider:
        with pytest.raises(httpx.HTTPStatusError):
            await provider.models()
