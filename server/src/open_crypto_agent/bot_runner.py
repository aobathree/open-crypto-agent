"""Run one bot and keep its log, with secret values hidden.

The app starts this with pitchfork::

    python -m open_crypto_agent.bot_runner --log <file> --cwd <folder> \
        [--secret <name>]... -- <command>...

It runs ``command`` in ``folder``. Each line the bot prints goes to the
pitchfork log and to ``file``. Any saved secret value in a line is replaced
with ``***`` first, so the log is safe for agents to read.

Each ``--secret`` gives the bot one saved secret as environment variables,
like ``BINANCE_MAIN_API_KEY`` (see :func:`~open_crypto_agent.secrets_store.env_name`).
For a secret kept in 1Password, the variable holds its ``op://``
reference, and the runner starts the bot with ``op run``, which puts the
value in its place and hides it in the output. ``op run`` signs in with a
1Password service account. The runner takes its token from
``OCA_OP_SERVICE_ACCOUNT_TOKEN``, or on macOS from the keychain item
``open-crypto-agent-op-service-account``. It never falls back to the
1Password app: a bot runs with nobody there to approve it.
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path  # noqa: TC003 - Typer reads the annotations.
from typing import Annotated

import typer

from open_crypto_agent.secrets_store import SecretError, SecretStore, is_ref
from open_crypto_agent.settings import config_dir

MASK = "***"

TOKEN_ENV = "OCA_OP_SERVICE_ACCOUNT_TOKEN"  # noqa: S105 - A variable name.
"""Where the runner looks first for the 1Password service account token."""
KEYCHAIN_SERVICE = "open-crypto-agent-op-service-account"
"""The macOS keychain item with the token, if ``TOKEN_ENV`` is not set."""
OP_TOKEN_VAR = "OP_SERVICE_ACCOUNT_TOKEN"  # noqa: S105 - A variable name.
"""Where ``op`` reads the token."""

cli = typer.Typer(add_completion=False)


class RunnerError(Exception):
    """The bot cannot start. The message goes to its log."""


class Redactor:
    """Hide secret values in lines of text."""

    def __init__(self, values: list[str]) -> None:
        # The longest first, so a value that holds another is hidden whole.
        self._values = sorted({v for v in values if v}, key=len, reverse=True)

    def __call__(self, line: str) -> str:
        """Replace each secret value in ``line`` with ``***``."""
        for value in self._values:
            line = line.replace(value, MASK)
        return line


def service_account_token() -> str | None:
    """Return the 1Password service account token, or ``None``."""
    if token := os.environ.get(TOKEN_ENV, "").strip():
        return token
    security = shutil.which("security") if sys.platform == "darwin" else None
    if security is None:
        return None
    result = subprocess.run(  # noqa: S603 - A fixed command.
        [security, "find-generic-password", "-s", KEYCHAIN_SERVICE, "-w"],
        capture_output=True,
        text=True,
        check=False,
    )
    token = result.stdout.strip()
    return token if result.returncode == 0 and token else None


def bot_process(
    command: list[str], secrets: dict[str, str]
) -> tuple[list[str], dict[str, str]]:
    """Return the command to run and its environment.

    ``secrets`` are the bot's variables, from
    :meth:`~open_crypto_agent.secrets_store.SecretStore.bot_env`. If one
    holds a 1Password reference, the command runs under ``op run``.
    """
    env = {k: v for k, v in os.environ.items() if k not in {TOKEN_ENV, OP_TOKEN_VAR}}
    env |= secrets
    if not any(is_ref(v) for v in secrets.values()):
        return command, env
    op = shutil.which("op")
    if op is None:
        msg = (
            "this bot uses secrets kept in 1Password, but the 1Password CLI "
            "(op) is not installed"
        )
        raise RunnerError(msg)
    token = service_account_token()
    if token is None:
        msg = (
            "this bot uses secrets kept in 1Password, but there is no 1Password "
            f"service account token. Set {TOKEN_ENV}, or on macOS save it in the "
            f"keychain as {KEYCHAIN_SERVICE}. The app does not use the 1Password "
            "app instead, because nobody is there to approve it"
        )
        raise RunnerError(msg)
    env[OP_TOKEN_VAR] = token
    wrapped = [op, "run", "--", sys.executable, "-m", "open_crypto_agent.op_child"]
    return [*wrapped, "--", *command], env


@cli.command()
def main(
    log: Annotated[Path, typer.Option(help="The log file to append to.")],
    cwd: Annotated[Path, typer.Option(help="The folder to run the bot in.")],
    command: Annotated[list[str], typer.Argument(help="The bot command.")],
    secret: Annotated[
        list[str] | None,
        typer.Option(help="A saved secret to give the bot, by name. Repeat it."),
    ] = None,
) -> None:
    """Run a bot command and log its output with secrets hidden."""
    store = SecretStore(config_dir() / "secrets.json")
    redact = Redactor(store.hidden_values())
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("a", encoding="utf-8") as file:
        try:
            args, env = bot_process(command, store.bot_env(secret or []))
        except (RunnerError, SecretError) as error:
            line = f"bot_runner: {error}\n"
            sys.stderr.write(line)
            file.write(line)
            raise typer.Exit(1) from error
        process = subprocess.Popen(  # noqa: S603 - The command comes from the app.
            args,
            cwd=cwd,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
        assert process.stdout is not None  # noqa: S101 - stdout is a pipe.
        for line in process.stdout:
            safe = redact(line)
            sys.stdout.write(safe)
            sys.stdout.flush()
            file.write(safe)
            file.flush()
    raise typer.Exit(process.wait())


if __name__ == "__main__":
    cli(prog_name="python -m open_crypto_agent.bot_runner")
