"""API keys from the desktop app: checking, saving, removing, and keeping them away
from the agent. The provider is always faked; no test sends a key anywhere."""

from __future__ import annotations

import logging
import os
import sys

import anthropic
import httpx
import openai
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from steadesk.api.auth import TokenAuthMiddleware
from steadesk.auth import api_keys
from steadesk.safety import files
from steadesk.safety.policy import classify

ANT = "sk-ant-test-" + "a" * 24 + "WXYZ"
OAI = "sk-proj-" + "b" * 24 + "1234"


@pytest.fixture
def env_file(tmp_path, monkeypatch):
    path = tmp_path / ".env"
    monkeypatch.setattr(api_keys, "ENV_FILE", path)
    for name in ("ANTHROPIC_API_KEY", "CLAUDE_API_KEY", "OPENAI_API_KEY"):
        # setenv first, so whatever a test leaves behind is undone
        monkeypatch.setenv(name, "x")
        monkeypatch.delenv(name)
    return path


@pytest.fixture
def client(env_file):
    from steadesk.api.routers import keys, models

    app = FastAPI()
    app.include_router(keys.router)
    app.include_router(models.router)
    app.add_middleware(TokenAuthMiddleware, token="t")
    return TestClient(app, headers={"Authorization": "Bearer t"})


@pytest.fixture
def provider(monkeypatch):
    """Answer the provider check with `provider["answer"]`."""
    from steadesk.api.routers import keys

    state = {"answer": True, "asked": []}

    async def check(provider_id, api_key):
        state["asked"].append((provider_id, api_key))
        return state["answer"]

    monkeypatch.setattr(keys, "check_key", check)
    return state


def status(client, provider_id="anthropic"):
    return next(p for p in client.get("/api/keys").json()["providers"] if p["id"] == provider_id)


def test_save_shows_up_and_never_returns_the_key(client, provider, env_file, caplog, keychain):
    caplog.set_level(logging.DEBUG)
    assert status(client)["configured"] is False
    assert client.get("/api/models").json()["models"] == []

    res = client.post("/api/keys/anthropic", json={"api_key": f"  {ANT}\n"})
    assert res.status_code == 200 and res.json()["verified"] is True
    assert provider["asked"] == [("anthropic", ANT)]
    assert status(client) | {"key_url": None} == {
        "id": "anthropic", "label": "Anthropic (Claude)", "key_url": None,
        "configured": True, "ending": "WXYZ", "from_environment": False,
    }
    assert {m["provider"] for m in client.get("/api/models").json()["models"]} == {"anthropic"}
    assert ANT not in res.text + client.get("/api/keys").text + caplog.text
    assert keychain.items == {("steadesk-api-keys", "anthropic"): ANT}
    assert not env_file.exists() and ANT not in api_keys.KEYCHAIN_INDEX.read_text()


def test_without_a_keychain_the_key_goes_to_a_private_file(client, provider, env_file, keychain):
    keychain.broken = True
    assert client.post("/api/keys/anthropic", json={"api_key": ANT}).status_code == 200
    assert api_keys.resolve_api_key("anthropic").api_key == ANT
    if sys.platform != "win32":
        assert env_file.stat().st_mode & 0o777 == 0o600


def test_keychain_is_not_opened_without_a_saved_key(keychain, env_file, monkeypatch):
    monkeypatch.setattr(keychain, "get_password", lambda *a: pytest.fail("opened the keychain"))
    assert api_keys.resolve_api_key("anthropic").api_key is None


def test_failed_removal_is_reported(client, provider, keychain):
    client.post("/api/keys/anthropic", json={"api_key": ANT})
    keychain.broken = True
    assert client.delete("/api/keys/anthropic").status_code == 500
    keychain.broken = False
    assert status(client)["configured"] is True


def test_rejected_key_is_not_saved(client, provider, env_file):
    provider["answer"] = False
    res = client.post("/api/keys/anthropic", json={"api_key": ANT})
    assert res.status_code == 400 and "didn't accept" in res.json()["detail"]
    assert not env_file.exists()


def test_key_is_saved_when_the_check_cannot_be_made(client, provider):
    provider["answer"] = None
    assert client.post("/api/keys/openai", json={"api_key": OAI}).json()["verified"] is False
    assert status(client, "openai")["configured"]


@pytest.mark.parametrize("provider_id,key,detail", [
    ("anthropic", "", "empty"),
    ("anthropic", "sk-ant-one two", "doesn't look like"),
    ("anthropic", "sk-ant-a\nEVIL=1", "doesn't look like"),
    ("anthropic", "sk-ant-’quoted’", "doesn't look like"),
    ("anthropic", "sk-ant-${HOME}", "doesn't look like"),
    ("anthropic", "a" * 501, "doesn't look like"),
    ("anthropic", OAI, "key for OpenAI"),
    ("openai", ANT, "key for Anthropic"),
])
def test_bad_keys_never_reach_a_provider(client, provider, env_file, provider_id, key, detail):
    res = client.post(f"/api/keys/{provider_id}", json={"api_key": key})
    assert res.status_code == 400 and detail in res.json()["detail"]
    assert provider["asked"] == [] and not env_file.exists()


def test_the_real_app_serves_the_routes():
    from steadesk.api.app import app

    assert {"/api/keys", "/api/keys/{provider_id}"} <= {r.path for r in app.routes}


def test_unknown_provider_and_missing_token(client, provider):
    assert client.post("/api/keys/nope", json={"api_key": ANT}).status_code == 404
    assert client.delete("/api/keys/nope").status_code == 404
    assert client.get("/api/keys", headers={"Authorization": "Bearer wrong"}).status_code == 401


def test_changing_and_removing_a_key_loaded_from_env_file(client, provider, env_file, monkeypatch):
    """load_dotenv() copies .env into the environment at startup; the copy must not win."""
    env_file.write_text(f"GOOGLE_CLIENT_ID=keep\nCLAUDE_API_KEY={ANT}\n")
    monkeypatch.setenv("CLAUDE_API_KEY", ANT)
    assert status(client)["from_environment"] is False

    new = ANT[:-4] + "NEW1"
    assert client.post("/api/keys/anthropic", json={"api_key": new}).status_code == 200
    assert api_keys.resolve_api_key("anthropic").api_key == new
    assert ANT not in env_file.read_text()  # the old plain-text copy is gone

    assert client.delete("/api/keys/anthropic").status_code == 204
    assert status(client)["configured"] is False
    assert "GOOGLE_CLIENT_ID=keep" in env_file.read_text()


def test_key_set_in_the_system_is_read_only(client, provider, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", ANT)
    assert status(client)["from_environment"] is True
    assert client.post("/api/keys/anthropic", json={"api_key": ANT}).status_code == 409
    assert client.delete("/api/keys/anthropic").status_code == 409
    assert provider["asked"] == []


@pytest.mark.parametrize("provider_id", ["anthropic", "openai"])
@pytest.mark.parametrize("outcome,expected", [(200, True), (401, False), (403, None), (500, None), ("offline", None)])
def test_check_key_reads_the_providers_answer(monkeypatch, provider_id, outcome, expected):
    """The real SDK clients, with the network replaced."""
    import asyncio

    from steadesk.api.routers import keys

    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, request.url.path))
        if outcome == "offline":
            raise httpx.ConnectError("offline")
        return httpx.Response(outcome, json={"data": [], "has_more": False, "object": "list"})

    for module, name in ((anthropic, "AsyncAnthropic"), (openai, "AsyncOpenAI")):
        real = getattr(module, name)
        monkeypatch.setattr(module, name, lambda real=real, **kw: real(
            **kw, http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler))))
    assert asyncio.run(keys.check_key(provider_id, "k" * 30)) is expected
    assert seen == [("GET", "/v1/models")]


def test_installed_app_keeps_data_outside_the_bundle(monkeypatch, tmp_path):
    monkeypatch.setenv("STEADESK_HOME", str(tmp_path))
    assert files.data_root() != tmp_path
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert files.data_root() == tmp_path


def test_agent_commands_do_not_inherit_secrets(monkeypatch):
    for name in ("ANTHROPIC_API_KEY", "CLAUDE_API_KEY", "OPENAI_API_KEY", "STEADESK_TOKEN"):
        monkeypatch.setenv(name, "secret")
    assert "secret" not in api_keys.env_without_secrets().values()
    assert api_keys.env_without_secrets()["PATH"] == os.environ["PATH"]


@pytest.mark.parametrize("command", [
    "cat .env", "cat ~/.steadesk/.env", "cat ~/.ssh/id_rsa", "cat ~/.steadesk/api_token", "cat ~/.steadesk/*",
    "printenv", "echo $ANTHROPIC_API_KEY", "grep -r KEY project/.env", "cat .env.local", "head ~/.aws/credentials",
    "Get-Content ~/.steadesk/.env", "Get-ChildItem env:", "echo $env:OPENAI_API_KEY",
])
def test_reading_secrets_asks_first(command):
    assert classify("shell", {"command": command}).tier == "write"


@pytest.mark.parametrize("command", [
    "ls ~/Desktop", "cat environment.md", "cat notes.txt", "ls ~/Documents/keynotes", "cat tokens.css", "ls ~/secrets-of-cooking",
])
def test_ordinary_reads_still_run(command):
    assert classify("shell", {"command": command}).tier == "read"
