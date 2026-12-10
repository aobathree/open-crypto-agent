"""The FastAPI app."""

import asyncio
import logging
import time
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass
from typing import TYPE_CHECKING

from fastapi import APIRouter, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from omnigent_client import OmnigentClient

from open_crypto_agent.agents import Agents, Transports
from open_crypto_agent.api import agents as agent_routes
from open_crypto_agent.api import operations as operation_routes
from open_crypto_agent.backup import BackupError, Backups, ensure_repo
from open_crypto_agent.bots import BotError, Bots, NoBotError
from open_crypto_agent.errors import AgentError, NoAgentError, OmnigentUnavailableError
from open_crypto_agent.mcp_tools import (
    DEFAULT_MAX_WORKERS,
    Limits,
    build_mcp,
    mcp_url,
    tools_version,
)
from open_crypto_agent.scheduler import Scheduler
from open_crypto_agent.secrets_store import (
    InOnePasswordError,
    NoSecretError,
    SecretError,
    SecretStore,
)
from open_crypto_agent.settings import DEFAULT_PORT, REPO_ROOT, config_dir

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Callable
    from pathlib import Path

    from starlette.types import ASGIApp, Receive, Scope, Send

DEFAULT_OMNIGENT_URL = "http://127.0.0.1:6767"
AGENTS_DIR = REPO_ROOT / "agents"
CLIENT_DIST = REPO_ROOT / "client" / "dist"
BACKUP_INTERVAL = 30 * 60
"""Seconds between two backups of the workspace."""

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class AppConfig:
    """What the app needs to start.

    ``config_dir`` is the folder for the secrets and the bots. ``None``
    means :func:`~open_crypto_agent.settings.config_dir`. ``client_dist`` is
    the built web client; ``None`` serves only the API. ``omnigent`` lets
    tests send the Omnigent requests somewhere else, and ``clock`` lets them
    move the time of the scheduled runs.
    """

    workspace: Path
    port: int = DEFAULT_PORT
    max_workers: int = DEFAULT_MAX_WORKERS
    omnigent_url: str = DEFAULT_OMNIGENT_URL
    agents_dir: Path = AGENTS_DIR
    config_dir: Path | None = None
    client_dist: Path | None = None
    omnigent: Transports | None = None
    clock: Callable[[], float] = time.time


@dataclass
class Services:
    """What the app made when it started. The routes use these."""

    config: AppConfig
    agents: Agents
    secrets: SecretStore
    bots: Bots
    scheduler: Scheduler
    backups: Backups
    mcp_app: ASGIApp


def create_app(config: AppConfig) -> FastAPI:
    """Make the app. It starts its parts when it starts (see :func:`lifespan`)."""
    app = FastAPI(title="Open Crypto Agent", lifespan=lifespan)
    app.state.config = config
    # The MCP tools for agents. See mcp_tools.py.
    app.mount("/mcp", _mcp)
    app.exception_handler(AgentError)(agent_error)
    app.exception_handler(SecretError)(secret_error)
    app.exception_handler(BotError)(bot_error)
    app.exception_handler(BackupError)(backup_error)
    app.include_router(agent_routes.router)
    app.include_router(operation_routes.router)
    # Keep this after all API routes.
    app.include_router(fallback)
    if config.client_dist is not None:
        serve_client(app, config.client_dist)
    return app


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
    """Start the parts of the app, and stop them when the app stops.

    This opens the secrets and the bots, makes the workspace a Git
    repository, connects to Omnigent, and starts the MCP tools. In the
    background, it backs up the workspace every :data:`BACKUP_INTERVAL`
    seconds, wakes agents on their schedule (see ``scheduler.py``), and
    installs the agents again once, so the agents that already run get the
    new tools and prompts of this version of the app (see
    :meth:`Agents.update_installed`).
    """
    config: AppConfig = app.state.config
    folder = config.config_dir or config_dir()
    secrets = SecretStore(folder / "secrets.json")
    bots = Bots(config.workspace, folder / "bots", secrets)
    try:
        if ensure_repo(config.workspace):
            log.info("made the workspace a Git repository: %s", config.workspace)
    except BackupError as error:
        log.warning("the workspace is not a Git repository: %s", error)
    # A new MCP server each time the app starts: its session manager runs
    # only once.
    mcp = build_mcp(
        lambda: app.state.services.agents, Limits(max_workers=config.max_workers)
    )
    transports = config.omnigent or Transports()
    async with OmnigentClient(
        base_url=config.omnigent_url, transport=transports.client
    ) as client:
        agents = Agents(
            client,
            base_url=config.omnigent_url,
            agents_dir=config.agents_dir,
            workspace=str(config.workspace),
            mcp_url=mcp_url(config.port),
            mcp_version=await tools_version(mcp),
            transport=transports.direct,
        )
        state = Services(
            config=config,
            agents=agents,
            secrets=secrets,
            bots=bots,
            backups=Backups(config.workspace, secrets.hidden_values),
            scheduler=Scheduler(
                lambda: agents, clock=config.clock, agents_dir=config.agents_dir
            ),
            mcp_app=mcp.streamable_http_app(),
        )
        app.state.services = state
        tasks = [
            asyncio.create_task(_back_up_often(state)),
            asyncio.create_task(state.scheduler.run()),
            asyncio.create_task(_update_installed(agents)),
        ]
        try:
            async with mcp.session_manager.run():
                yield
        finally:
            for task in tasks:
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task
            await agents.aclose()


async def _update_installed(agents: Agents) -> None:
    try:
        names = await agents.update_installed()
    except AgentError as error:
        log.warning("could not install the agents again: %s", error)
        return
    if names:
        log.info("installed the agents again: %s", ", ".join(names))


async def _back_up_often(state: Services) -> None:
    while True:
        await asyncio.sleep(BACKUP_INTERVAL)
        try:
            result = await asyncio.to_thread(state.backups.run)
        except BackupError as error:
            log.warning("backup failed: %s", error)
            continue
        log.info("backup: %s", result.message)


async def _mcp(scope: Scope, receive: Receive, send: Send) -> None:
    """Pass ``/mcp/`` to the MCP server the app started."""
    await scope["app"].state.services.mcp_app(scope, receive, send)


async def agent_error(_request: Request, error: AgentError) -> JSONResponse:
    """Turn agent errors into HTTP errors with a readable message.

    ``404`` for an unknown agent, ``502`` when Omnigent failed, and ``400``
    for the rest, like a harness that does not take an effort.
    """
    if isinstance(error, NoAgentError):
        status = 404
    elif isinstance(error, OmnigentUnavailableError):
        status = 502
    else:
        status = 400
    return JSONResponse(status_code=status, content={"detail": str(error)})


async def secret_error(_request: Request, error: SecretError) -> JSONResponse:
    if isinstance(error, NoSecretError):
        status = 404
    elif isinstance(error, InOnePasswordError):
        status = 409
    else:
        status = 400
    return JSONResponse(status_code=status, content={"detail": str(error)})


async def bot_error(_request: Request, error: BotError) -> JSONResponse:
    status = 404 if isinstance(error, NoBotError) else 400
    return JSONResponse(status_code=status, content={"detail": str(error)})


async def backup_error(_request: Request, error: BackupError) -> JSONResponse:
    return JSONResponse(status_code=400, content={"detail": str(error)})


fallback = APIRouter()


@fallback.api_route(
    "/api/{path:path}",
    methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    include_in_schema=False,
)
async def unknown_api(path: str) -> None:
    """Answer ``404`` for an unknown API route, whatever the method.

    Without this, ``serve_client`` makes a ``PUT`` or ``POST`` to an unknown
    route answer ``405 Method Not Allowed``, which hides the real problem:
    most often an app that still runs old code. Keep this after all API
    routes.
    """
    msg = f"no API route /api/{path}. If you just updated the app, restart it"
    raise HTTPException(status_code=404, detail=msg)


def serve_client(app: FastAPI, dist: Path) -> None:
    """Serve the built web client in ``dist`` (from ``pnpm build``).

    Add this after all API routes. A path that is a file in ``dist`` gets that
    file. Any other path outside ``/api`` gets ``index.html``, so the client
    can handle routes like ``/c/<id>``.
    """
    root = dist.resolve()
    index = root / "index.html"

    @app.get("/{path:path}", include_in_schema=False)
    async def client(path: str) -> FileResponse:
        if path == "api" or path.startswith("api/"):
            raise HTTPException(status_code=404)
        file = (root / path).resolve()
        if path and file.is_file() and file.is_relative_to(root):
            return FileResponse(file)
        return FileResponse(index)
