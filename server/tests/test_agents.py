"""``Agents`` on the Omnigent emulator."""

from typing import TYPE_CHECKING

import pytest
from open_crypto_agent.agents import ROLES, Harness, Model, harness_efforts
from open_crypto_agent.chat import ToolCall
from open_crypto_agent.errors import AgentError, NoAgentError
from open_crypto_agent.schedules import Schedule
from support.omnigent import OmnigentEmulator, connect

if TYPE_CHECKING:
    from pathlib import Path


CLAUDE_EFFORTS = ("low", "medium", "high", "xhigh", "max")

pytestmark = pytest.mark.anyio


def test_harness_efforts() -> None:
    assert harness_efforts("claude-native") == CLAUDE_EFFORTS
    assert harness_efforts("codex") == (
        "none",
        "minimal",
        "low",
        "medium",
        "high",
        "xhigh",
    )
    assert harness_efforts("cursor") == ()
    assert harness_efforts("not-a-harness") == ()


COORDINATOR_LABELS = {"oca.role": "coordinator", "oca.harness": "claude-native"}


WORKER_LABELS = {"oca.role": "worker", "oca.harness": "codex"}


async def test_harnesses_come_from_builtin_agents(
    omnigent: OmnigentEmulator, agents_dir: Path
) -> None:
    agents, client = connect(omnigent, agents_dir)
    async with client:
        assert await agents.harnesses() == [
            Harness(
                id="claude-native",
                status="ready",
                efforts=CLAUDE_EFFORTS,
                family="anthropic",
            ),
            Harness(
                id="claude-sdk",
                status="needs-auth",
                label="Claude SDK",
                efforts=CLAUDE_EFFORTS,
                family="anthropic",
            ),
            Harness(
                id="codex-native",
                status="unavailable",
                efforts=harness_efforts("codex-native"),
                family="openai",
            ),
        ]


async def test_models(omnigent: OmnigentEmulator, agents_dir: Path) -> None:
    agents, client = connect(omnigent, agents_dir)
    async with client:
        assert await agents.models("claude-native") == [
            Model(
                id="claude-opus-5-5", name="Opus", default=True, efforts=CLAUDE_EFFORTS
            ),
            Model(id="claude-haiku-5-5", name="Haiku", efforts=("low", "high")),
        ]
        assert await agents.models("open-responses") == []


async def test_list_only_shows_our_agents(
    omnigent: OmnigentEmulator, agents_dir: Path
) -> None:
    omnigent.add_session({})
    odd = omnigent.add_session({"oca.role": "dashboard"})
    c1 = omnigent.add_session(COORDINATOR_LABELS, title="Main")
    w1 = omnigent.add_session(WORKER_LABELS)
    omnigent.add_session(COORDINATOR_LABELS, archived=True)
    agents, client = connect(omnigent, agents_dir)
    async with client:
        listed = await agents.list_all()
        assert [(a.id, a.role, a.name, a.harness) for a in listed] == [
            (w1, "worker", "Worker", "codex"),
            (c1, "coordinator", "Main", "claude-native"),
        ]
        assert all(a.model is None and a.status == "idle" for a in listed)
        assert [a.id for a in await agents.list_all("worker")] == [w1]
        assert await agents.list_all("research") == []
        with pytest.raises(NoAgentError):
            await agents.get(odd)


async def test_create_many(omnigent: OmnigentEmulator, agents_dir: Path) -> None:
    agents, client = connect(omnigent, agents_dir)
    async with client:
        first = await agents.create(
            "coordinator", "claude-native", "claude-haiku-5-5", "One"
        )
        second = await agents.create("worker", "claude-sdk", None, "Two", "high")
        listed = await agents.list_all()
    names = [files["config.yaml"].split("\n")[1] for files in omnigent.installed]
    assert names == ["name: coordinator-claude-native", "name: worker-claude-sdk"]
    # Every role gets the workspace rules at the end of its prompt.
    prompts = [files["AGENTS.md"] for files in omnigent.installed]
    assert prompts == [
        "You are the coordinator.\n\n# The workspace\n\n# Operations\n",
        "You are the worker.\n\n# The workspace\n\n# Operations\n",
    ]
    assert omnigent.created[0]["host_id"] == "h1"
    assert omnigent.created[0]["title"] == "One"
    assert "reasoning_effort" not in omnigent.created[0]
    assert omnigent.created[1]["reasoning_effort"] == "high"
    assert omnigent.created[1]["labels"] == {
        "oca.role": "worker",
        "oca.harness": "claude-sdk",
        "oca.schedule": "on",
        "oca.schedule.every": "30",
    }
    assert omnigent.created[0]["labels"]["oca.schedule"] == "off"
    assert first.schedule == Schedule(enabled=False, every=30)
    assert second.schedule == Schedule(enabled=True, every=30)
    assert omnigent.patched == [
        (first.id, {"model_override": "claude-haiku-5-5", "silent": True})
    ]
    assert (first.name, first.model) == ("One", "claude-haiku-5-5")
    assert (second.role, second.harness, second.effort) == (
        "worker",
        "claude-sdk",
        "high",
    )
    # Newest first.
    assert [c.name for c in listed] == ["Two", "One"]


async def test_only_some_roles_get_the_mcp_server(
    omnigent: OmnigentEmulator, agents_dir: Path
) -> None:
    url = "http://127.0.0.1:8000/mcp/"
    agents, client = connect(omnigent, agents_dir, mcp_url=url)
    async with client:
        for role in ROLES:
            await agents.create(role, "claude-native", None, role)
    has_mcp = ["open_crypto_agent" in f["config.yaml"] for f in omnigent.installed]
    assert has_mcp == [True, True, False]


async def test_update_installed_installs_each_role_and_harness_once(
    omnigent: OmnigentEmulator, agents_dir: Path
) -> None:
    omnigent.add_session(COORDINATOR_LABELS)
    omnigent.add_session(COORDINATOR_LABELS)
    omnigent.add_session(WORKER_LABELS)
    omnigent.add_session({})
    omnigent.add_session({"oca.role": "research"}, archived=True)
    url = "http://127.0.0.1:8000/mcp/"
    agents, client = connect(omnigent, agents_dir, mcp_url=url)
    async with client:
        names = await agents.update_installed()
    assert names == ["coordinator-claude-native", "worker-codex"]
    configs = [files["config.yaml"] for files in omnigent.installed]
    assert [c.split("\n")[1] for c in configs] == [
        "name: coordinator-claude-native",
        "name: worker-codex",
    ]
    assert ["open_crypto_agent" in c for c in configs] == [True, False]
    assert omnigent.created == []


async def test_create_rejects_an_unknown_harness(
    omnigent: OmnigentEmulator, agents_dir: Path
) -> None:
    agents, client = connect(omnigent, agents_dir)
    async with client:
        with pytest.raises(AgentError, match="unknown harness"):
            await agents.create("coordinator", "codex", None, "X")
        with pytest.raises(AgentError, match="unknown role"):
            await agents.create("dashboard", "claude-native", None, "X")
    assert omnigent.installed == []


async def test_create_rejects_an_effort_the_harness_does_not_take(
    omnigent: OmnigentEmulator, agents_dir: Path
) -> None:
    agents, client = connect(omnigent, agents_dir)
    async with client:
        with pytest.raises(AgentError, match="does not take effort 'none'"):
            await agents.create("research", "claude-native", None, "X", "none")
    assert omnigent.created == []


async def test_create_needs_a_host(
    omnigent: OmnigentEmulator, agents_dir: Path
) -> None:
    omnigent.set_host_online(False)
    agents, client = connect(omnigent, agents_dir)
    async with client:
        with pytest.raises(AgentError, match="omnigent start"):
            await agents.create("coordinator", "claude-native", None, "X")


async def test_unknown_or_foreign_session_is_not_found(
    omnigent: OmnigentEmulator, agents_dir: Path
) -> None:
    other = omnigent.add_session({})
    agents, client = connect(omnigent, agents_dir)
    async with client:
        for agent_id in ["nope", other]:
            with pytest.raises(NoAgentError):
                await agents.get(agent_id)
            with pytest.raises(NoAgentError):
                await agents.send(agent_id, "hi")
            with pytest.raises(NoAgentError):
                await agents.delete(agent_id)
    assert omnigent.posted == []
    assert omnigent.deleted == []


async def test_chat_rename_and_delete(
    omnigent: OmnigentEmulator, agents_dir: Path
) -> None:
    c1 = omnigent.add_session(COORDINATOR_LABELS, title="Main")
    agents, client = connect(omnigent, agents_dir)
    async with client:
        assert await agents.messages(c1) == []
        item_id = await agents.send(c1, "hello")
        omnigent.reply(c1, "Hi there", tool=("Read", '{"path": "a"}', "body"))
        messages = await agents.messages(c1)
        await agents.interrupt(c1)
        assert (await agents.rename(c1, "Renamed")).name == "Renamed"
        assert (await agents.set_model(c1, "opus")).model == "opus"
        assert (await agents.set_effort(c1, "max")).effort == "max"
        assert (await agents.set_effort(c1, None)).effort is None
        with pytest.raises(AgentError, match="does not take effort"):
            await agents.set_effort(c1, "minimal")
        await agents.delete(c1)
        assert await agents.list_all() == []
    assert [(m.role, m.text) for m in messages] == [
        ("user", "hello"),
        ("tool", ""),
        ("assistant", "Hi there"),
    ]
    assert messages[0].id == item_id
    assert messages[1].tool == ToolCall(
        name="Read", input='{"path": "a"}', output="body"
    )
    assert omnigent.sent_texts(c1) == ["hello"]
    assert omnigent.posted[1][1]["type"] == "interrupt"
    assert omnigent.patched[0] == (c1, {"title": "Renamed"})
    # Not silent, so Omnigent passes the effort to the running harness.
    assert (c1, {"reasoning_effort": "max"}) in omnigent.patched
    assert (c1, {"reasoning_effort": "default"}) in omnigent.patched
    assert omnigent.deleted == [c1]


async def test_set_schedule(omnigent: OmnigentEmulator, agents_dir: Path) -> None:
    w1 = omnigent.add_session(WORKER_LABELS)
    agents, client = connect(omnigent, agents_dir)
    async with client:
        before = await agents.get(w1)
        on = await agents.set_schedule(w1, enabled=True)
        faster = await agents.set_schedule(w1, every=10)
        with pytest.raises(AgentError, match="1 to 1440"):
            await agents.set_schedule(w1, every=0)
        listed = await agents.list_all()
    # A session from before schedules has none.
    assert before.schedule == Schedule(enabled=False, every=30)
    assert on.schedule == Schedule(enabled=True, every=30)
    assert faster.schedule == Schedule(enabled=True, every=10)
    assert listed[0].schedule == faster.schedule
    assert omnigent.session(w1)["labels"]["oca.role"] == "worker"
    assert omnigent.patched[-1] == (
        w1,
        {"labels": {"oca.schedule": "on", "oca.schedule.every": "10"}},
    )


async def test_list_reads_every_page(
    omnigent: OmnigentEmulator, agents_dir: Path
) -> None:
    oldest = omnigent.add_session(WORKER_LABELS, title="oldest")
    for _ in range(1000):
        omnigent.add_session({})
    agents, client = connect(omnigent, agents_dir)
    async with client:
        listed = await agents.list_all()
    assert [a.id for a in listed] == [oldest]


async def test_the_harness_comes_from_the_label_or_the_session(
    omnigent: OmnigentEmulator, agents_dir: Path
) -> None:
    old = omnigent.add_session({"oca.role": "worker"}, harness="codex")
    agents, client = connect(omnigent, agents_dir)
    async with client:
        assert (await agents.get(old)).harness == "codex"
        renamed = await agents.rename(old, "New")
    assert (renamed.name, renamed.harness) == ("New", "codex")
