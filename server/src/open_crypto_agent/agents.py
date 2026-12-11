"""Agents: Omnigent chat sessions, each with one role.

A role is one agent definition in the repository, in ``agents/<role>/``.
The built-in roles are the coordinator, the research agent, and the worker.
You can have many agents of each role. Each one runs on one harness and is
one long chat.
"""

from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import httpx  # omnigent-client uses it, so it is always there.
import httpx2
from omnigent.util.reasoning_effort import EFFORT_ORDER, efforts_for_harness
from omnigent_client import OmnigentError

# The session rows that SessionsNamespace returns. omnigent-client does not
# export them by name. The version is pinned, and test_omnigent_contract.py
# fails if they change.
from omnigent_client._sessions import Session, SessionListItem

from open_crypto_agent.bundle import (
    MCP_ROLES,
    OPERATIONS_FILE,
    WORKSPACE_FILE,
    agent_name,
    bundle_agent,
)
from open_crypto_agent.chat import (
    ChatEvent,
    ChatMessage,
    Usage,
    items_to_messages,
    stream_event_to_chat_event,
)
from open_crypto_agent.errors import AgentError, NoAgentError, OmnigentUnavailableError
from open_crypto_agent.providers import check_provider, family
from open_crypto_agent.schedules import (
    Schedule,
    check_every,
    default_schedule,
    schedule_from_labels,
    schedule_labels,
)

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, AsyncIterator
    from pathlib import Path

    from omnigent_client import OmnigentClient

ROLES = ("coordinator", "research", "worker")
"""The built-in roles. Each one has a folder ``agents/<role>/``."""

ROLE_LABEL_KEY = "oca.role"
HARNESS_LABEL_KEY = "oca.harness"
PROVIDER_LABEL_KEY = "oca.provider"
"""The Omnigent provider of an agent. Not there for the harness's own login."""


@dataclass(frozen=True)
class Harness:
    """A harness you can run an agent on.

    ``status`` is ``ready``, ``needs-auth``, ``binary-missing``, or
    ``unavailable``, as the Omnigent host reports it. ``label`` is the
    name Omnigent gives the harness, if it gives one. ``efforts`` are the
    reasoning efforts the harness takes, weakest first. Empty if it takes none.
    ``family`` is the API family of the providers it can use, like
    ``anthropic`` (see ``providers.py``), or ``None`` if it can use none.
    """

    id: str
    status: str
    label: str | None = None
    efforts: tuple[str, ...] = ()
    family: str | None = None


@dataclass(frozen=True)
class Model:
    """A model a harness can use.

    ``efforts`` are the reasoning efforts this model takes, weakest first.
    """

    id: str
    name: str
    default: bool = False
    efforts: tuple[str, ...] = ()


@dataclass(frozen=True)
class AgentInfo:
    """One agent: an Omnigent session with a role.

    ``model`` and ``effort`` are ``None`` for the harness default.
    ``provider`` is ``None`` when the harness uses its own login.
    """

    id: str
    role: str
    name: str
    harness: str | None
    model: str | None
    status: str
    created_at: int
    effort: str | None = None
    schedule: Schedule = field(default_factory=Schedule)
    usage: Usage | None = None
    """``None`` in the list. :meth:`Agents.get` fills it in."""
    provider: str | None = None


@dataclass(frozen=True)
class Transports:
    """Where the Omnigent requests go. ``None`` is the network.

    ``client`` is for ``OmnigentClient`` (``httpx``), ``direct`` for the
    routes the app calls itself (``httpx2``). Tests use these to talk to an
    emulator instead of a real server.
    """

    client: httpx.AsyncBaseTransport | None = None
    direct: httpx2.AsyncBaseTransport | None = None


def _omnigent_error(
    what: str, status: int | None, text: str, agent_id: str | None
) -> AgentError:
    """Return the error for an Omnigent answer with ``status``."""
    if status is None or status >= httpx2.codes.INTERNAL_SERVER_ERROR:
        return OmnigentUnavailableError(what, text)
    if status == httpx2.codes.NOT_FOUND and agent_id is not None:
        return NoAgentError(agent_id)
    return AgentError(f"could not {what}: {text}")


def check_role(role: str) -> None:
    """Raise :class:`AgentError` if ``role`` is not a built-in role."""
    if role not in ROLES:
        allowed = ", ".join(ROLES)
        msg = f"unknown role {role!r} (roles: {allowed})"
        raise AgentError(msg)


def default_name(role: str) -> str:
    """Return the name of an agent of ``role`` that has no title."""
    names = {"coordinator": "Coordinator", "research": "Research agent"}
    return names.get(role, role.capitalize())


def harness_efforts(harness: str) -> tuple[str, ...]:
    """Return the reasoning efforts ``harness`` takes, weakest first.

    This is the list Omnigent itself checks against. A harness Omnigent does
    not know gets an empty list, so the app does not offer a choice for it.
    """
    known = efforts_for_harness(harness) or frozenset()
    return tuple(effort for effort in EFFORT_ORDER if effort in known)


def model_efforts(row: dict[str, Any], harness: str) -> tuple[str, ...]:
    """Return the reasoning efforts of one ``model-options`` row.

    Some harnesses (like ``codex-native``) list the efforts of each model.
    The others do not, so the model takes all the efforts of its harness.
    """
    listed = [
        option.get("reasoningEffort")
        for option in row.get("supportedReasoningEfforts") or []
        if isinstance(option, dict)
    ]
    found = tuple(e for e in dict.fromkeys(listed) if isinstance(e, str) and e)
    return found or harness_efforts(harness)


def _check_effort(harness: str, effort: str | None) -> None:
    if effort is None:
        return
    efforts = harness_efforts(harness)
    if effort not in efforts:
        allowed = ", ".join(efforts) or "none"
        msg = f"{harness} does not take effort {effort!r} (it takes: {allowed})"
        raise AgentError(msg)


def harness_status(value: object) -> str:
    """Turn a host's harness readiness value into a status word."""
    if value is True:
        return "ready"
    if isinstance(value, str) and value:
        return value
    return "unavailable"


PAGE_SIZE = 1000
"""Sessions per page when the app lists them. Omnigent takes at most 1000."""


def _agent_info(session: Session | SessionListItem) -> AgentInfo:
    """Return the agent of one of our sessions.

    Only one ``Session`` has the model and the usage. The list does not.
    """
    role = session.labels[ROLE_LABEL_KEY]
    if isinstance(session, Session):
        harness = session.labels.get(HARNESS_LABEL_KEY) or session.harness
        model = session.model_override or session.llm_model
        usage = Usage(
            context_tokens=session.last_total_tokens,
            context_window=session.context_window,
            cost_usd=session.total_cost_usd,
        )
    else:
        harness, model, usage = session.labels.get(HARNESS_LABEL_KEY), None, None
    return AgentInfo(
        id=session.id,
        role=role,
        name=session.title or default_name(role),
        harness=harness,
        model=model,
        status=session.status,
        created_at=session.created_at,
        effort=session.reasoning_effort,
        schedule=schedule_from_labels(session.labels),
        usage=usage,
        provider=session.labels.get(PROVIDER_LABEL_KEY) or None,
    )


class Agents:
    """The agents of this app, on an Omnigent server.

    ``agents_dir`` is the ``agents/`` folder: one folder per role, and the
    shared ``WORKSPACE.md``. ``mcp_url`` is where the coordinator and
    research agents reach the app's MCP tools. ``None`` leaves them out.
    ``mcp_version`` is the version of those tools (see :func:`bundle_agent`).
    """

    def __init__(  # noqa: PLR0913 - keyword-only settings.
        self,
        client: OmnigentClient,
        *,
        base_url: str,
        agents_dir: Path,
        workspace: str,
        mcp_url: str | None = None,
        mcp_version: str | None = None,
        transport: httpx2.AsyncBaseTransport | None = None,
    ) -> None:
        self._client = client
        self._agents_dir = agents_dir
        self._mcp_url = mcp_url
        self._mcp_version = mcp_version
        self._workspace = workspace
        # omnigent-client has no calls for agents, hosts, model options, and
        # session titles, so this client calls those Omnigent routes directly.
        self._http = httpx2.AsyncClient(
            base_url=base_url.rstrip("/"), transport=transport
        )

    async def aclose(self) -> None:
        await self._http.aclose()

    @asynccontextmanager
    async def _calling(
        self, what: str, agent_id: str | None = None
    ) -> AsyncGenerator[None]:
        """Turn every Omnigent failure in the block into an :class:`AgentError`.

        ``what`` says what the app tried, like ``rename the agent``. A
        connection error, a timeout, or a ``5xx`` answer is an
        :class:`OmnigentUnavailableError`. A ``404`` for ``agent_id`` is a
        :class:`NoAgentError`. Any other ``4xx`` keeps Omnigent's message.
        """
        try:
            yield
        except OmnigentError as error:
            raise _omnigent_error(
                what, error.status_code, str(error), agent_id
            ) from error
        except (httpx.TransportError, httpx2.TransportError) as error:
            raise OmnigentUnavailableError(
                what, str(error) or type(error).__name__
            ) from error

    def _check(
        self, response: httpx2.Response, what: str, agent_id: str | None = None
    ) -> None:
        """Raise like :meth:`_calling` if ``response`` is an error."""
        if response.status_code >= httpx2.codes.BAD_REQUEST:
            text = f"{response.status_code} {response.text}"
            raise _omnigent_error(what, response.status_code, text, agent_id)

    async def _get_json(self, path: str, what: str) -> Any:  # noqa: ANN401 - JSON.
        async with self._calling(what):
            response = await self._http.get(path)
        self._check(response, what)
        return response.json()

    async def _host(self) -> dict[str, Any]:
        hosts = (await self._get_json("/v1/hosts", "list the hosts")).get("hosts") or []
        online = [
            h
            for h in hosts
            if h.get("status") == "online" and not h.get("sandbox_provider")
        ]
        if not online:
            msg = "no Omnigent host is online. Run `omnigent start` first."
            raise AgentError(msg)
        return online[0]

    async def harnesses(self) -> list[Harness]:
        """List the harnesses the Omnigent web UI offers, with host status.

        The list is the harnesses of the server's built-in agents, which
        is what the web UI shows when you start a new session.
        """
        return await self._harnesses(await self._host())

    async def _harnesses(self, host: dict[str, Any]) -> list[Harness]:
        catalog = await self._get_json("/v1/agents", "list the harnesses")
        agents = catalog.get("data") or []
        names = sorted(
            {a["harness"] for a in agents if a.get("builtin") and a.get("harness")}
        )
        readiness = host.get("configured_harnesses") or {}
        labels = await self._harness_labels()
        return [
            Harness(
                id=name,
                status=harness_status(readiness.get(name)),
                label=labels.get(name),
                efforts=harness_efforts(name),
                family=family(name),
            )
            for name in names
        ]

    async def _harness_labels(self) -> dict[str, str]:
        """Return the display names Omnigent has for some harnesses."""
        async with self._calling("list the harness names"):
            response = await self._http.get("/v1/harnesses")
        if response.status_code >= httpx2.codes.BAD_REQUEST:
            # Names are nice to have. The list works without them.
            return {}
        return {
            str(row["id"]): str(row["label"])
            for row in response.json().get("data") or []
            if isinstance(row, dict) and row.get("id") and row.get("label")
        }

    async def models(self, harness: str, provider: str | None = None) -> list[Model]:
        """List the models the host offers for ``harness``.

        With ``provider``, list the models of that Omnigent provider instead
        (see ``providers.py``), the default first. They have no efforts: the
        app does not know which ones a gateway takes.
        """
        if provider:
            found = check_provider(provider, harness)
            ids = found.families[family(harness) or ""]
            return [Model(id=m, name=m, default=i == 0) for i, m in enumerate(ids)]
        host_id = (await self._host())["host_id"]
        path = f"/v1/hosts/{host_id}/harnesses/{harness}/model-options"
        async with self._calling("list the models"):
            response = await self._http.get(path)
        if response.status_code >= httpx2.codes.BAD_REQUEST:
            # Some harnesses cannot list models. The client then lets the
            # person keep the harness default.
            return []
        return [
            Model(
                id=str(row.get("model") or row["id"]),
                name=str(row.get("displayName") or row["id"]),
                default=bool(row.get("isDefault")),
                efforts=model_efforts(row, harness),
            )
            for row in response.json().get("models") or []
            if isinstance(row, dict) and row.get("id")
        ]

    async def list_all(self, role: str | None = None) -> list[AgentInfo]:
        """Return all agents, or the agents of one role, newest first.

        The list does not know the model. :meth:`get` returns it.
        """
        sessions: list[SessionListItem] = []
        after = None
        while True:
            # Omnigent lists every session on this machine, also the ones
            # made in its own web UI, so there may be more than one page.
            async with self._calling("list the agents"):
                page = await self._client.sessions.list(limit=PAGE_SIZE, after=after)
            sessions += page
            if len(page) < PAGE_SIZE:
                break
            after = page[-1].id
        return [
            _agent_info(item)
            for item in sessions
            if item.labels.get(ROLE_LABEL_KEY) in ROLES
            and (role is None or item.labels[ROLE_LABEL_KEY] == role)
            and not item.archived
        ]

    async def _owned(self, agent_id: str, *, items: bool = False) -> Session:
        """Return the session of one of our agents, maybe with its items."""
        async with self._calling("read the agent", agent_id):
            session = await self._client.sessions.get(agent_id, include_items=items)
        if session.labels.get(ROLE_LABEL_KEY) not in ROLES:
            # Another Omnigent session, not one of ours.
            raise NoAgentError(agent_id)
        return session

    async def get(self, agent_id: str) -> AgentInfo:
        """Return one agent, with its model."""
        return _agent_info(await self._owned(agent_id))

    async def create(  # noqa: PLR0913 - optional choices.
        self,
        role: str,
        harness: str,
        model: str | None,
        name: str,
        effort: str | None = None,
        *,
        schedule: Schedule | None = None,
        provider: str | None = None,
    ) -> AgentInfo:
        """Create an agent of ``role`` on ``harness``, named ``name``.

        ``model`` and ``effort`` are ``None`` for the harness default.
        ``schedule`` is ``None`` for the default of the role
        (see :func:`default_schedule`). ``provider`` is an Omnigent provider
        to get the model from (see ``providers.py``), or ``None`` for the
        harness's own login. With a provider and no model, the agent gets
        the provider's default model.
        """
        check_role(role)
        schedule = schedule or default_schedule(role)
        check_every(schedule.every)
        host = await self._host()
        known = {h.id for h in await self._harnesses(host)}
        if harness not in known:
            msg = f"unknown harness {harness!r}"
            raise AgentError(msg)
        _check_effort(harness, effort)
        if provider:
            check_provider(provider, harness)
        omnigent_agent_id = await self.install(role, harness, provider)
        async with self._calling("create the agent"):
            session = await self._client.sessions.create_from_agent_id(
                omnigent_agent_id,
                title=name,
                labels={
                    ROLE_LABEL_KEY: role,
                    HARNESS_LABEL_KEY: harness,
                    **({PROVIDER_LABEL_KEY: provider} if provider else {}),
                    **schedule_labels(schedule),
                },
                workspace=self._workspace,
                host_id=host["host_id"],
                # Set before the harness starts, so a native terminal like
                # claude-native starts with `--effort <effort>`.
                reasoning_effort=effort,
            )
        if model:
            session = await self._set_model(session.id, model)
        return _agent_info(session)

    async def install(
        self, role: str, harness: str, provider: str | None = None
    ) -> str:
        """Install the Omnigent agent for ``role`` on ``harness``. Return its id.

        ``provider`` is the Omnigent provider, or ``None`` for the harness's
        own login.

        Installing the same files again returns the same id and changes
        nothing.
        """
        bundle = bundle_agent(
            self._agents_dir / role,
            role,
            harness,
            rules=[
                self._agents_dir / WORKSPACE_FILE,
                self._agents_dir / OPERATIONS_FILE,
            ],
            mcp_url=self._mcp_url if role in MCP_ROLES else None,
            mcp_version=self._mcp_version,
            provider=provider,
        )
        what = f"install the {role} agent"
        async with self._calling(what):
            response = await self._http.post(
                "/v1/agents",
                files={"bundle": ("bundle.tar.gz", bundle, "application/gzip")},
            )
        self._check(response, what)
        return str(response.json()["id"])

    async def update_installed(self) -> list[str]:
        """Install again the Omnigent agents that the agents of this app use.

        The app installs an Omnigent agent only when it creates an agent.
        So after an update of this app (new MCP tools, a new ``AGENTS.md``),
        the old agents would keep the old version. Omnigent gives the new
        version to each session that uses the agent: new tools on its next
        turn, and a new prompt the next time its harness starts.

        Installing the same files again changes nothing. Returns the names
        of the Omnigent agents, like ``coordinator-claude-native``.
        """
        installed = sorted(
            {
                (agent.role, agent.harness, agent.provider or "")
                for agent in await self.list_all()
                if agent.harness is not None
            }
        )
        for role, harness, provider in installed:
            await self.install(role, harness, provider or None)
        return [
            agent_name(role, harness, provider or None)
            for role, harness, provider in installed
        ]

    async def rename(self, agent_id: str, name: str) -> AgentInfo:
        """Rename an agent."""
        await self._owned(agent_id)
        what = "rename the agent"
        async with self._calling(what, agent_id):
            response = await self._http.patch(
                f"/v1/sessions/{agent_id}", json={"title": name}
            )
        self._check(response, what, agent_id)
        # Omnigent answers with the changed session.
        return _agent_info(Session.from_dict(response.json()))

    async def set_model(self, agent_id: str, model: str | None) -> AgentInfo:
        """Change the model. ``None`` goes back to the harness default."""
        await self._owned(agent_id)
        return _agent_info(await self._set_model(agent_id, model))

    async def _set_model(self, agent_id: str, model: str | None) -> Session:
        async with self._calling("change the model", agent_id):
            # silent: do not add a "[System: model changed]" message to the
            # chat, which would also start a new turn.
            return await self._client.sessions.set_model_override(
                agent_id, model_override=model, silent=True
            )

    async def set_effort(self, agent_id: str, effort: str | None) -> AgentInfo:
        """Change the reasoning effort. ``None`` goes back to the default.

        Not silent: Omnigent passes the change to a running harness. For
        claude-native it types ``/effort <effort>`` in the terminal. Unlike a
        model change, this adds no message to the chat.
        """
        info = await self.get(agent_id)
        if info.harness is not None:
            _check_effort(info.harness, effort)
        async with self._calling("change the effort", agent_id):
            session = await self._client.sessions.set_reasoning_effort(
                agent_id, reasoning_effort=effort
            )
        return _agent_info(session)

    async def set_schedule(
        self, agent_id: str, *, enabled: bool | None = None, every: int | None = None
    ) -> AgentInfo:
        """Turn the schedule on or off, or change its minutes.

        ``None`` keeps what the agent has now.
        """
        info = await self.get(agent_id)
        schedule = info.schedule.with_changes(enabled=enabled, every=every)
        async with self._calling("change the schedule", agent_id):
            session = await self._client.sessions.set_labels(
                agent_id, schedule_labels(schedule)
            )
        return _agent_info(session)

    async def delete(self, agent_id: str) -> None:
        """Delete an agent and its chat for good."""
        await self._owned(agent_id)
        async with self._calling("delete the agent", agent_id):
            await self._client.sessions.delete(agent_id)

    async def messages(self, agent_id: str) -> list[ChatMessage]:
        """Return the chat history, oldest first."""
        session = await self._owned(agent_id, items=True)
        return items_to_messages(session.items)

    async def send(self, agent_id: str, text: str) -> str:
        """Send a user message. Returns the new item id."""
        await self._owned(agent_id)
        event = {
            "type": "message",
            "data": {"role": "user", "content": [{"type": "input_text", "text": text}]},
        }
        async with self._calling("send the message", agent_id):
            result = await self._client.sessions.post_event(agent_id, event)
        return str(result.get("item_id", ""))

    async def interrupt(self, agent_id: str) -> None:
        """Stop the turn that is going on, if there is one."""
        await self._owned(agent_id)
        async with self._calling("stop the agent", agent_id):
            await self._client.sessions.interrupt(agent_id)

    async def events(self, agent_id: str) -> AsyncIterator[ChatEvent]:
        """Follow an agent live. It does not replay old events.

        Call :meth:`get` first to check that the agent exists. If Omnigent
        stops answering, this raises an :class:`AgentError`.
        """
        async with self._calling("follow the agent", agent_id):
            async for event in self._client.sessions.stream(agent_id):
                chat_event = stream_event_to_chat_event(event)
                if chat_event is not None:
                    yield chat_event
