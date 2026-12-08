"""Release request limits, loopback Host policy, and file-secret handling."""

from pathlib import Path

import httpx
import pytest

from agentguard.api import MAX_REQUEST_BYTES, create_app
from agentguard.config import ConfigurationError, Settings, load_settings


@pytest.mark.anyio
async def test_request_size_and_loopback_host(tmp_path: Path) -> None:
    app = create_app(Settings(db_path=tmp_path / "release.sqlite3", loopback_hosts_only=True))

    async def chunks():
        yield b"x" * (MAX_REQUEST_BYTES - 2)
        yield b"more"

    async with app.router.lifespan_context(app), httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1",
    ) as client:
        assert (await client.get("/health")).status_code == 200
        bad_host = await client.get("/health", headers={"Host": "untrusted.example"})
        assert bad_host.status_code == 400 and "untrusted.example" not in bad_host.text
        for response in (
            await client.post("/v1/infer", content=b"x" * (MAX_REQUEST_BYTES + 1)),
            await client.post("/v1/infer", content=chunks()),
        ):
            assert response.status_code == 413
            assert response.json()["error"]["code"] == "request_too_large"
        assert (await client.get("/v1/analytics/overview")).json()["traces"] == 0


def test_groq_key_file_and_ambiguity(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "secret"
    path.write_text("file-secret-fixture\n")
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.setenv("AGENTGUARD_GROQ_KEY_FILE", str(path))
    monkeypatch.setenv("AGENTGUARD_GROQ_FREE_PLAN_CONFIRMED", "true")
    settings = load_settings(tmp_path / "unused.env")
    assert settings.groq_enabled and "file-secret-fixture" not in settings.model_dump_json()
    monkeypatch.setenv("GROQ_API_KEY", "environment-secret-fixture")
    with pytest.raises(ConfigurationError, match="not both"):
        load_settings(tmp_path / "unused.env")
