"""The routes for operations: secrets and bots."""

import ipaddress
from dataclasses import asdict
from typing import TYPE_CHECKING

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from open_crypto_agent.api import services
from open_crypto_agent.secrets_store import KINDS, SecretStore

if TYPE_CHECKING:
    from open_crypto_agent.bots import BotInfo, Bots


def require_local(request: Request) -> None:
    """Allow only calls from this machine.

    Agents and bots run on this machine. Other machines (when the app
    listens on ``0.0.0.0``) cannot read secret values or start commands.
    """
    host = request.client.host if request.client else ""
    try:
        local = ipaddress.ip_address(host).is_loopback
    except ValueError:
        local = host == "localhost"
    if not local:
        raise HTTPException(status_code=403, detail="only allowed from this machine")


router = APIRouter()


class SecretOut(BaseModel):
    name: str
    kind: str
    venue: str
    note: str
    fields: list[str]
    updated_at: int
    source: str
    readable: bool
    """``False`` when agents cannot read the values: a secret kept in
    1Password, or an LLM gateway key."""


class SecretIn(BaseModel):
    """A secret to save. A value may be a 1Password reference (``op://...``)."""

    kind: str = Field(min_length=1)
    venue: str = Field(default="", max_length=100)
    note: str = Field(default="", max_length=500)
    values: dict[str, str]


class SecretValuesOut(BaseModel):
    name: str
    kind: str
    venue: str
    values: dict[str, str]


class KindFieldOut(BaseModel):
    name: str
    required: bool
    secret: bool


class KindOut(BaseModel):
    id: str
    label: str
    fields: list[KindFieldOut]
    app_only: bool
    """``True`` for an LLM gateway, which only the app uses."""


def _secrets(request: Request) -> SecretStore:
    return services(request).secrets


@router.get("/api/secret-kinds")
def list_secret_kinds() -> list[KindOut]:
    """List the kinds of secrets and their fields."""
    return [
        KindOut(
            id=k.id,
            label=k.label,
            fields=[KindFieldOut(**asdict(f)) for f in k.fields],
            app_only=k.app_only,
        )
        for k in KINDS.values()
    ]


@router.get("/api/secrets")
def list_secrets(request: Request) -> list[SecretOut]:
    """List the saved secrets, without their values."""
    return [SecretOut(**asdict(s)) for s in _secrets(request).all()]


@router.put("/api/secrets/{name}")
def save_secret(name: str, body: SecretIn, request: Request) -> SecretOut:
    """Save a secret, or replace it. The values are never sent back here."""
    info = _secrets(request).set(
        name, body.kind, body.values, venue=body.venue, note=body.note
    )
    return SecretOut(**asdict(info))


@router.delete("/api/secrets/{name}", status_code=204)
def delete_secret(name: str, request: Request) -> None:
    """Delete a secret for good."""
    _secrets(request).delete(name)


@router.get("/api/secrets/{name}/values", dependencies=[Depends(require_local)])
def read_secret(name: str, request: Request) -> SecretValuesOut:
    """Return a secret with its values. Only from this machine.

    Agents and bots call this. The web client never does. A secret kept in
    1Password returns ``409``: only bots get its values (see ``bot_runner.py``).
    So does an LLM gateway key: only the app uses it (see ``llm_gateways.py``).
    """
    return SecretValuesOut(**asdict(_secrets(request).get(name)))


class BotOut(BaseModel):
    name: str
    folder: str
    command: list[str]
    status: str
    secrets: list[str]


class BotIn(BaseModel):
    """A bot to start. ``secrets`` are the saved secrets it gets, by name."""

    folder: str = Field(min_length=1)
    command: list[str] = Field(min_length=1)
    secrets: list[str] = Field(default_factory=list, max_length=20)


def _bots(request: Request) -> Bots:
    return services(request).bots


def _bot_out(info: BotInfo) -> BotOut:
    return BotOut(**asdict(info))


@router.get("/api/bots")
def list_bots(request: Request) -> list[BotOut]:
    """List the bots and their status."""
    return [_bot_out(b) for b in _bots(request).all()]


@router.put("/api/bots/{name}", dependencies=[Depends(require_local)])
def start_bot(name: str, body: BotIn, request: Request) -> BotOut:
    """Start a bot, or restart it. Only from this machine."""
    bot = _bots(request).start(name, body.folder, body.command, body.secrets)
    return _bot_out(bot)


@router.post("/api/bots/{name}/start")
def restart_bot(name: str, request: Request) -> BotOut:
    """Start a bot again with its saved folder and command.

    This works from other machines too, because it runs only a command
    that an agent on this machine saved before.
    """
    return _bot_out(_bots(request).restart(name))


@router.post("/api/bots/{name}/stop")
def stop_bot(name: str, request: Request) -> BotOut:
    """Stop a bot."""
    return _bot_out(_bots(request).stop(name))


@router.delete("/api/bots/{name}", status_code=204)
def delete_bot(name: str, request: Request) -> None:
    """Stop a bot and remove it from the list."""
    _bots(request).delete(name)


@router.get("/api/bots/{name}/logs")
def bot_logs(name: str, request: Request, lines: int = 200) -> list[str]:
    """Return the last lines of a bot log. Secret values are hidden."""
    return _bots(request).logs(name, max(1, min(lines, 5000)))
