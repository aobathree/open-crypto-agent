"""Secrets kept in 1Password: the API keeps them from agents, bots get them.

The runner runs on a fake ``op`` (see ``support/fake_op.py``).
"""

from __future__ import annotations

import sys
from http import HTTPStatus
from typing import TYPE_CHECKING

import pytest
from open_crypto_agent import bot_runner
from open_crypto_agent.bot_runner import cli
from open_crypto_agent.secrets_store import SecretStore
from support.omnigent import wait_until
from typer.testing import CliRunner

if TYPE_CHECKING:
    from pathlib import Path

    from conftest import FakeOp
    from fastapi.testclient import TestClient

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="needs POSIX")

REF_VALUES = {
    "api_key": "op://Trading/Binance/api_key",
    "api_secret": "op://Trading/Binance/api_secret",
}
REFS = {"kind": "exchange", "venue": "binance", "values": REF_VALUES}

# The bot says if it got the right values and if it sees the token, and
# prints one value, which op hides.
SCRIPT = """
import os
ok = os.environ["BINANCE_API_SECRET"] == "s3cr3t"
token = any("SERVICE_ACCOUNT_TOKEN" in name for name in os.environ)
print(f"ok={ok} token={token} key={os.environ['BINANCE_API_KEY']}")
"""


def run_bot(tmp_path: Path, *secrets: str) -> tuple[int, str, str]:
    """Run the bot runner on ``SCRIPT``. Return the exit code, output, and log."""
    log = tmp_path / "bot.log"
    args = ["--log", str(log), "--cwd", str(tmp_path)]
    args += [arg for s in secrets for arg in ("--secret", s)]
    result = CliRunner().invoke(cli, [*args, "--", sys.executable, "-c", SCRIPT])
    return result.exit_code, result.output, log.read_text()


def save_refs(config_dir: Path) -> None:
    SecretStore(config_dir / "secrets.json").set("binance", "exchange", REF_VALUES)


def test_the_api_keeps_values_and_references_from_agents(client: TestClient) -> None:
    assert client.put("/api/secrets/binance", json=REFS).status_code == HTTPStatus.OK
    listed = client.get("/api/secrets").json()
    assert [(s["name"], s["source"]) for s in listed] == [("binance", "1password")]
    response = client.get("/api/secrets/binance/values")
    assert response.status_code == HTTPStatus.CONFLICT
    assert "BINANCE_API_KEY" in response.json()["detail"]
    assert "op://" not in response.text


@pytest.mark.usefixtures("pitchfork")
def test_a_bot_can_only_name_secrets_that_exist(
    client: TestClient, workspace: Path
) -> None:
    (workspace / "strategies" / "carry").mkdir(parents=True)
    body = {"folder": "strategies/carry", "command": ["true"]}
    response = client.put("/api/bots/carry", json={**body, "secrets": ["none"]})
    assert response.status_code == HTTPStatus.NOT_FOUND
    assert client.get("/api/bots").json() == []


def test_runner_gives_1password_values_through_op(
    tmp_path: Path, config_dir: Path, op: FakeOp
) -> None:
    save_refs(config_dir)
    op.add("op://Trading/Binance/api_key", "k3y-value")
    op.add("op://Trading/Binance/api_secret", "s3cr3t")
    code, output, log = run_bot(tmp_path, "binance")
    assert code == 0, output
    # The bot got the values, but not the token, and op hid the value it printed.
    assert log == "ok=True token=False key=<concealed by 1Password>\n"
    assert "k3y-value" not in output


def test_runner_gives_plain_values_without_op(
    tmp_path: Path, config_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = SecretStore(config_dir / "secrets.json")
    store.set("binance", "exchange", {"api_key": "k3y-value", "api_secret": "s3cr3t"})
    monkeypatch.setenv(bot_runner.TOKEN_ENV, "not-for-bots")
    code, output, log = run_bot(tmp_path, "binance")
    assert code == 0, output
    # No op here. The runner hides the saved values itself.
    assert log == "ok=True token=False key=***\n"


def test_runner_stops_without_a_token(
    tmp_path: Path, config_dir: Path, op: FakeOp, monkeypatch: pytest.MonkeyPatch
) -> None:
    save_refs(config_dir)
    op.add("op://Trading/Binance/api_secret", "s3cr3t")
    monkeypatch.delenv(bot_runner.TOKEN_ENV)
    code, _, log = run_bot(tmp_path, "binance")
    assert code == 1
    assert "no 1Password service account token" in log
    assert "ok=" not in log


def test_runner_stops_without_op(
    tmp_path: Path, config_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    save_refs(config_dir)
    empty = tmp_path / "empty-bin"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))
    code, _, log = run_bot(tmp_path, "binance")
    assert code == 1
    assert "(op) is not installed" in log


@pytest.mark.usefixtures("config_dir")
def test_runner_stops_for_an_unknown_secret(tmp_path: Path) -> None:
    code, _, log = run_bot(tmp_path, "none")
    assert code == 1
    assert log == "bot_runner: no secret named 'none'\n"


@pytest.mark.usefixtures("pitchfork")
def test_bots_keep_their_secrets(client: TestClient, workspace: Path) -> None:
    (workspace / "strategies" / "carry").mkdir(parents=True)
    secret = {"kind": "exchange", "values": {"api_key": "k3y", "api_secret": "s3cr3t"}}
    client.put("/api/secrets/binance", json=secret)
    script = "import os, time; print(os.environ['BINANCE_API_KEY'], flush=True); "
    script += "time.sleep(60)"
    body = {
        "folder": "strategies/carry",
        "command": [sys.executable, "-c", script],
        "secrets": ["binance"],
    }
    started = client.put("/api/bots/carry", json=body).json()
    assert started["secrets"] == ["binance"]
    wait_until(lambda: client.get("/api/bots/carry/logs").json() == ["***"])
    client.post("/api/bots/carry/stop")
    # Started again, it gets the same secrets.
    again = client.post("/api/bots/carry/start").json()
    assert again["secrets"] == ["binance"]
    wait_until(lambda: client.get("/api/bots/carry/logs").json() == ["***", "***"])
    client.delete("/api/bots/carry")
