"""Bots, on a fake pitchfork that really runs them.

See ``support/fake_pitchfork.py``.
"""

from __future__ import annotations

import json
import os
import sys
from http import HTTPStatus
from typing import TYPE_CHECKING

import pytest
from conftest import APP_URL, REMOTE
from fastapi.testclient import TestClient
from open_crypto_agent.bots import BotError, Bots, NoBotError
from support.omnigent import wait_until

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="needs POSIX")

SLEEPER = "import time; print('started', flush=True); time.sleep(60)"


def make_bots(tmp_path: Path) -> Bots:
    workspace = tmp_path / "ws"
    (workspace / "strategies" / "carry").mkdir(parents=True)
    return Bots(workspace, tmp_path / "state")


def is_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def pid_of(state: Path, daemon: str) -> int:
    return json.loads(state.read_text())[daemon]["pid"]


@pytest.mark.usefixtures("config_dir")
def test_start_stop_and_restart(tmp_path: Path, pitchfork: Path) -> None:
    bots = make_bots(tmp_path)
    info = bots.start("carry", "strategies/carry", [sys.executable, "-c", SLEEPER])
    assert info.status == "running"
    assert [b.name for b in bots.all()] == ["carry"]
    wait_until(lambda: bots.logs("carry") == ["started"])
    pid = pid_of(pitchfork, "open-crypto-agent/bot-carry")
    assert bots.stop("carry").status == "stopped"
    wait_until(lambda: not is_alive(pid))
    assert bots.restart("carry").status == "running"
    assert bots.get("carry").command == [sys.executable, "-c", SLEEPER]
    bots.delete("carry")
    assert bots.all() == []
    with pytest.raises(NoBotError):
        bots.get("carry")
    with pytest.raises(NoBotError):
        bots.restart("none")


@pytest.mark.usefixtures("config_dir", "pitchfork")
def test_a_bot_that_ends(tmp_path: Path) -> None:
    bots = make_bots(tmp_path)
    with pytest.raises(BotError, match="pitchfork could not start the bot"):
        bots.start("bad", "strategies/carry", [sys.executable, "-c", "exit(3)"])
    assert bots.get("bad").status == "errored"
    bots.start("done", "strategies/carry", [sys.executable, "-c", "print('ok')"])
    wait_until(lambda: bots.get("done").status == "stopped")


@pytest.mark.usefixtures("pitchfork")
def test_folder_must_be_in_the_workspace(tmp_path: Path) -> None:
    bots = make_bots(tmp_path)
    with pytest.raises(BotError, match="in the workspace"):
        bots.start("x", "../state", ["true"])
    with pytest.raises(BotError, match="does not exist"):
        bots.start("x", "strategies/none", ["true"])
    with pytest.raises(BotError, match="bad bot name"):
        bots.start("Bad Name", "strategies/carry", ["true"])


@pytest.mark.usefixtures("pitchfork")
def test_logs(tmp_path: Path) -> None:
    bots = make_bots(tmp_path)
    bots._save({"carry": {"folder": "strategies/carry", "command": ["true"]}})  # noqa: SLF001
    assert bots.logs("carry") == []
    path = bots.log_path("carry")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(f"line {i}\n" for i in range(10)))
    assert bots.logs("carry", 3) == ["line 7", "line 8", "line 9"]


def test_bots_through_the_api(
    client: TestClient, workspace: Path, config_dir: Path, pitchfork: Path
) -> None:
    (workspace / "strategies" / "carry").mkdir(parents=True)
    remote = TestClient(client.app, base_url=APP_URL, client=REMOTE)
    secret = {"kind": "exchange", "values": {"api_key": "k3y", "api_secret": "s3cr3t"}}
    client.put("/api/secrets/binance", json=secret)
    script = "import time; print('using s3cr3t', flush=True); time.sleep(60)"
    body = {"folder": "strategies/carry", "command": [sys.executable, "-c", script]}

    started = client.put("/api/bots/carry", json=body)
    assert started.json()["status"] == "running"
    # The bot printed a saved secret value. The log hides it.
    wait_until(lambda: client.get("/api/bots/carry/logs").json() == ["using ***"])
    pid = pid_of(pitchfork, "open-crypto-agent/bot-carry")

    stopped = client.post("/api/bots/carry/stop").json()
    assert stopped["status"] == "stopped"
    wait_until(lambda: not is_alive(pid))

    # Other machines may start a saved bot again, but not a new command.
    assert remote.put("/api/bots/carry", json=body).status_code == (
        HTTPStatus.FORBIDDEN
    )
    assert remote.post("/api/bots/carry/start").json()["status"] == "running"
    assert [b["status"] for b in client.get("/api/bots").json()] == ["running"]

    assert client.delete("/api/bots/carry").status_code == HTTPStatus.NO_CONTENT
    assert client.get("/api/bots").json() == []
    # The log stays, with both runs.
    log = (config_dir / "bots" / "logs" / "carry.log").read_text()
    assert log == "using ***\nusing ***\n"


def test_runner_hides_secrets_in_the_log(tmp_path: Path, config_dir: Path) -> None:
    from open_crypto_agent.bot_runner import cli  # noqa: PLC0415
    from open_crypto_agent.secrets_store import SecretStore  # noqa: PLC0415
    from typer.testing import CliRunner  # noqa: PLC0415

    store = SecretStore(config_dir / "secrets.json")
    store.set("key", "exchange", {"api_key": "public-ish", "api_secret": "s3cret"})
    # One value holds another. The longer one is hidden whole.
    store.set("other", "exchange", {"api_key": "x", "api_secret": "s3cret-more"})
    log = tmp_path / "bot.log"
    script = "print('using s3cret now and s3cret-more')"
    result = CliRunner().invoke(
        cli,
        ["--log", str(log), "--cwd", str(tmp_path), "--", sys.executable, "-c", script],
    )
    assert result.exit_code == 0, result.output
    assert log.read_text() == "using *** now and ***\n"
    assert "s3cret" not in result.output
