"""Fixtures for all tests."""

import json
import os
import signal
import sys
from contextlib import suppress
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from fastapi.testclient import TestClient
from open_crypto_agent.agents import ROLES
from open_crypto_agent.app import AppConfig, create_app
from support.omnigent import OmnigentEmulator

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from fastapi import FastAPI

LOCAL = ("127.0.0.1", 50000)
"""A client address on this machine."""
REMOTE = ("192.0.2.10", 50000)
"""A client address on another machine."""
APP_URL = "http://127.0.0.1:8000"
"""The app's URL. The MCP server takes only requests for 127.0.0.1."""


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def omnigent() -> OmnigentEmulator:
    """Return an Omnigent server in memory, with an online host."""
    return OmnigentEmulator()


@pytest.fixture
def agents_dir(tmp_path: Path) -> Path:
    """Return a small ``agents/`` folder with the three roles."""
    folder = tmp_path / "agents"
    for role in ROLES:
        (folder / role).mkdir(parents=True)
        (folder / role / "config.yaml").write_text(f"spec_version: 1\nname: {role}\n")
        (folder / role / "AGENTS.md").write_text(f"You are the {role}.\n")
    (folder / "WORKSPACE.md").write_text("# The workspace\n")
    (folder / "OPERATIONS.md").write_text("# Operations\n")
    return folder


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    """Return an empty workspace folder."""
    folder = tmp_path / "workspace"
    folder.mkdir()
    return folder


@pytest.fixture
def config_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Return the app's config folder, in a temporary folder.

    Bots read it from the environment, so it is set there too. Tests never
    read the real secrets.
    """
    folder = tmp_path / "config"
    monkeypatch.setenv("OPEN_CRYPTO_AGENT_CONFIG_DIR", str(folder))
    return folder


@pytest.fixture
def pitchfork(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """Put a fake ``pitchfork`` first on ``PATH``. Return its state file.

    See ``support/fake_pitchfork.py``. All its daemons stop after the test.
    """
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    script = Path(__file__).parent / "support" / "fake_pitchfork.py"
    command = bin_dir / "pitchfork"
    command.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n')
    command.chmod(0o755)
    state = tmp_path / "pitchfork" / "state.json"
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_PITCHFORK_STATE", str(state))
    yield state
    if state.is_file():
        for entry in json.loads(state.read_text()).values():
            if group := entry.get("group"):
                with suppress(ProcessLookupError):
                    os.killpg(group, signal.SIGKILL)


OP_TOKEN = "ops_test-token"  # noqa: S105 - A fake token for the fake op.
"""The service account token the fake ``op`` takes."""


class FakeOp:
    """The fake ``op`` of the ``op`` fixture."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self._monkeypatch = monkeypatch
        self._items: dict[str, str] = {}
        monkeypatch.setenv("FAKE_OP_ITEMS", "{}")

    def add(self, reference: str, value: str) -> None:
        """Keep ``value`` in the fake 1Password, at ``reference``."""
        self._items[reference] = value
        self._monkeypatch.setenv("FAKE_OP_ITEMS", json.dumps(self._items))


@pytest.fixture
def op(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FakeOp:
    """Put a fake ``op`` first on ``PATH``, and give the runner its token.

    See ``support/fake_op.py``. The runner finds the token in
    ``OCA_OP_SERVICE_ACCOUNT_TOKEN``, and never looks in the real keychain.
    """
    from open_crypto_agent import bot_runner  # noqa: PLC0415

    bin_dir = tmp_path / "op-bin"
    bin_dir.mkdir()
    script = Path(__file__).parent / "support" / "fake_op.py"
    command = bin_dir / "op"
    command.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n')
    command.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_OP_TOKEN", OP_TOKEN)
    monkeypatch.setenv(bot_runner.TOKEN_ENV, OP_TOKEN)
    monkeypatch.setattr(bot_runner, "KEYCHAIN_SERVICE", "open-crypto-agent-test-none")
    return FakeOp(monkeypatch)


@pytest.fixture
def make_app(
    workspace: Path, config_dir: Path, omnigent: OmnigentEmulator
) -> Callable[..., FastAPI]:
    """Return a function that makes a new app on the emulator.

    The app keeps its secrets and bots in a temporary folder, never in the
    real config folder. Keyword arguments change the ``AppConfig``.
    """

    def make(**changes: object) -> FastAPI:
        options: dict[str, object] = {
            "workspace": workspace,
            "config_dir": config_dir,
            "omnigent": omnigent.transports(),
        }
        return create_app(AppConfig(**options | changes))  # ty: ignore[invalid-argument-type]

    return make


@pytest.fixture
def client(make_app: Callable[..., FastAPI]) -> Iterator[TestClient]:
    """Return a started app, called from this machine."""
    with TestClient(make_app(), base_url=APP_URL, client=LOCAL) as test_client:
        yield test_client
