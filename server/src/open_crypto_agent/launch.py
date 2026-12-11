"""Start and stop everything with pitchfork.

``mise run start``, ``mise run dev``, and ``mise run stop`` call this
module. It works the same on Windows, macOS, and Linux.

``pitchfork.toml`` has the daemons that do not need the workspace: the
Omnigent server, the Omnigent host, and the Vite dev server (``web``, only
for ``dev``). The app needs the workspace, so this module starts it as a
separate pitchfork daemon with the folder on its command line.

The daemon names here are short, like ``app``. The commands give pitchfork
the full ids, like ``open-crypto-agent/app`` (see ``daemon_id``).
"""

import json
import re
import shutil
import subprocess
import sys
import time
from typing import TYPE_CHECKING, Annotated

import typer

from open_crypto_agent.settings import (
    DEFAULT_HOST,
    DEFAULT_PORT,
    REPO_ROOT,
    daemon_id,
)
from open_crypto_agent.workspace import WorkspaceError, resolve_workspace

if TYPE_CHECKING:
    from pathlib import Path

# The order matters: each one needs the one before it.
OMNIGENT_DAEMONS = ["omnigent", "omnigent-host"]
WEB_DAEMON = "web"
APP_DAEMON = "app"
VITE_URL = re.compile(r"Local:\s+(https?://\S+)")
ANSI = re.compile(r"\x1b\[[0-9;]*m")


class LaunchError(Exception):
    """Something we cannot start or stop."""


def pitchfork() -> str:
    path = shutil.which("pitchfork")
    if path is None:
        msg = "pitchfork is not installed. Run `mise install` first"
        raise LaunchError(msg)
    return path


def ready_url(host: str) -> str:
    """Return the URL that answers once the app listens on ``host``."""
    if host in {"0.0.0.0", "::"}:  # noqa: S104
        host = "127.0.0.1"
    if ":" in host:
        host = f"[{host}]"
    return f"http://{host}:{DEFAULT_PORT}/openapi.json"


def start_commands(
    pitchfork_bin: str, workspace: Path, *, host: str, dev: bool
) -> list[list[str]]:
    """Return the pitchfork commands that start everything, in order."""
    app_command = [
        sys.executable,
        "-m",
        "open_crypto_agent",
        "--workspace",
        str(workspace),
        "--host",
        host,
        "--port",
        str(DEFAULT_PORT),
    ]
    daemons = [*OMNIGENT_DAEMONS, WEB_DAEMON] if dev else OMNIGENT_DAEMONS
    return [
        [pitchfork_bin, "start", *map(daemon_id, daemons)],
        [
            pitchfork_bin,
            "run",
            daemon_id(APP_DAEMON),
            "--force",
            "--http",
            ready_url(host),
            "--",
            *app_command,
        ],
    ]


ALL_DAEMONS = [APP_DAEMON, WEB_DAEMON, *reversed(OMNIGENT_DAEMONS)]


def stop_commands(pitchfork_bin: str, running: list[str]) -> list[list[str]]:
    """Return the pitchfork commands that stop the ``running`` daemons."""
    return [
        [pitchfork_bin, "stop", daemon_id(daemon)]
        for daemon in ALL_DAEMONS
        if daemon in running
    ]


def run(commands: list[list[str]]) -> None:
    for command in commands:
        result = subprocess.run(command, cwd=REPO_ROOT, check=False)  # noqa: S603
        if result.returncode != 0:
            msg = (
                f"command failed: {' '.join(command)}\n"
                "To see why, run `pitchfork list` and "
                "`pitchfork logs <daemon>` (for example `pitchfork logs web`)."
            )
            raise LaunchError(msg)


def started_daemons(*, dev: bool) -> list[str]:
    """Return the daemons that ``start`` (or ``dev``) starts."""
    daemons = [*OMNIGENT_DAEMONS, APP_DAEMON]
    return [*daemons, WEB_DAEMON] if dev else daemons


def daemon_info(pitchfork_bin: str, daemon: str) -> dict[str, object]:
    """Return ``pitchfork status --json`` for ``daemon``, or ``{}``."""
    result = subprocess.run(  # noqa: S603
        [pitchfork_bin, "status", "--json", daemon_id(daemon)],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    try:
        info = json.loads(result.stdout)
    except ValueError:
        return {}
    return info if isinstance(info, dict) else {}


def daemon_status(pitchfork_bin: str, daemon: str) -> str:
    """Return the pitchfork status of ``daemon``, like ``running``."""
    return str(daemon_info(pitchfork_bin, daemon).get("status", "unknown"))


def has_process(pitchfork_bin: str, daemon: str) -> bool:
    """Return whether ``daemon`` has a process that ``stop`` must end."""
    return daemon_info(pitchfork_bin, daemon).get("pid") is not None


def check_running(pitchfork_bin: str, daemons: list[str]) -> None:
    """Raise ``LaunchError`` with the logs if a daemon is not running.

    ``pitchfork start`` can succeed even when a daemon exits at once (for
    example when Vite finds its port in use), so check each one.
    """
    for daemon in daemons:
        status = daemon_status(pitchfork_bin, daemon)
        if status != "running":
            subprocess.run(  # noqa: S603
                [pitchfork_bin, "logs", "-n", "20", daemon_id(daemon)],
                cwd=REPO_ROOT,
                check=False,
            )
            msg = (
                f"daemon {daemon!r} is {status}. See the logs above, or run "
                f"`pitchfork logs {daemon_id(daemon)}`."
            )
            raise LaunchError(msg)


def find_vite_url(logs: str) -> str | None:
    """Return the ``Local:`` URL that Vite printed in ``logs``.

    Only look after the last ``ready in`` line, so an old run's URL is never
    used.
    """
    text = ANSI.sub("", logs)
    text = text[text.rfind("ready in") :] if "ready in" in text else text
    urls = VITE_URL.findall(text)
    return urls[-1].rstrip("/") if urls else None


def web_url(pitchfork_bin: str, tries: int = 10) -> str | None:
    """Read the URL of the Vite dev server from its pitchfork logs.

    Vite moves to the next free port (like 5174) when 5173 is in use, so the
    URL is not always the same.
    """
    for _ in range(tries):
        result = subprocess.run(  # noqa: S603
            [pitchfork_bin, "logs", "-n", "20", daemon_id(WEB_DAEMON)],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        url = find_vite_url(result.stdout)
        if url:
            return url
        time.sleep(0.5)
    return None


cli = typer.Typer(
    help="Start and stop Open Crypto Agent.",
    add_completion=False,
    no_args_is_help=True,
)

WorkspaceArg = Annotated[str, typer.Argument(help="The folder where all agents work.")]
HostOption = Annotated[
    str,
    typer.Option(
        help="The address the app listens on. Use 0.0.0.0 to open it to other "
        "machines. The app has no login, so do this only on a network you trust."
    ),
]


def _start(workspace: str, *, host: str, dev: bool) -> None:
    try:
        folder = resolve_workspace(workspace)
        pitchfork_bin = pitchfork()
        run(start_commands(pitchfork_bin, folder, host=host, dev=dev))
        check_running(pitchfork_bin, started_daemons(dev=dev))
        url = web_url(pitchfork_bin) if dev else None
    except (WorkspaceError, LaunchError) as error:
        typer.echo(f"error: {error}", err=True)
        raise typer.Exit(1) from error
    typer.echo("")
    typer.echo(f"Workspace:  {folder}")
    if dev:
        shown = url or "unknown, run `pitchfork logs web`"
        typer.echo(f"Web client: {shown} (Vite dev server)")
        typer.echo(f"API:        http://127.0.0.1:{DEFAULT_PORT}")
    else:
        shown = "localhost" if host in {DEFAULT_HOST, "0.0.0.0", "::"} else host  # noqa: S104
        typer.echo(f"Open:       http://{shown}:{DEFAULT_PORT}")
    others = "omnigent, omnigent-host, web" if dev else "omnigent, omnigent-host"
    typer.echo(f"Logs:       pitchfork logs app (or {others})")
    typer.echo("Stop:       mise run stop")


@cli.command()
def start(workspace: WorkspaceArg, host: HostOption = DEFAULT_HOST) -> None:
    """Start everything. The app serves the built web client."""
    _start(workspace, host=host, dev=False)


@cli.command()
def dev(workspace: WorkspaceArg, host: HostOption = DEFAULT_HOST) -> None:
    """Start everything, with the Vite dev server for the web client."""
    _start(workspace, host=host, dev=True)


@cli.command()
def stop() -> None:
    """Stop everything.

    Only daemons with a process are stopped. ``start`` has no ``web``
    daemon, so this skips it without a warning.
    """
    try:
        bin_path = pitchfork()
    except LaunchError as error:
        typer.echo(f"error: {error}", err=True)
        raise typer.Exit(1) from error
    running = [d for d in ALL_DAEMONS if has_process(bin_path, d)]
    if not running:
        typer.echo("Nothing is running.")
    for command in stop_commands(bin_path, running):
        subprocess.run(command, cwd=REPO_ROOT, check=False)  # noqa: S603


if __name__ == "__main__":
    cli()
