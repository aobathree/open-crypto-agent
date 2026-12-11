"""The secret check in ``agents/OPERATIONS.md``, which agents run before a push."""

from __future__ import annotations

import io
import re
import subprocess
import urllib.error
import urllib.request
from contextlib import redirect_stdout
from typing import TYPE_CHECKING

import pytest
from open_crypto_agent.app import AGENTS_DIR

if TYPE_CHECKING:
    from pathlib import Path

    from fastapi.testclient import TestClient

APP = "http://127.0.0.1:8000"


def check_script() -> str:
    """Return the Python check from ``OPERATIONS.md``."""
    text = (AGENTS_DIR / "OPERATIONS.md").read_text()
    found = re.search(r"python3 - <<'EOF'\n(.*?)\nEOF\n", text, re.DOTALL)
    assert found, "OPERATIONS.md has no secret check"
    return found.group(1)


def run_check(client: TestClient, repo: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    """Run the check in ``repo``, with its HTTP calls sent to ``client``."""

    def urlopen(url: str) -> io.BytesIO:
        assert url.startswith(APP)
        response = client.get(url.removeprefix(APP))
        if response.status_code >= 400:  # noqa: PLR2004 - HTTP errors.
            raise urllib.error.HTTPError(url, response.status_code, "", {}, None)  # ty: ignore[invalid-argument-type]
        return io.BytesIO(response.content)

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    monkeypatch.chdir(repo)
    out = io.StringIO()
    with redirect_stdout(out):
        exec(check_script(), {})  # noqa: S102 - the script agents run.
    return out.getvalue().strip()


def git(repo: Path, *args: str) -> None:
    subprocess.run(  # noqa: S603 - git with fixed arguments.
        ["git", "-C", str(repo), *args],  # noqa: S607 - git from PATH.
        check=True,
        capture_output=True,
    )


@pytest.mark.parametrize(("leak", "expected"), [(False, "clean"), (True, "found")])
def test_the_check_skips_secrets_agents_cannot_read(
    client: TestClient,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    leak: bool,  # noqa: FBT001
    expected: str,
) -> None:
    binance = {"kind": "exchange", "values": {"api_key": "k3y-1", "api_secret": "s3c"}}
    ollama = {"kind": "ollama-cloud", "values": {"api_key": "ollama-k3y"}}
    in_1password = {
        "kind": "exchange",
        "values": {"api_key": "op://T/B/api_key", "api_secret": "op://T/B/secret"},
    }
    client.put("/api/secrets/binance", json=binance)
    client.put("/api/secrets/ollama", json=ollama)
    client.put("/api/secrets/okx", json=in_1password)
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q")
    (repo / "notes.md").write_text("k3y-1\n" if leak else "nothing here\n")
    git(repo, "add", ".")
    git(
        repo,
        "-c",
        "user.name=t",
        "-c",
        "user.email=t@example.com",
        "commit",
        "-qm",
        "x",
    )
    assert run_check(client, repo, monkeypatch) == expected
