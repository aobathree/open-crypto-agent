"""Agent bundles: the files the app sends to Omnigent for one role.

A role is a folder in ``agents/``, like ``agents/worker/``, with a
``config.yaml`` and an ``AGENTS.md``. :func:`bundle_agent` packs it for one
harness, with the shared rules and the app's MCP tools.
"""

import io
import tarfile
from typing import TYPE_CHECKING

from open_crypto_agent.errors import AgentError

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

WORKSPACE_FILE = "WORKSPACE.md"
"""The workspace rules in ``agents/``. The app adds them to every role's prompt."""

OPERATIONS_FILE = "OPERATIONS.md"
"""The rules for secrets, bots, deploys, and backups in ``agents/``.

The app adds them to every role's prompt, after the workspace rules.
"""

NO_SANDBOX = """
os_env:
  type: caller_process
  sandbox:
    type: none
"""
"""Run agents without the Omnigent sandbox.

Agents have the same rights as the person who runs the app. They need this
to use tools like ``aws``, ``gcloud``, and ``gh`` with the person's login,
which live in the home folder that the sandbox hides.
"""

PROMPT_FILE = "AGENTS.md"

MCP_ROLES = ("coordinator", "research")
"""The roles that get the app's MCP tools (see ``mcp_tools.py``).

Workers do not create agents, so they do not get them.
"""

MCP_SERVER_KEY = "open_crypto_agent"
"""The name of the app's MCP server in an agent's ``config.yaml``."""


def agent_name(role: str, harness: str, provider: str | None = None) -> str:
    """Return the Omnigent agent name for ``role`` on ``harness``.

    Omnigent keeps one harness per agent, and a session follows the latest
    version of its agent. So each role needs its own agent on each harness,
    and on each provider (see ``providers.py``). Otherwise, installing the
    agent for a new harness would move old sessions to it.
    """
    name = f"{role}-{harness}"
    return f"{name}-{provider}" if provider else name


def bundle_agent(  # noqa: PLR0913 - keyword-only settings.
    path: Path,
    role: str,
    harness: str,
    *,
    rules: Sequence[Path] = (),
    mcp_url: str | None = None,
    mcp_version: str | None = None,
    provider: str | None = None,
) -> bytes:
    """Pack the agent directory of ``role`` into a gzipped tarball.

    ``config.yaml`` must be named ``role`` and must not have an
    ``executor`` block. This renames the agent with :func:`agent_name` and
    adds an ``executor`` block with the harness, and an ``os_env`` block
    that turns off the sandbox (see :data:`NO_SANDBOX`). With ``provider``,
    the ``executor`` block also has ``auth``, so the harness gets its model
    from that Omnigent provider (see ``providers.py``).

    The text of each file in ``rules`` that exists goes at the end of
    ``AGENTS.md``, in order, so every role follows the same rules (the
    workspace rules, then the operations rules).

    If ``mcp_url`` is set, this adds the app's MCP server at that URL to
    ``config.yaml``. Then ``config.yaml`` must not have a ``tools`` block.
    ``mcp_version`` (see :func:`~open_crypto_agent.mcp_tools.tools_version`)
    goes in the URL as ``?v=<version>``. When the app's tools change, the
    URL changes too, so Omnigent asks the server for its tools again and
    gives the new tools to running sessions. With the same URL, Omnigent
    keeps the tools it found before.
    """
    config_path = path / "config.yaml"
    if not config_path.is_file():
        msg = f"{path} has no config.yaml"
        raise AgentError(msg)
    config = config_path.read_text()
    _check_config(config_path, config, mcp_url=mcp_url)
    lines = config.splitlines()
    if f"name: {role}" not in lines:
        msg = f"{config_path} must have `name: {role}`"
        raise AgentError(msg)
    config = "\n".join(
        f"name: {agent_name(role, harness, provider)}"
        if line == f"name: {role}"
        else line
        for line in lines
    )
    executor = f"executor:\n  type: omnigent\n  config:\n    harness: {harness}\n"
    if provider:
        executor += f"  auth:\n    type: provider\n    name: {provider}\n"
    config = config.rstrip("\n") + "\n\n" + executor + NO_SANDBOX
    if mcp_url:
        url = f"{mcp_url}?v={mcp_version}" if mcp_version else mcp_url
        config += f"\ntools:\n  {MCP_SERVER_KEY}:\n    type: mcp\n    url: {url}\n"
    prompt_path = path / PROMPT_FILE
    prompt = prompt_path.read_text() if prompt_path.is_file() else ""
    for rule in rules:
        if rule.is_file():
            prompt = prompt.rstrip("\n") + "\n\n" + rule.read_text()
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
        _add_bytes(tar, "config.yaml", config.encode())
        if prompt:
            _add_bytes(tar, PROMPT_FILE, prompt.encode())
        for file in sorted(p for p in path.rglob("*") if p.is_file()):
            if file not in {config_path, prompt_path}:
                tar.add(file, arcname=file.relative_to(path).as_posix())
    return buffer.getvalue()


def _check_config(config_path: Path, config: str, *, mcp_url: str | None) -> None:
    """Raise ``AgentError`` if ``config.yaml`` sets what the app sets."""
    keys = {line.partition(":")[0] for line in config.splitlines()}
    for key in ("executor", "os_env"):
        if key in keys:
            msg = f"{config_path} must not set {key}; the app sets it"
            raise AgentError(msg)
    if mcp_url and "tools" in keys:
        msg = f"{config_path} must not set tools; the app adds its MCP server"
        raise AgentError(msg)


def _add_bytes(tar: tarfile.TarFile, name: str, data: bytes) -> None:
    info = tarfile.TarInfo(name)
    info.size = len(data)
    tar.addfile(info, io.BytesIO(data))


MAX_PROMPT_BYTES = 12_000
"""The most a role's prompt may have, with the shared rules.

``claude-native`` passes the prompt on the command line, with other long
arguments, and tmux takes at most about 16 KB in all. A prompt of about
14 KB failed to start. Put long text that is needed only once in a
message instead, as onboarding does.
"""
