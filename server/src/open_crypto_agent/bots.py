"""Bots: long-running programs, like trading bots, on this machine.

An agent's session ends, but a bot must keep running. So agents ask the app
to start and stop bots. The app runs each bot as a pitchfork daemon named
``bot-<name>``, through :mod:`open_crypto_agent.bot_runner`, which keeps a
log with secret values hidden.

A bot can name the saved secrets it uses. The runner gives it those, and
only those, as environment variables.
"""

import json
import shutil
import subprocess
import sys
from collections import deque
from dataclasses import dataclass
from typing import TYPE_CHECKING

from open_crypto_agent.secrets_store import NAME_PATTERN
from open_crypto_agent.settings import REPO_ROOT

if TYPE_CHECKING:
    from pathlib import Path

    from open_crypto_agent.secrets_store import SecretStore

DAEMON_PREFIX = "bot-"


class BotError(Exception):
    """Something about a bot that the caller should fix."""


class NoBotError(BotError):
    """There is no bot with this name."""

    def __init__(self, name: str) -> None:
        super().__init__(f"no bot named {name!r}")


@dataclass(frozen=True)
class BotInfo:
    """A bot and its pitchfork status, like ``running`` or ``stopped``.

    ``secrets`` are the names of the saved secrets it gets.
    """

    name: str
    folder: str
    command: list[str]
    status: str
    secrets: list[str]


def _pitchfork() -> str:
    path = shutil.which("pitchfork")
    if path is None:
        msg = "pitchfork is not installed. Start the app with `mise run start`"
        raise BotError(msg)
    return path


class Bots:
    """The bots of one workspace.

    ``state_dir`` holds ``bots.json`` (each bot's folder, command, and
    secrets) and the logs, in ``logs/<name>.log``. With ``secrets``, a bot
    can only name secrets that exist.
    """

    def __init__(
        self, workspace: Path, state_dir: Path, secrets: SecretStore | None = None
    ) -> None:
        self.workspace = workspace
        self.state_dir = state_dir
        self.secrets = secrets

    @property
    def _registry(self) -> Path:
        return self.state_dir / "bots.json"

    def log_path(self, name: str) -> Path:
        return self.state_dir / "logs" / f"{name}.log"

    def _load(self) -> dict[str, dict[str, object]]:
        if not self._registry.is_file():
            return {}
        raw = json.loads(self._registry.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}

    def _save(self, bots: dict[str, dict[str, object]]) -> None:
        self.state_dir.mkdir(parents=True, exist_ok=True)
        text = json.dumps(bots, indent=2, ensure_ascii=False, sort_keys=True)
        self._registry.write_text(text + "\n", encoding="utf-8")

    def _run(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(  # noqa: S603 - Fixed pitchfork commands.
            [_pitchfork(), *args],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )

    def _status(self, name: str) -> str:
        result = self._run("status", "--json", DAEMON_PREFIX + name)
        try:
            info = json.loads(result.stdout)
        except ValueError:
            return "unknown"
        if not isinstance(info, dict):
            return "unknown"
        return str(info.get("status", "unknown"))

    def _info(self, name: str, entry: dict[str, object]) -> BotInfo:
        command = entry.get("command")
        secrets = entry.get("secrets")
        return BotInfo(
            name=name,
            folder=str(entry.get("folder", "")),
            command=[str(c) for c in command] if isinstance(command, list) else [],
            status=self._status(name),
            secrets=[str(s) for s in secrets] if isinstance(secrets, list) else [],
        )

    def all(self) -> list[BotInfo]:
        """Return all bots the app has started, sorted by name."""
        return [self._info(n, e) for n, e in sorted(self._load().items())]

    def get(self, name: str) -> BotInfo:
        entry = self._load().get(name)
        if entry is None:
            raise NoBotError(name)
        return self._info(name, entry)

    def _folder(self, folder: str) -> Path:
        path = (self.workspace / folder).resolve()
        if not path.is_relative_to(self.workspace.resolve()):
            msg = f"the bot folder must be in the workspace: {folder}"
            raise BotError(msg)
        if not path.is_dir():
            msg = f"the bot folder does not exist: {folder}"
            raise BotError(msg)
        return path

    def start(
        self,
        name: str,
        folder: str,
        command: list[str],
        secrets: list[str] | None = None,
    ) -> BotInfo:
        """Start a bot, or restart it with a new folder, command, and secrets.

        ``folder`` is relative to the workspace, like ``strategies/carry``.
        ``secrets`` are the names of the saved secrets the bot gets.
        """
        if not NAME_PATTERN.fullmatch(name):
            msg = f"bad bot name {name!r}: use lowercase letters, digits, and dashes"
            raise BotError(msg)
        if not command:
            msg = "the bot command is empty"
            raise BotError(msg)
        path = self._folder(folder)
        secrets = list(dict.fromkeys(secrets or []))
        if self.secrets is not None:
            self.secrets.check_names(secrets)
        bots = self._load()
        bots[name] = {"folder": folder, "command": command}
        if secrets:
            bots[name]["secrets"] = secrets
        self._save(bots)
        secret_args = [arg for s in secrets for arg in ("--secret", s)]
        result = self._run(
            "run",
            DAEMON_PREFIX + name,
            "--force",
            "--",
            sys.executable,
            "-m",
            "open_crypto_agent.bot_runner",
            "--log",
            str(self.log_path(name)),
            "--cwd",
            str(path),
            *secret_args,
            "--",
            *command,
        )
        if result.returncode != 0:
            msg = f"pitchfork could not start the bot: {result.stderr.strip()}"
            raise BotError(msg)
        return self.get(name)

    def restart(self, name: str) -> BotInfo:
        """Start a bot again with its saved folder, command, and secrets."""
        info = self.get(name)
        if not info.command:
            msg = f"the bot {name!r} has no saved command"
            raise BotError(msg)
        return self.start(name, info.folder, info.command, info.secrets)

    def stop(self, name: str) -> BotInfo:
        """Stop a bot. It stays in the list, so you can start it again."""
        entry = self._load().get(name)
        if entry is None:
            raise NoBotError(name)
        self._run("stop", DAEMON_PREFIX + name)
        return self._info(name, entry)

    def delete(self, name: str) -> None:
        """Stop a bot and remove it from the list. Its log stays."""
        self.get(name)
        self._run("stop", DAEMON_PREFIX + name)
        bots = self._load()
        bots.pop(name, None)
        self._save(bots)

    def logs(self, name: str, lines: int = 200) -> list[str]:
        """Return the last ``lines`` lines of the bot log."""
        self.get(name)
        path = self.log_path(name)
        if not path.is_file():
            return []
        with path.open(encoding="utf-8", errors="replace") as file:
            return [line.rstrip("\n") for line in deque(file, maxlen=lines)]
