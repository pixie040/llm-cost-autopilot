import asyncio

import httpx
import pytest
from pydantic import ValidationError

from app.config import Settings
from app.main import create_app


def test_health_and_openapi():
    async def check():
        transport = httpx.ASGITransport(app=create_app())
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            result = await client.get("/health")
            assert result.status_code == 200
            assert result.json() == {"status": "ok"}
            assert (await client.get("/docs")).status_code == 200
            schema = await client.get("/openapi.json")
            assert "/health" in schema.json()["paths"]
            assert (await client.get("/missing")).status_code == 404

    asyncio.run(check())


def test_settings_read_environment(monkeypatch):
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://localhost:12345")
    monkeypatch.setenv("OLLAMA_SMALL_MODEL", "test:small")
    monkeypatch.setenv("OLLAMA_TIMEOUT_SECONDS", "42")
    settings = Settings(_env_file=None)
    assert settings.ollama_base_url.port == 12345
    assert settings.ollama_small_model == "test:small"
    assert settings.ollama_timeout_seconds == 42


def test_invalid_settings(monkeypatch):
    monkeypatch.setenv("OLLAMA_BASE_URL", "invalid-url")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_environment_overrides_dotenv(tmp_path, monkeypatch):
    dotenv = tmp_path / ".env"
    dotenv.write_text(
        "OLLAMA_BASE_URL=http://127.0.0.1:23456\nOLLAMA_STRONG_MODEL=test:strong\n",
        encoding="utf-8",
    )
    monkeypatch.delenv("OLLAMA_STRONG_MODEL", raising=False)
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://localhost:34567")
    settings = Settings(_env_file=dotenv)
    assert settings.ollama_base_url.port == 34567
    assert settings.ollama_strong_model == "test:strong"
