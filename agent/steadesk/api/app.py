import asyncio
import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware

from steadesk.api.routers import attachments, saved_tasks, tasks, screenshot, sessions, settings, connectors, keys, models, system
from steadesk.plugins.manager import MCPManager
from steadesk.plugins.credentials import CredentialStore
from steadesk.api.auth import ALLOWED_ORIGINS, ALLOWED_ORIGIN_REGEX, TokenAuthMiddleware, load_or_create_token, token_file
from steadesk.safety.paths import PathEscapeError
from steadesk.sessions import session_store
from steadesk.settings import load_settings

logger = logging.getLogger(__name__)

# Singleton — shared by connectors router and tasks router.
mcp_manager = MCPManager()


async def _clean_up_daily() -> None:
    """Delete replay pictures past the age chosen in Settings."""
    while True:
        deleted = await asyncio.to_thread(session_store.delete_old_frames, load_settings().replay_days)
        if deleted:
            logger.info("Deleted %d old replay pictures", deleted)
        await asyncio.sleep(24 * 3600)


async def _reconnect(cred_store: CredentialStore) -> None:
    """Open the connectors that were connected last time."""
    for conn_id in await asyncio.to_thread(cred_store.list_connected):
        try:
            await mcp_manager.connect(conn_id)
            logger.info("Reconnected connector '%s'", conn_id)
        except Exception as exc:
            logger.warning("Could not reconnect connector '%s': %s", conn_id, exc)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup / shutdown lifecycle for the MCP plugin system."""
    # ── Startup ──────────────────────────────────────────────────
    cred_store = CredentialStore()
    connectors.mcp_manager = mcp_manager
    connectors.cred_store = cred_store

    cleaner = asyncio.create_task(_clean_up_daily())

    # In the background: a slow service must not hold up the app
    reconnecting = asyncio.create_task(_reconnect(cred_store))

    yield

    # ── Shutdown ─────────────────────────────────────────────────
    cleaner.cancel()
    reconnecting.cancel()
    await mcp_manager.shutdown()


app = FastAPI(title="Steadesk API", version="0.2.0", lifespan=lifespan)

# Generated per launch (or STEADESK_TOKEN); the desktop app reads it from ~/.steadesk/api_token.
API_TOKEN = load_or_create_token()
logger.info(f"API token: {'from STEADESK_TOKEN' if os.environ.get('STEADESK_TOKEN') else f'written to {token_file()}'}")

# Order matters: the last middleware added runs first. CORS must wrap auth so that
# preflight requests and 401 responses still get CORS headers.
app.add_middleware(TokenAuthMiddleware, token=API_TOKEN)
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_origin_regex=ALLOWED_ORIGIN_REGEX,
    allow_methods=["GET", "POST", "PATCH", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
)


@app.exception_handler(PathEscapeError)
async def _bad_path(_: Request, exc: PathEscapeError):
    return JSONResponse(status_code=400, content={"detail": str(exc)})


app.include_router(tasks.router)
app.include_router(screenshot.router)
app.include_router(sessions.router)
app.include_router(connectors.router)
app.include_router(models.router)
app.include_router(keys.router)
app.include_router(attachments.router)
app.include_router(saved_tasks.router)
app.include_router(settings.router)
app.include_router(system.router)
