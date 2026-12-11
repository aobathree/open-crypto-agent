"""A small stand-in for the ``pitchfork`` command, for tests.

The ``pitchfork`` fixture puts a ``pitchfork`` script that runs this file
first on ``PATH``. It keeps its state in the JSON file named by
``FAKE_PITCHFORK_STATE``. It runs the daemon commands for real, so a bot
really starts, writes its log, and stops.

It does the three things the app uses, with the output of the real
pitchfork 2.38.0 (checked on 2026-12-10):

- ``run <id> --force -- <cmd>...`` starts the command. Like the real one,
  it waits a moment, and fails with exit code 1 if the command already
  failed.
- ``status --json <id>`` prints ``{"id": "<namespace>/<name>", "namespace":
  ..., "name": ..., "pid": ..., "status": ...}``. The status is
  ``running``, ``stopped`` (stopped, or exited with 0), or ``errored``
  (exited with another code). An unknown id fails with exit code 1.
- ``stop <id>`` stops the command and all its children.

An id is a full id like ``open-crypto-agent/app``, or a short name like
``app``. The state keeps each daemon under the id it was given. Like the
real one, ``status`` and ``stop`` fail with exit code 1 when a short name
matches daemons in more than one namespace.
"""

import fcntl
import json
import os
import signal
import subprocess
import sys
import time
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Generator

READY_WAIT = 0.3
"""Seconds ``run`` waits before it says the daemon started."""


def _state_path() -> Path:
    return Path(os.environ["FAKE_PITCHFORK_STATE"])


@contextmanager
def _state() -> Generator[dict[str, Any]]:
    """Read the state, let the caller change it, and save it."""
    path = _state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_suffix(".lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        state = json.loads(path.read_text()) if path.is_file() else {}
        yield state
        path.write_text(json.dumps(state))


def _qualified(daemon: str) -> str:
    return daemon if "/" in daemon else f"global/{daemon}"


def _find(state: dict[str, Any], daemon: str) -> str | None:
    """Return the state key for ``daemon``. Raise ``LookupError`` if ambiguous."""
    if daemon in state:
        return daemon
    if "/" in daemon:
        return None
    matches = sorted(k for k in state if k.split("/")[-1] == daemon)
    if len(matches) > 1:
        msg = (
            f"daemon '{daemon}' is ambiguous; matches: {', '.join(matches)}. "
            "Use a qualified daemon ID (namespace/name)"
        )
        raise LookupError(msg)
    return matches[0] if matches else None


def _row(daemon: str, entry: dict[str, Any]) -> dict[str, Any]:
    namespace, name = _qualified(daemon).split("/", 1)
    return {
        "id": f"{namespace}/{name}",
        "namespace": namespace,
        "name": name,
        "pid": entry.get("pid"),
        "status": entry["status"],
        "oneshot": False,
        "port": [],
        "proxy_url": None,
        "url": None,
    }


def _supervise(daemon: str, command: list[str]) -> int:
    """Run ``command``, then save how it ended (the daemon process)."""
    child = subprocess.Popen(command)  # noqa: S603 - The command of a test bot.
    with _state() as state:
        state.setdefault(daemon, {}).update(status="running", pid=child.pid)
    code = child.wait()
    with _state() as state:
        if state.get(daemon, {}).get("pid") == child.pid:
            status = "stopped" if code == 0 else "errored"
            state[daemon] = {"status": status, "pid": None, "code": code}
    return 0


def _stop(daemon: str) -> None:
    with _state() as state:
        key = _find(state, daemon)
        if key is None:
            return
        daemon = key
        entry = state[daemon]
        group = entry.get("group")
        state[daemon] = {"status": "stopped", "pid": None}
    if group:
        with suppress(ProcessLookupError):
            os.killpg(group, signal.SIGTERM)


def _run(daemon: str, command: list[str]) -> int:
    _stop(daemon)
    with _state() as state:
        state[daemon] = {"status": "running", "pid": None}
    # Like pitchfork, keep the daemon output in a log, not in the output of
    # this command (the caller waits for that to close).
    log = _state_path().with_name(f"{daemon.replace('/', '--')}.log").open("a")
    supervisor = subprocess.Popen(  # noqa: S603 - This file, for a test bot.
        [sys.executable, __file__, "_supervise", daemon, "--", *command],
        start_new_session=True,
        stdin=subprocess.DEVNULL,
        stdout=log,
        stderr=log,
    )
    log.close()
    with _state() as state:
        state[daemon]["group"] = supervisor.pid
    time.sleep(READY_WAIT)
    with _state() as state:
        entry = state[daemon]
    if entry["status"] == "errored":
        code = entry.get("code")
        print(  # noqa: T201
            f"pitchfork: [{_qualified(daemon)}] failed (exit code {code})",
            file=sys.stderr,
        )
        return 1
    print(f"pitchfork: [{_qualified(daemon)}] started")  # noqa: T201
    return 0


def _status(daemon: str) -> int:
    with _state() as state:
        key = _find(state, daemon)
        entry = None if key is None else state[key]
    if key is None or entry is None:
        print(f"daemon '{daemon}' not found in configuration", file=sys.stderr)  # noqa: T201
        return 1
    print(json.dumps(_row(key, entry), indent=2))  # noqa: T201
    return 0


def main(args: list[str]) -> int:
    try:
        match args:
            case ["run", daemon, "--force", "--", *command]:
                return _run(daemon, command)
            case ["_supervise", daemon, "--", *command]:
                return _supervise(daemon, command)
            case ["status", "--json", daemon]:
                return _status(daemon)
            case ["stop", daemon]:
                _stop(daemon)
                return 0
    except LookupError as error:
        print(f"Error: {error}", file=sys.stderr)  # noqa: T201
        return 1
    print(f"fake pitchfork does not know: {args}", file=sys.stderr)  # noqa: T201
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
