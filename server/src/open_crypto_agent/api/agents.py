"""The routes for agents: harnesses, models, agents, chats, and the stream."""

import json
from dataclasses import asdict
from typing import TYPE_CHECKING

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from open_crypto_agent.agents import AgentInfo, Agents, check_role
from open_crypto_agent.api import services
from open_crypto_agent.chat import (
    ChatEvent,
    KeepAlive,
    MessageDone,
    ReasoningDelta,
    StatusChanged,
    TextDelta,
    ToolOutput,
    UsageChanged,
)
from open_crypto_agent.onboarding import (
    DEFAULT_LANGUAGE,
    GUIDE_FILE,
    clean_language,
    language_from_header,
    needs_onboarding,
    onboarding_message,
)
from open_crypto_agent.providers import list_providers
from open_crypto_agent.schedules import MAX_EVERY, MIN_EVERY, resolve_schedule

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

router = APIRouter()


class HarnessOut(BaseModel):
    id: str
    status: str
    label: str | None = None
    efforts: list[str]
    family: str | None = None
    """The API family of the providers it can use, like ``anthropic``."""


class ProviderOut(BaseModel):
    id: str
    kind: str
    families: dict[str, list[str]]
    """Each API family it serves (``anthropic``, ``openai``), with its models."""


class ModelOut(BaseModel):
    id: str
    name: str
    default: bool
    efforts: list[str]


class ScheduleOut(BaseModel):
    enabled: bool
    every_minutes: int


class ScheduleIn(BaseModel):
    """Send only what changes."""

    enabled: bool | None = None
    every_minutes: int | None = Field(default=None, ge=MIN_EVERY, le=MAX_EVERY)


class UsageOut(BaseModel):
    context_tokens: int | None = None
    context_window: int | None = None
    cost_usd: float | None = None


class AgentOut(BaseModel):
    id: str
    role: str
    name: str
    harness: str | None
    model: str | None
    effort: str | None
    status: str
    created_at: int
    schedule: ScheduleOut
    usage: UsageOut | None = None
    """Only for one agent, not in the list."""
    provider: str | None = None
    """The Omnigent provider. ``null`` when the harness uses its own login."""


def _agent_out(info: AgentInfo) -> AgentOut:
    data = asdict(info)
    data["schedule"] = ScheduleOut(
        enabled=info.schedule.enabled, every_minutes=info.schedule.every
    )
    return AgentOut(**data)


class CreateIn(BaseModel):
    role: str = Field(min_length=1)
    harness: str = Field(min_length=1)
    model: str | None = None
    effort: str | None = None
    name: str = Field(min_length=1, max_length=100)
    schedule: ScheduleIn | None = None
    """Leave it out for the default of the role."""
    provider: str | None = Field(default=None, max_length=64)
    """An Omnigent provider (see ``GET /api/providers``). Leave it out for the
    harness's own login."""
    language: str | None = Field(default=None, max_length=35)
    """The person's language, like ``ja`` or ``en-US`` (``navigator.language``).

    Used only for onboarding. Leave it out to use the ``Accept-Language``
    header.
    """


class UpdateIn(BaseModel):
    """Send only what changes.

    ``"model": null`` and ``"effort": null`` mean the harness default.
    """

    name: str | None = Field(default=None, min_length=1, max_length=100)
    model: str | None = None
    effort: str | None = None
    schedule: ScheduleIn | None = None


class ToolCallOut(BaseModel):
    name: str
    input: str
    output: str | None = None


class MessageOut(BaseModel):
    id: str
    role: str
    """``user``, ``assistant``, ``error``, ``reasoning``, or ``tool``."""
    text: str
    created_at: int | None = None
    tool: ToolCallOut | None = None


class SendIn(BaseModel):
    text: str = Field(min_length=1)


class SendOut(BaseModel):
    id: str


def _service(request: Request) -> Agents:
    return services(request).agents


@router.get("/api/harnesses")
async def list_harnesses(request: Request) -> list[HarnessOut]:
    """List the harnesses you can create an agent with."""
    return [HarnessOut(**asdict(h)) for h in await _service(request).harnesses()]


@router.get("/api/providers")
def get_providers() -> list[ProviderOut]:
    """List the Omnigent providers an agent can get its model from.

    They come from the ``providers:`` block of ``~/.omnigent/config.yaml``.
    The harness's own login is not in the list.
    """
    return [
        ProviderOut(
            id=p.id,
            kind=p.kind,
            families={f: list(models) for f, models in p.families.items()},
        )
        for p in list_providers()
    ]


@router.get("/api/harnesses/{harness}/models")
async def list_models(
    harness: str, request: Request, provider: str | None = None
) -> list[ModelOut]:
    """List the models for a harness. Empty if the harness cannot list them.

    With ``provider``, list the models of that Omnigent provider.
    """
    models = await _service(request).models(harness, provider)
    return [ModelOut(**asdict(m)) for m in models]


@router.get("/api/agents")
async def list_agents(request: Request, role: str | None = None) -> list[AgentOut]:
    """List the agents, newest first. ``?role=`` keeps one role.

    ``model`` is always ``null`` here.
    """
    if role is not None:
        check_role(role)
    agents = await _service(request).list_all(role)
    return [_agent_out(a) for a in agents]


@router.post("/api/agents", status_code=201)
async def create_agent(body: CreateIn, request: Request) -> AgentOut:
    """Create an agent with a role, a harness, a name, and maybe a model and effort.

    A coordinator created before the workspace has a policy starts the
    onboarding chat on its own (see ``onboarding.py``).
    """
    schedule = None
    if body.schedule is not None:
        schedule = resolve_schedule(
            body.role,
            enabled=body.schedule.enabled,
            every=body.schedule.every_minutes,
        )
    service = _service(request)
    info = await service.create(
        body.role,
        body.harness,
        body.model,
        body.name,
        body.effort,
        schedule=schedule,
        provider=body.provider or None,
    )
    config = services(request).config
    if info.role == "coordinator" and needs_onboarding(config.workspace):
        language = (
            clean_language(body.language)
            or language_from_header(request.headers.get("accept-language"))
            or DEFAULT_LANGUAGE
        )
        guide = (config.agents_dir / "coordinator" / GUIDE_FILE).read_text()
        await service.send(info.id, onboarding_message(language, guide))
        # Show the agent as busy right away, so the chat waits for its answer.
        info = await service.get(info.id)
    return _agent_out(info)


@router.get("/api/agents/{agent_id}")
async def get_agent(agent_id: str, request: Request) -> AgentOut:
    """Return one agent."""
    return _agent_out(await _service(request).get(agent_id))


@router.patch("/api/agents/{agent_id}")
async def update_agent(agent_id: str, body: UpdateIn, request: Request) -> AgentOut:
    """Rename an agent, or change its model, reasoning effort, or schedule."""
    service = _service(request)
    info = await service.get(agent_id)
    if body.name is not None:
        info = await service.rename(agent_id, body.name)
    if "model" in body.model_fields_set:
        info = await service.set_model(agent_id, body.model)
    if "effort" in body.model_fields_set:
        info = await service.set_effort(agent_id, body.effort)
    if body.schedule is not None:
        info = await service.set_schedule(
            agent_id,
            enabled=body.schedule.enabled,
            every=body.schedule.every_minutes,
        )
    return _agent_out(info)


@router.delete("/api/agents/{agent_id}", status_code=204)
async def delete_agent(agent_id: str, request: Request) -> None:
    """Delete an agent and its chat for good."""
    await _service(request).delete(agent_id)


@router.get("/api/agents/{agent_id}/messages")
async def list_messages(agent_id: str, request: Request) -> list[MessageOut]:
    """Return the chat history, oldest first."""
    messages = await _service(request).messages(agent_id)
    return [MessageOut(**asdict(m)) for m in messages]


@router.post("/api/agents/{agent_id}/messages", status_code=202)
async def send_message(agent_id: str, body: SendIn, request: Request) -> SendOut:
    """Send a message. The answer comes on the stream."""
    return SendOut(id=await _service(request).send(agent_id, body.text))


@router.post("/api/agents/{agent_id}/interrupt", status_code=204)
async def interrupt(agent_id: str, request: Request) -> None:
    """Stop the turn that is going on. The status goes back to ``idle``."""
    await _service(request).interrupt(agent_id)


def _sse(event: ChatEvent) -> str:
    match event:
        case KeepAlive():
            # An SSE comment. Clients ignore it, but it keeps proxies from
            # closing an idle stream.
            return ": keepalive\n\n"
        case TextDelta():
            name, data = "text_delta", {"delta": event.delta}
        case ReasoningDelta():
            name, data = "reasoning_delta", {"delta": event.delta}
        case MessageDone():
            name, data = "message", asdict(event.message)
        case ToolOutput():
            name, data = "tool_output", asdict(event)
        case UsageChanged():
            name, data = "usage", asdict(event.usage)
        case StatusChanged():
            name, data = "status", {"status": event.status, "error": event.error}
    return f"event: {name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


@router.get("/api/agents/{agent_id}/stream")
async def stream(agent_id: str, request: Request) -> StreamingResponse:
    """Stream live chat events as server-sent events.

    Events: ``text_delta`` (a piece of the answer), ``reasoning_delta`` (a
    piece of the agent's thinking), ``message`` (a saved message, thought,
    or tool call), ``tool_output`` (a tool call ended), ``usage`` (context
    and cost), and ``status`` (the session status). Lines that start with
    ``:`` are comments that keep the stream alive.
    """
    service = _service(request)
    await service.get(agent_id)

    async def body() -> AsyncIterator[str]:
        # Send something at once, so proxies (like the Vite dev server) pass
        # the response headers on and the browser sees the stream open.
        yield ": connected\n\n"
        async for event in service.events(agent_id):
            yield _sse(event)

    return StreamingResponse(body(), media_type="text/event-stream")
