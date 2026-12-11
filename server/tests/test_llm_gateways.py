"""LLM gateways and Omnigent providers.

Secrets only the app uses, the route that passes model requests on, and
agents that get their model from an Omnigent provider.
"""

from __future__ import annotations

from http import HTTPStatus
from typing import TYPE_CHECKING

import httpx
import pytest
from conftest import APP_URL, LOCAL, REMOTE
from fastapi.testclient import TestClient

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from pathlib import Path

    from fastapi import FastAPI
    from support.omnigent import OmnigentEmulator

OLLAMA = {"kind": "ollama-cloud", "values": {"api_key": "ollama-k3y"}}
CLOUDFLARE_VALUES = {
    "account_id": "acc123",
    "gateway_id": "my-gw",
    "api_token": "cf-t0ken",
}
CLOUDFLARE = {"kind": "cloudflare-ai-gateway", "values": CLOUDFLARE_VALUES}
MESSAGE = {"model": "glm-5.3-flash", "max_tokens": 10, "messages": []}


class Upstream:
    """Stands in for Ollama Cloud and Cloudflare. Keeps the requests."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.fail = False

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if self.fail:
            msg = "no route to host"
            raise httpx.ConnectError(msg, request=request)
        self.requests.append(request)
        return httpx.Response(
            HTTPStatus.OK,
            headers={"content-type": "text/event-stream", "set-cookie": "a=b"},
            # A stream, like a real answer, not a body read already.
            stream=httpx.ByteStream(b"event: message_start\ndata: {}\n\n"),
        )


@pytest.fixture
def upstream() -> Upstream:
    return Upstream()


@pytest.fixture
def client(
    make_app: Callable[..., FastAPI], upstream: Upstream
) -> Iterator[TestClient]:
    app = make_app(llm=httpx.MockTransport(upstream))
    with TestClient(app, base_url=APP_URL, client=LOCAL) as test_client:
        yield test_client


def test_agents_and_bots_cannot_read_a_gateway_key(client: TestClient) -> None:
    client.put("/api/secrets/ollama", json=OLLAMA)
    [listed] = client.get("/api/secrets").json()
    values = client.get("/api/secrets/ollama/values")
    assert listed["readable"] is False
    assert values.status_code == HTTPStatus.CONFLICT
    assert "Only the app uses it" in values.json()["detail"]
    assert "ollama-k3y" not in values.text


def test_a_gateway_id_must_fit_in_a_url(client: TestClient) -> None:
    bad = {**CLOUDFLARE, "values": CLOUDFLARE_VALUES | {"gateway_id": "a/../b"}}
    response = client.put("/api/secrets/cf", json=bad)
    assert response.status_code == HTTPStatus.BAD_REQUEST
    assert "bad gateway_id" in response.json()["detail"]


def test_ollama_cloud_gets_the_key(client: TestClient, upstream: Upstream) -> None:
    client.put("/api/secrets/ollama", json=OLLAMA)
    response = client.post(
        "/api/llm/ollama/v1/messages?beta=true",
        json=MESSAGE,
        headers={
            "x-api-key": "oca-local",
            "authorization": "Bearer oca-local",
            "anthropic-version": "2023-06-01",
        },
    )
    [sent] = upstream.requests
    assert response.status_code == HTTPStatus.OK
    assert response.text == "event: message_start\ndata: {}\n\n"
    assert "set-cookie" not in response.headers
    assert str(sent.url) == "https://ollama.com/v1/messages?beta=true"
    assert sent.headers["authorization"] == "Bearer ollama-k3y"
    assert "x-api-key" not in sent.headers
    assert sent.headers["anthropic-version"] == "2023-06-01"
    assert b"glm-5.3-flash" in sent.content


def test_cloudflare_gets_its_own_header(client: TestClient, upstream: Upstream) -> None:
    client.put("/api/secrets/cf", json=CLOUDFLARE)
    client.post(
        "/api/llm/cf/v1/messages", json=MESSAGE, headers={"x-api-key": "oca-local"}
    )
    [sent] = upstream.requests
    assert str(sent.url) == (
        "https://gateway.ai.cloudflare.com/v1/acc123/my-gw/anthropic/v1/messages"
    )
    assert sent.headers["cf-aig-authorization"] == "Bearer cf-t0ken"
    # No provider key: the gateway pays (Unified Billing) or uses its stored key.
    assert "x-api-key" not in sent.headers
    assert "authorization" not in sent.headers


@pytest.mark.parametrize(
    ("secret", "path", "status"),
    [
        ("nobody", "v1/messages", HTTPStatus.NOT_FOUND),
        ("binance", "v1/messages", HTTPStatus.BAD_REQUEST),
        ("ollama", "api/tags", HTTPStatus.BAD_REQUEST),
        ("ollama", "v1/../api/tags", HTTPStatus.BAD_REQUEST),
    ],
)
def test_what_the_route_refuses(
    client: TestClient, upstream: Upstream, secret: str, path: str, status: int
) -> None:
    client.put("/api/secrets/ollama", json=OLLAMA)
    binance = {"kind": "exchange", "values": {"api_key": "k", "api_secret": "s"}}
    client.put("/api/secrets/binance", json=binance)
    response = client.post(f"/api/llm/{secret}/{path}", json=MESSAGE)
    assert response.status_code == status
    assert response.json()["type"] == "error"
    assert upstream.requests == []


def test_only_from_this_machine(client: TestClient, upstream: Upstream) -> None:
    client.put("/api/secrets/ollama", json=OLLAMA)
    remote = TestClient(client.app, base_url=APP_URL, client=REMOTE)
    response = remote.post("/api/llm/ollama/v1/messages", json=MESSAGE)
    assert response.status_code == HTTPStatus.FORBIDDEN
    assert upstream.requests == []


def test_an_upstream_that_is_down(client: TestClient, upstream: Upstream) -> None:
    client.put("/api/secrets/ollama", json=OLLAMA)
    upstream.fail = True
    response = client.post("/api/llm/ollama/v1/messages", json=MESSAGE)
    assert response.status_code == HTTPStatus.BAD_GATEWAY
    assert "ConnectError" in response.json()["error"]["message"]
    assert "ollama-k3y" not in response.text


PROVIDERS = """\
providers:
  ollama:
    kind: gateway
    anthropic:
      base_url: http://127.0.0.1:8000/api/llm/ollama
      api_key: oca-local
      models:
        default: glm-5.3-flash
        opus: kimi-k3.1-pro
  claude:
    kind: subscription
    cli: claude
"""


@pytest.fixture
def omnigent_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Write an Omnigent ``config.yaml`` with a provider, in a temporary folder."""
    folder = tmp_path / "omnigent"
    folder.mkdir()
    (folder / "config.yaml").write_text(PROVIDERS)
    monkeypatch.setenv("OMNIGENT_CONFIG_HOME", str(folder))
    return folder


@pytest.mark.usefixtures("omnigent_config")
def test_list_providers(client: TestClient) -> None:
    assert client.get("/api/providers").json() == [
        {
            "id": "ollama",
            "kind": "gateway",
            "families": {"anthropic": ["glm-5.3-flash", "kimi-k3.1-pro"]},
        }
    ]
    harnesses = {h["id"]: h["family"] for h in client.get("/api/harnesses").json()}
    models = client.get("/api/harnesses/claude-native/models?provider=ollama")
    assert harnesses["claude-native"] == "anthropic"
    assert models.json() == [
        {
            "id": "glm-5.3-flash",
            "name": "glm-5.3-flash",
            "default": True,
            "efforts": [],
        },
        {
            "id": "kimi-k3.1-pro",
            "name": "kimi-k3.1-pro",
            "default": False,
            "efforts": [],
        },
    ]


@pytest.mark.usefixtures("omnigent_config")
def test_create_an_agent_on_a_provider(
    client: TestClient, omnigent: OmnigentEmulator
) -> None:
    body = {"role": "worker", "harness": "claude-native", "name": "W"}
    created = client.post("/api/agents", json=body | {"provider": "ollama"}).json()
    plain = client.post("/api/agents", json=body).json()
    listed = {a["id"]: a["provider"] for a in client.get("/api/agents").json()}
    assert created["provider"] == "ollama"
    assert listed == {created["id"]: "ollama", plain["id"]: None}
    on_provider, own_login = (f["config.yaml"] for f in omnigent.installed)
    assert "\nname: worker-claude-native-ollama\n" in on_provider
    assert "  auth:\n    type: provider\n    name: ollama\n" in on_provider
    assert "\nname: worker-claude-native\n" in own_login
    assert "auth:" not in own_login
    assert omnigent.session(created["id"])["labels"]["oca.provider"] == "ollama"


@pytest.mark.usefixtures("omnigent_config")
@pytest.mark.parametrize(
    ("harness", "provider", "error"),
    [
        ("claude-native", "nowhere", "no provider 'nowhere'"),
        ("codex-native", "ollama", "codex-native cannot use provider 'ollama'"),
        ("claude-native", "a\nb", "bad provider name"),
    ],
)
def test_a_provider_the_harness_cannot_use(
    client: TestClient, harness: str, provider: str, error: str
) -> None:
    body = {"role": "worker", "harness": harness, "name": "W", "provider": provider}
    response = client.post("/api/agents", json=body)
    assert response.status_code == HTTPStatus.BAD_REQUEST
    assert error in response.json()["detail"]


def test_a_gateway_key_is_not_a_1password_reference(client: TestClient) -> None:
    refs = {"kind": "ollama-cloud", "values": {"api_key": "op://AI/Ollama/key"}}
    response = client.put("/api/secrets/ollama", json=refs)
    assert response.status_code == HTTPStatus.BAD_REQUEST
    assert "cannot be a 1Password reference" in response.json()["detail"]


def test_a_bot_cannot_get_a_gateway_key(client: TestClient, workspace: Path) -> None:
    client.put("/api/secrets/ollama", json=OLLAMA)
    (workspace / "strategies" / "carry").mkdir(parents=True)
    body = {"folder": "strategies/carry", "command": ["true"], "secrets": ["ollama"]}
    response = client.put("/api/bots/carry", json=body)
    assert response.status_code == HTTPStatus.CONFLICT
    assert client.get("/api/bots").json() == []
    [secret] = client.get("/api/secrets").json()
    assert (secret["source"], secret["readable"]) == ("app", False)
