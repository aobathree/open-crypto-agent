from __future__ import annotations

import json
import sys
import tomllib
from typing import TYPE_CHECKING

import pytest
from open_crypto_agent import __main__ as app_main
from open_crypto_agent import launch
from open_crypto_agent.settings import PITCHFORK_NAMESPACE, REPO_ROOT, daemon_id
from open_crypto_agent.workspace import WorkspaceError, resolve_workspace
from typer.testing import CliRunner

if TYPE_CHECKING:
    from pathlib import Path

runner = CliRunner()
ALL_HOSTS = "0.0.0.0"  # noqa: S104


def test_resolve_workspace_returns_absolute_folder(tmp_path: Path) -> None:
    assert resolve_workspace(tmp_path) == tmp_path.resolve()


def test_resolve_workspace_expands_home(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "ws").mkdir()
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    assert resolve_workspace("~/ws") == (tmp_path / "ws").resolve()


def test_resolve_workspace_rejects_missing_folder(tmp_path: Path) -> None:
    with pytest.raises(WorkspaceError, match="does not exist"):
        resolve_workspace(tmp_path / "missing")


def test_resolve_workspace_rejects_file(tmp_path: Path) -> None:
    file = tmp_path / "file.txt"
    file.write_text("x")
    with pytest.raises(WorkspaceError, match="not a folder"):
        resolve_workspace(file)


def test_start_commands_pass_workspace_and_host_to_app(tmp_path: Path) -> None:
    commands = launch.start_commands("pitchfork", tmp_path, host=ALL_HOSTS, dev=False)
    assert commands[0] == [
        "pitchfork",
        "start",
        "open-crypto-agent/omnigent",
        "open-crypto-agent/omnigent-host",
    ]
    app = commands[1]
    assert app[:3] == ["pitchfork", "run", "open-crypto-agent/app"]
    assert "http://127.0.0.1:8000/openapi.json" in app
    assert app[app.index("--") + 1 :] == [
        sys.executable,
        "-m",
        "open_crypto_agent",
        "--workspace",
        str(tmp_path),
        "--host",
        ALL_HOSTS,
        "--port",
        "8000",
    ]


def test_dev_starts_vite_too(tmp_path: Path) -> None:
    commands = launch.start_commands("pitchfork", tmp_path, host="127.0.0.1", dev=True)
    assert commands[0][2:] == [
        "open-crypto-agent/omnigent",
        "open-crypto-agent/omnigent-host",
        "open-crypto-agent/web",
    ]


@pytest.mark.parametrize(
    ("host", "url"),
    [
        ("127.0.0.1", "http://127.0.0.1:8000/openapi.json"),
        (ALL_HOSTS, "http://127.0.0.1:8000/openapi.json"),
        ("100.64.0.1", "http://100.64.0.1:8000/openapi.json"),
        ("::1", "http://[::1]:8000/openapi.json"),
    ],
)
def test_ready_url(host: str, url: str) -> None:
    assert launch.ready_url(host) == url


def test_stop_commands_stop_everything_in_order() -> None:
    running = ["omnigent", "omnigent-host", "web", "app"]
    assert launch.stop_commands("pitchfork", running) == [
        ["pitchfork", "stop", "open-crypto-agent/app"],
        ["pitchfork", "stop", "open-crypto-agent/web"],
        ["pitchfork", "stop", "open-crypto-agent/omnigent-host"],
        ["pitchfork", "stop", "open-crypto-agent/omnigent"],
    ]


def test_stop_commands_skip_daemons_that_do_not_run() -> None:
    running = ["omnigent", "omnigent-host", "app"]
    commands = launch.stop_commands("pitchfork", running)
    assert ["pitchfork", "stop", "open-crypto-agent/web"] not in commands
    assert len(commands) == 3  # noqa: PLR2004


def test_launch_start_fails_on_missing_workspace(tmp_path: Path) -> None:
    result = runner.invoke(launch.cli, ["start", str(tmp_path / "missing")])
    assert result.exit_code == 1
    assert "does not exist" in result.stderr


def test_launch_needs_workspace() -> None:
    result = runner.invoke(launch.cli, ["start"])
    assert result.exit_code == 2  # noqa: PLR2004


def test_app_main_fails_on_missing_workspace(tmp_path: Path) -> None:
    result = runner.invoke(app_main.cli, ["--workspace", str(tmp_path / "missing")])
    assert result.exit_code == 1
    assert "does not exist" in result.stderr


def test_app_main_needs_workspace() -> None:
    result = runner.invoke(app_main.cli, [])
    assert result.exit_code == 2  # noqa: PLR2004


def test_started_daemons() -> None:
    assert launch.started_daemons(dev=False) == ["omnigent", "omnigent-host", "app"]
    assert launch.started_daemons(dev=True) == [
        "omnigent",
        "omnigent-host",
        "app",
        "web",
    ]


def test_check_running_fails_on_errored_daemon(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    statuses = {"app": "running", "web": "errored"}
    monkeypatch.setattr(launch, "daemon_status", lambda _bin, d: statuses[d])
    monkeypatch.setattr(launch.subprocess, "run", lambda *_a, **_k: None)
    with pytest.raises(launch.LaunchError, match="'web' is errored"):
        launch.check_running("pitchfork", ["app", "web"])


def test_check_running_passes_when_all_run(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(launch, "daemon_status", lambda _bin, _d: "running")
    launch.check_running("pitchfork", ["app", "web"])


def test_find_vite_url_reads_the_last_url() -> None:
    logs = (
        "12-09 05:00:00   VITE v8 ready in 300 ms\n"
        "12-09 05:00:00   \x1b[32m➜\x1b[39m  \x1b[1mLocal\x1b[22m:   "
        "\x1b[36mhttp://localhost:\x1b[1m5173\x1b[22m/\x1b[39m\n"
        "12-09 05:01:00   VITE v8 ready in 300 ms\n"
        "12-09 05:01:00   ➜  Local:   http://localhost:5174/\n"
    )
    assert launch.find_vite_url(logs) == "http://localhost:5174"


def test_find_vite_url_ignores_old_runs() -> None:
    logs = (
        "VITE v8 ready in 300 ms\n"
        "➜  Local:   http://localhost:5173/\n"
        "VITE v8 ready in 300 ms\n"
    )
    assert launch.find_vite_url(logs) is None


def test_find_vite_url_without_url() -> None:
    assert launch.find_vite_url("VITE v8 ready in 300 ms") is None


def test_pitchfork_toml_sets_the_namespace() -> None:
    """The app's full daemon ids only work with the namespace in the config."""
    config = tomllib.loads((REPO_ROOT / "pitchfork.toml").read_text())
    assert config["namespace"] == PITCHFORK_NAMESPACE


def test_status_and_stop_ignore_another_checkouts_app(pitchfork: Path) -> None:
    """A stopped ``app`` of another checkout made ``app`` ambiguous."""
    state = {
        "other-checkout/app": {"status": "stopped", "pid": None},
        daemon_id("app"): {"status": "running", "pid": 4242},
    }
    pitchfork.parent.mkdir(parents=True)
    pitchfork.write_text(json.dumps(state))
    assert launch.daemon_status("pitchfork", "app") == "running"
    assert launch.has_process("pitchfork", "app")
    launch.run(launch.stop_commands("pitchfork", ["app"]))
    assert launch.daemon_status("pitchfork", "app") == "stopped"
