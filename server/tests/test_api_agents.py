"""The agent routes, on the real ``Agents`` and the Omnigent emulator.

Each test calls the API like the web client does, then checks what reached
Omnigent and what the API answered.
"""

from __future__ import annotations

from http import HTTPStatus
from typing import TYPE_CHECKING, Any

import pytest
from conftest import APP_URL, LOCAL
from fastapi.testclient import TestClient
from open_crypto_agent.app import AGENTS_DIR
from open_crypto_agent.mcp_tools import build_mcp, tools_version
from support.omnigent import Clock, OmnigentEmulator, sse_events, wait_until

if TYPE_CHECKING:
    from collections.abc import Callable

    from fastapi import FastAPI

CLAUDE_EFFORTS = ["low", "medium", "high", "xhigh", "max"]


def create(client: TestClient, role: str = "worker", **extra: object) -> Any:  # noqa: ANN401
    body = {"role": role, "harness": "claude-native", "name": "X", **extra}
    response = client.post("/api/agents", json=body)
    assert response.status_code == HTTPStatus.CREATED, response.text
    return response.json()


def test_list_harnesses_and_models(client: TestClient) -> None:
    harnesses = client.get("/api/harnesses").json()
    models = client.get("/api/harnesses/claude-native/models").json()
    none = client.get("/api/harnesses/open-responses/models").json()
    assert [(h["id"], h["status"], h["label"]) for h in harnesses] == [
        ("claude-native", "ready", None),
        ("claude-sdk", "needs-auth", "Claude SDK"),
        ("codex-native", "unavailable", None),
    ]
    assert harnesses[0]["efforts"] == CLAUDE_EFFORTS
    assert models == [
        {
            "id": "claude-opus-5-5",
            "name": "Opus",
            "default": True,
            "efforts": CLAUDE_EFFORTS,
        },
        {
            "id": "claude-haiku-5-5",
            "name": "Haiku",
            "default": False,
            "efforts": ["low", "high"],
        },
    ]
    # This harness cannot list models: the person keeps the default.
    assert none == []


def test_unknown_agent_is_404(client: TestClient) -> None:
    responses = [
        client.get("/api/agents/nope"),
        client.patch("/api/agents/nope", json={"name": "x"}),
        client.delete("/api/agents/nope"),
        client.get("/api/agents/nope/messages"),
        client.post("/api/agents/nope/messages", json={"text": "hi"}),
        client.post("/api/agents/nope/interrupt"),
        client.get("/api/agents/nope/stream"),
    ]
    assert [r.status_code for r in responses] == [HTTPStatus.NOT_FOUND] * 7
    assert responses[0].json() == {"detail": "no agent with id 'nope'"}


def test_create_a_worker(client: TestClient, omnigent: OmnigentEmulator) -> None:
    worker = create(client, "worker", name="carry")
    assert worker == {
        "id": worker["id"],
        "role": "worker",
        "name": "carry",
        "harness": "claude-native",
        "model": None,
        "effort": None,
        "status": "idle",
        "created_at": worker["created_at"],
        "schedule": {"enabled": True, "every_minutes": 30},
        "usage": {"context_tokens": None, "context_window": None, "cost_usd": None},
        "provider": None,
    }
    [files] = omnigent.installed
    config = files["config.yaml"]
    assert "\nname: worker-claude-native\n" in config
    assert "    harness: claude-native\n" in config
    # Workers do not get the app's MCP tools.
    assert "open_crypto_agent" not in config
    # The workspace rules, then the operations rules, end every prompt.
    rules = (AGENTS_DIR / "WORKSPACE.md").read_text().rstrip("\n")
    operations = (AGENTS_DIR / "OPERATIONS.md").read_text()
    assert files["AGENTS.md"].endswith(rules + "\n\n" + operations)
    assert omnigent.session(worker["id"])["labels"]["oca.schedule"] == "on"


@pytest.mark.anyio
async def test_a_coordinator_gets_the_mcp_tools(
    client: TestClient, omnigent: OmnigentEmulator
) -> None:
    create(client, "coordinator")
    version = await tools_version(build_mcp(lambda: None))  # ty: ignore[invalid-argument-type]
    config = omnigent.installed[0]["config.yaml"]
    assert f"    url: http://127.0.0.1:8000/mcp/?v={version}\n" in config


def test_create_list_and_get(client: TestClient) -> None:
    assert client.get("/api/agents").json() == []
    first = create(client, "coordinator", name="One", language="en")
    second = create(
        client, "worker", name="Two", model="claude-haiku-5-5", effort="high"
    )
    listed = client.get("/api/agents").json()
    got = client.get(f"/api/agents/{second['id']}").json()
    workers = client.get("/api/agents?role=worker").json()
    bad_role = client.get("/api/agents?role=dashboard")
    no_name = client.post(
        "/api/agents", json={"role": "worker", "harness": "claude-native"}
    )
    no_role = client.post("/api/agents", json={"harness": "claude-native", "name": "X"})
    assert first["schedule"] == {"enabled": False, "every_minutes": 30}
    assert (second["model"], second["effort"]) == ("claude-haiku-5-5", "high")
    # Newest first. The list has no model and no usage.
    assert [(a["name"], a["model"], a["usage"]) for a in listed] == [
        ("Two", None, None),
        ("One", None, None),
    ]
    assert got["model"] == "claude-haiku-5-5"
    assert [a["id"] for a in workers] == [second["id"]]
    assert bad_role.status_code == HTTPStatus.BAD_REQUEST
    assert "unknown role 'dashboard'" in bad_role.json()["detail"]
    assert no_name.status_code == HTTPStatus.UNPROCESSABLE_CONTENT
    assert no_role.status_code == HTTPStatus.UNPROCESSABLE_CONTENT


def test_create_checks_the_harness_and_effort(
    client: TestClient, omnigent: OmnigentEmulator
) -> None:
    body = {"role": "worker", "name": "X"}
    unknown = client.post("/api/agents", json=body | {"harness": "claude-sdk2"})
    effort = client.post(
        "/api/agents", json=body | {"harness": "claude-native", "effort": "none"}
    )
    assert unknown.status_code == HTTPStatus.BAD_REQUEST
    assert "unknown harness 'claude-sdk2'" in unknown.json()["detail"]
    assert effort.status_code == HTTPStatus.BAD_REQUEST
    assert "does not take effort 'none'" in effort.json()["detail"]
    assert omnigent.created == []


def test_change_name_model_effort_and_schedule(client: TestClient) -> None:
    agent = create(client)
    url = f"/api/agents/{agent['id']}"
    renamed = client.patch(url, json={"name": "Main"}).json()
    changed = client.patch(url, json={"model": "claude-haiku-5-5"}).json()
    effort = client.patch(url, json={"effort": "high"}).json()
    everything = client.patch(
        url,
        json={
            "name": "Both",
            "model": None,
            "effort": None,
            "schedule": {"enabled": False, "every_minutes": 10},
        },
    ).json()
    empty = client.patch(url, json={"name": ""})
    too_long = client.patch(url, json={"schedule": {"every_minutes": 2000}})
    bad_effort = client.patch(url, json={"effort": "minimal"})
    assert renamed["name"] == "Main"
    assert (changed["name"], changed["model"]) == ("Main", "claude-haiku-5-5")
    assert (effort["model"], effort["effort"]) == ("claude-haiku-5-5", "high")
    assert everything["name"] == "Both"
    assert (everything["model"], everything["effort"]) == (None, None)
    assert everything["schedule"] == {"enabled": False, "every_minutes": 10}
    assert empty.status_code == HTTPStatus.UNPROCESSABLE_CONTENT
    assert too_long.status_code == HTTPStatus.UNPROCESSABLE_CONTENT
    assert bad_effort.status_code == HTTPStatus.BAD_REQUEST


def test_schedule_on_create(client: TestClient) -> None:
    coordinator = create(
        client, "coordinator", language="en", schedule={"every_minutes": 45}
    )
    off = create(client, "worker", schedule={"enabled": False})
    # The coordinator starts off, even with minutes.
    assert coordinator["schedule"] == {"enabled": False, "every_minutes": 45}
    assert off["schedule"] == {"enabled": False, "every_minutes": 30}


def test_delete(client: TestClient, omnigent: OmnigentEmulator) -> None:
    first = create(client)
    second = create(client)
    response = client.delete(f"/api/agents/{first['id']}")
    listed = client.get("/api/agents").json()
    assert response.status_code == HTTPStatus.NO_CONTENT
    assert [a["id"] for a in listed] == [second["id"]]
    assert omnigent.deleted == [first["id"]]


def test_chat_and_stream(client: TestClient, omnigent: OmnigentEmulator) -> None:
    agent = create(client)
    url = f"/api/agents/{agent['id']}"
    sent = client.post(f"{url}/messages", json={"text": "hello"})
    empty = client.post(f"{url}/messages", json={"text": ""})
    assert client.get(url).json()["status"] == "running"
    omnigent.reply(
        agent["id"],
        "Hello",
        reasoning="Hmm",
        tool=("sys_os_shell", '{"command": "ls"}', "a.md"),
    )
    stream = client.get(f"{url}/stream")
    messages = client.get(f"{url}/messages").json()
    assert sent.status_code == HTTPStatus.ACCEPTED
    assert empty.status_code == HTTPStatus.UNPROCESSABLE_CONTENT
    assert omnigent.sent_texts(agent["id"]) == ["hello"]
    assert stream.headers["content-type"].startswith("text/event-stream")
    assert stream.text.startswith(": connected\n\n")
    events = sse_events(stream.text)
    assert [name for name, _ in events] == [
        "status",
        "reasoning_delta",
        "message",
        "message",
        "tool_output",
        "text_delta",
        "text_delta",
        "message",
        "usage",
        "status",
    ]
    assert events[0][1] == {"status": "running", "error": None}
    assert events[1][1] == {"delta": "Hmm"}
    assert events[2][1]["role"] == "reasoning"
    tool_call = events[3][1]
    assert (tool_call["role"], tool_call["tool"]["name"]) == ("tool", "sys_os_shell")
    assert events[4][1] == {"call_id": tool_call["id"], "output": "a.md"}
    assert "".join(e[1]["delta"] for e in events[5:7]) == "Hello"
    assert events[7][1]["text"] == "Hello"
    assert events[8][1] == {
        "context_tokens": 1200,
        "context_window": 200_000,
        "cost_usd": 0.25,
    }
    assert events[9][1] == {"status": "idle", "error": None}
    assert [(m["role"], m["text"]) for m in messages] == [
        ("user", "hello"),
        ("reasoning", "Hmm"),
        ("tool", ""),
        ("assistant", "Hello"),
    ]
    assert messages[0]["id"] == sent.json()["id"]
    assert messages[2]["tool"] == {
        "name": "sys_os_shell",
        "input": '{"command": "ls"}',
        "output": "a.md",
    }


def test_a_failed_turn(client: TestClient, omnigent: OmnigentEmulator) -> None:
    agent = create(client)
    url = f"/api/agents/{agent['id']}"
    client.post(f"{url}/messages", json={"text": "hello"})
    omnigent.fail_runner(agent["id"])
    events = sse_events(client.get(f"{url}/stream").text)
    messages = client.get(f"{url}/messages").json()
    error = "The runner for this session is not available"
    assert events[0] == ("status", {"status": "running", "error": None})
    assert events[-1][0] == "status"
    assert events[-1][1]["status"] == "failed"
    assert events[-1][1]["error"].startswith(error)
    assert [m["role"] for m in messages] == ["user", "error"]
    assert messages[1]["text"].startswith(error)
    assert client.get(url).json()["status"] == "failed"


def test_interrupt(client: TestClient, omnigent: OmnigentEmulator) -> None:
    agent = create(client)
    url = f"/api/agents/{agent['id']}"
    client.post(f"{url}/messages", json={"text": "hello"})
    response = client.post(f"{url}/interrupt")
    assert response.status_code == HTTPStatus.NO_CONTENT
    assert omnigent.posted[-1] == (agent["id"], {"type": "interrupt", "data": {}})
    assert client.get(url).json()["status"] == "idle"


def test_scheduled_runs(
    make_app: Callable[..., FastAPI], omnigent: OmnigentEmulator
) -> None:
    clock = Clock()
    with TestClient(make_app(clock=clock), base_url=APP_URL, client=LOCAL) as client:
        scheduler = client.app.state.services.scheduler  # ty: ignore[missing-attribute]
        idle = create(client, name="idle")
        busy = create(client, name="busy")
        client.post(f"/api/agents/{busy['id']}/messages", json={"text": "work"})
        portal = client.portal
        assert portal is not None
        assert portal.call(scheduler.tick) == []
        clock.minutes(30)
        woken = portal.call(scheduler.tick)
        messages = client.get(f"/api/agents/{idle['id']}/messages").json()
    assert woken == [idle["id"]]
    [text] = omnigent.sent_texts(idle["id"])
    head = text.split("\n\n", 1)[0]
    assert head.startswith("[Scheduled run]")
    assert f"Your agent id is {idle['id']}." in head
    steps = (AGENTS_DIR / "worker" / "SCHEDULED.md").read_text().strip()
    assert text.endswith(steps + "\n")
    # The chat shows only the first paragraph.
    assert [(m["role"], m["text"]) for m in messages] == [("user", head)]
    # The busy agent was skipped.
    assert omnigent.sent_texts(busy["id"]) == ["work"]


@pytest.mark.anyio
async def test_startup_installs_the_agents_again(
    make_app: Callable[..., FastAPI], omnigent: OmnigentEmulator
) -> None:
    labels = {"oca.role": "coordinator", "oca.harness": "claude-native"}
    omnigent.add_session(labels)
    omnigent.add_session(labels)
    omnigent.add_session({"oca.role": "worker", "oca.harness": "codex"})
    omnigent.add_session({})
    version = await tools_version(build_mcp(lambda: None))  # ty: ignore[invalid-argument-type]
    with TestClient(make_app(), base_url=APP_URL, client=LOCAL):
        # Two pairs of role and harness: two installs.
        wait_until(lambda: len(omnigent.installed) == 2)  # noqa: PLR2004
    configs = [files["config.yaml"] for files in omnigent.installed]
    assert ["\nname: coordinator-claude-native\n" in c for c in configs] == [
        True,
        False,
    ]
    assert "\nname: worker-codex\n" in configs[1]
    assert f"/mcp/?v={version}\n" in configs[0]
    assert omnigent.created == []


def test_omnigent_down_is_502_with_a_message(
    client: TestClient, omnigent: OmnigentEmulator
) -> None:
    agent = create(client)
    omnigent.go_down()
    responses = [
        client.get("/api/agents"),
        client.get("/api/harnesses"),
        client.get(f"/api/agents/{agent['id']}"),
        client.get(f"/api/agents/{agent['id']}/stream"),
        client.post(
            "/api/agents", json={"role": "worker", "harness": "x", "name": "X"}
        ),
    ]
    assert [r.status_code for r in responses] == [HTTPStatus.BAD_GATEWAY] * 5
    detail = responses[0].json()["detail"]
    assert detail.startswith("Omnigent did not answer when the app tried to list")
    assert detail.endswith("Check that it runs (pitchfork logs omnigent).")
    omnigent.come_back()
    assert client.get("/api/agents").status_code == HTTPStatus.OK


def test_an_omnigent_server_error_is_502(
    client: TestClient, omnigent: OmnigentEmulator
) -> None:
    agent = create(client)
    url = f"/api/agents/{agent['id']}"
    omnigent.fail_next(500)
    listed = client.get("/api/agents")
    # The rename fails after the agent was found.
    omnigent.fail_next_on("PATCH")
    renamed = client.patch(url, json={"name": "New"})
    assert listed.status_code == HTTPStatus.BAD_GATEWAY
    assert renamed.status_code == HTTPStatus.BAD_GATEWAY
    assert "rename the agent" in renamed.json()["detail"]
