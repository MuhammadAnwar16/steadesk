"""Connectors against a local MCP server that asks for a sign-in. Nothing leaves this computer."""

from __future__ import annotations

import asyncio
import threading
import time
import urllib.parse

import httpx
import pytest
import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, RedirectResponse
from mcp.server.fastmcp import FastMCP

from steadesk.plugins import catalog, credentials, manager, oauth
from steadesk.plugins.catalog import ConnectorDef
from steadesk.safety import policy


class Service:
    """A hosted MCP server with its own sign-in."""

    def __init__(self):
        self.valid, self.refreshes, self.registered, self.codes = {"good"}, 0, [], {}
        mcp = FastMCP("fake", stateless_http=True, json_response=True)

        @mcp.tool()
        def get_note(name: str) -> str:
            return f"note {name}"

        @mcp.tool()
        def break_it() -> str:
            raise ValueError("no such thing")

        inner = mcp.streamable_http_app()
        app = FastAPI(lifespan=lambda _: mcp.session_manager.run())

        @app.middleware("http")
        async def guard(request: Request, call_next):
            if request.url.path == "/mcp" and request.headers.get("authorization", "").removeprefix("Bearer ") not in self.valid:
                return JSONResponse({}, 401)
            return await call_next(request)

        @app.get("/.well-known/oauth-protected-resource/mcp")
        def resource():
            return {"resource": f"{self.url}/mcp", "authorization_servers": [self.url]}

        @app.get("/.well-known/oauth-authorization-server")
        def metadata():
            return {"issuer": self.url, "authorization_endpoint": f"{self.url}/authorize", "token_endpoint": f"{self.url}/oauth/token",
                    "registration_endpoint": f"{self.url}/register", "response_types_supported": ["code"],
                    "code_challenge_methods_supported": ["S256"]}

        @app.post("/register", status_code=201)
        async def register(request: Request):
            self.registered.append(await request.json())
            return {**self.registered[-1], "client_id": "c1"}

        @app.get("/authorize")
        def authorize(request: Request):
            q = request.query_params
            assert q["client_id"] == "c1" and q["code_challenge"]
            return RedirectResponse(f"{q['redirect_uri']}?code=abc&state={urllib.parse.quote(q['state'])}")

        @app.post("/oauth/token")
        async def token(request: Request):
            form = dict(urllib.parse.parse_qsl((await request.body()).decode()))
            if form["grant_type"] == "refresh_token":
                if form["refresh_token"] != f"r{self.refreshes}":
                    return JSONResponse({"error": "invalid_grant"}, 400)
                self.refreshes += 1
            else:
                assert form["code"] == "abc" and form["code_verifier"]
            self.valid = {f"t{self.refreshes}"}
            return {"access_token": f"t{self.refreshes}", "refresh_token": f"r{self.refreshes}", "expires_in": 3600, "token_type": "Bearer"}

        app.mount("/", inner)
        self.server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="error"))
        threading.Thread(target=self.server.run, daemon=True).start()
        while not self.server.started:
            time.sleep(0.01)
        self.url = f"http://127.0.0.1:{self.server.servers[0].sockets[0].getsockname()[1]}"


@pytest.fixture
def service(monkeypatch, tmp_path):
    s = Service()
    monkeypatch.setattr(credentials, "CRED_FILE", tmp_path / "connectors.enc")
    for id_, auth in (("tok", "token"), ("web", "sign_in")):
        monkeypatch.setitem(catalog.CATALOG, id_, ConnectorDef(id_, id_.title(), auth, f"{s.url}/mcp", token_label="Token"))
    yield s
    s.server.should_exit = True


@pytest.fixture
def router(service, monkeypatch):
    from steadesk.api.routers import connectors

    store = credentials.CredentialStore()
    monkeypatch.setattr(connectors, "cred_store", store)
    monkeypatch.setattr(connectors, "_errors", {})
    connectors.store = store
    return connectors


def use(router, scenario):
    async def go():
        router.mcp_manager = manager.MCPManager(router.store)
        app = FastAPI()
        app.include_router(router.router)
        try:
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://t") as api:
                await asyncio.wait_for(scenario(api, router.mcp_manager), 30)
        finally:
            await router.mcp_manager.shutdown()
            router.mcp_manager = None

    asyncio.run(go())


async def status(api, connector):
    return next(c for c in (await api.get("/api/connectors/")).json() if c["id"] == connector)


def test_connect_with_a_token(service, router):
    async def scenario(api, mcp):
        refused = await api.post("/api/connectors/tok/connect", json={"api_key": "wrong"})
        assert refused.status_code == 502 and "didn't accept" in refused.text or "sign in again" in refused.text
        assert "wrong" not in refused.text and router.store.get("tok") is None
        assert (await api.post("/api/connectors/tok/connect", json={"api_key": "a b"})).status_code == 400

        ok = await api.post("/api/connectors/tok/connect", json={"api_key": " good "})
        assert ok.json()["connected"] and {t["name"] for t in ok.json()["tools"]} == {"get_note", "break_it"}
        assert await mcp.call_tool("tok", "get_note", {"name": "x"}) == "note x"
        with pytest.raises(RuntimeError, match="no such thing"):
            await mcp.call_tool("tok", "break_it", {})
        assert [t["name"] for t in mcp.get_all_tools()] == ["tok__get_note", "tok__break_it"]
        assert b"good" not in credentials.CRED_FILE.read_bytes()

        assert (await api.delete("/api/connectors/tok")).json()["disconnected"]
        assert not mcp.is_connected("tok") and router.store.get("tok") is None

    use(router, scenario)


def test_sign_in_refresh_and_reconnect(service, router):
    async def scenario(api, mcp):
        url = (await api.post("/api/connectors/web/connect")).json()["auth_url"]
        assert url.startswith(f"{service.url}/authorize")
        assert service.registered[0]["client_name"] == "Steadesk"
        async with httpx.AsyncClient(follow_redirects=True) as browser:
            assert "Signed in" in (await browser.get(url)).text
        while not (await status(api, "web"))["connected"]:
            assert (await status(api, "web"))["error"] is None
            await asyncio.sleep(0.05)
        saved = router.store.get("web")
        assert saved["access_token"] == "t0" and saved["token_url"] == f"{service.url}/oauth/token"

        # The service drops the token: a new one is fetched and saved, without a browser
        service.valid = set()
        assert await mcp.call_tool("web", "get_note", {"name": "y"}) == "note y"
        assert router.store.get("web")["access_token"] == "t1" and service.refreshes == 1

        # Next launch, long after the token ran out
        await mcp.disconnect("web")
        router.store.set("web", {**router.store.get("web"), "expires_at": 1})
        later = manager.MCPManager(router.store)
        assert len(await later.connect("web")) == 2 and service.refreshes == 2
        await later.disconnect("web")

        # Access withdrawn: says what to do, and never opens a browser
        router.store.set("web", {**router.store.get("web"), "refresh_token": "old", "expires_at": 1})
        with pytest.raises(oauth.SignInError, match="sign in again"):
            await later.connect("web")

    use(router, scenario)


def test_sign_in_cancelled_or_forged(service, router):
    async def scenario(api, mcp):
        url = (await api.post("/api/connectors/web/connect")).json()["auth_url"]
        back = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(url).query))["redirect_uri"]
        assert back.startswith("http://127.0.0.1:")
        async with httpx.AsyncClient() as browser:
            assert (await browser.get(f"{back}?error=access_denied")).status_code == 400
        while not (error := (await status(api, "web"))["error"]):
            await asyncio.sleep(0.05)
        assert "cancelled" in error and router.store.get("web") is None

        async with oauth.CallbackServer("expected") as callback, httpx.AsyncClient() as browser:
            assert (await browser.get(f"{callback.redirect_uri}?code=evil&state=other")).status_code == 400
            assert (await browser.get(f"{callback.redirect_uri}?code=real&state=expected")).status_code == 200
            assert (await callback.answer())[0] == "real"

    use(router, scenario)


def test_google_needs_a_client_id(service, router, monkeypatch):
    for name in ("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET"):
        monkeypatch.delenv(name, raising=False)

    async def scenario(api, mcp):
        assert (await status(api, "gcalendar"))["missing"] == ["GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET"]
        assert (await api.post("/api/connectors/gcalendar/connect")).status_code == 409

    use(router, scenario)


def test_google_sign_in(service, router, monkeypatch):
    monkeypatch.setattr(oauth, "GOOGLE_TOKEN", f"{service.url}/oauth/token")

    async def go():
        async def visit(url):
            q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(url).query))
            assert q["access_type"] == "offline" and q["code_challenge_method"] == "S256" and "drive.readonly" in q["scope"]
            async with httpx.AsyncClient() as browser:
                await browser.get(f"{q['redirect_uri']}?code=abc&state={q['state']}")

        visits = []
        result = await oauth.sign_in_google(
            catalog.CATALOG["gdrive"], "id", "secret", lambda url: visits.append(asyncio.ensure_future(visit(url))))
        assert result["access_token"] == "t0" and result["expires_at"] > time.time()

    asyncio.run(go())


@pytest.mark.parametrize("tool,tier,sensitive", [
    ("github__list_issues", "read", False), ("github__issue_read", "read", False), ("notion__notion-search", "read", False),
    ("spotify__getNowPlaying", "read", False),
    ("notion__notion-create-pages", "write", False), ("linear__save_issue", "write", False), ("spotify__playMusic", "write", False),
    ("github__push_files", "write", True), ("github__merge_pull_request", "write", True), ("gmail__send_email", "write", True),
    ("github__get_and_delete", "write", True), ("x__frobnicate", "write", True),
])
def test_connector_tools_ask_unless_they_clearly_read(tool, tier, sensitive):
    verdict = policy.classify(tool, {})
    assert (verdict.tier, verdict.sensitive) == (tier, sensitive)
