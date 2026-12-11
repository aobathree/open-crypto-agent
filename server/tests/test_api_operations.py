"""Routes for secrets and bots."""

from __future__ import annotations

from http import HTTPStatus

import pytest
from conftest import APP_URL, REMOTE
from fastapi.testclient import TestClient


@pytest.fixture
def remote(client: TestClient) -> TestClient:
    """Return a client of the same app, on another machine."""
    return TestClient(client.app, base_url=APP_URL, client=REMOTE)


BINANCE = {
    "kind": "exchange",
    "venue": "binance",
    "note": "Binance",
    "values": {"api_key": "k3y", "api_secret": "s3cret"},
}


def test_secrets(client: TestClient) -> None:
    response = client.put("/api/secrets/binance-main", json=BINANCE)
    assert response.status_code == HTTPStatus.OK
    assert response.json()["fields"] == ["api_key", "api_secret"]
    assert "s3cret" not in response.text
    listed = client.get("/api/secrets")
    assert [(s["name"], s["kind"], s["venue"]) for s in listed.json()] == [
        ("binance-main", "exchange", "binance")
    ]
    assert "s3cret" not in listed.text
    values = client.get("/api/secrets/binance-main/values").json()
    assert values == {
        "name": "binance-main",
        "kind": "exchange",
        "venue": "binance",
        "values": {"api_key": "k3y", "api_secret": "s3cret"},
    }
    assert client.delete("/api/secrets/binance-main").status_code == (
        HTTPStatus.NO_CONTENT
    )
    missing = client.get("/api/secrets/binance-main/values")
    assert missing.status_code == HTTPStatus.NOT_FOUND


def test_secret_kinds(client: TestClient) -> None:
    kinds = client.get("/api/secret-kinds").json()
    assert [(k["id"], k["app_only"]) for k in kinds] == [
        ("exchange", False),
        ("exchange-passphrase", False),
        ("wallet", False),
        ("ollama-cloud", True),
        ("cloudflare-ai-gateway", True),
    ]
    wallet = kinds[2]["fields"]
    assert wallet[1] == {"name": "address", "required": False, "secret": False}


@pytest.mark.parametrize(
    "body",
    [
        {**BINANCE, "kind": "exchange-passphrase"},
        {**BINANCE, "kind": "nope"},
    ],
)
def test_bad_secret(client: TestClient, body: dict[str, object]) -> None:
    response = client.put("/api/secrets/binance-main", json=body)
    assert response.status_code == HTTPStatus.BAD_REQUEST


def test_bad_secret_name(client: TestClient) -> None:
    response = client.put("/api/secrets/Bad_Name", json=BINANCE)
    assert response.status_code == HTTPStatus.BAD_REQUEST


def test_secret_values_only_from_this_machine(
    client: TestClient, remote: TestClient
) -> None:
    client.put("/api/secrets/a", json=BINANCE)
    assert remote.get("/api/secrets").status_code == HTTPStatus.OK
    response = remote.get("/api/secrets/a/values")
    assert response.status_code == HTTPStatus.FORBIDDEN


@pytest.mark.parametrize("method", ["GET", "PUT", "POST", "DELETE"])
def test_unknown_api_route_is_not_found(client: TestClient, method: str) -> None:
    response = client.request(method, "/api/nope/x")
    assert response.status_code == HTTPStatus.NOT_FOUND
    assert "restart" in response.json()["detail"]


def test_start_bot_only_from_this_machine(remote: TestClient) -> None:
    body = {"folder": "strategies/carry", "command": ["true"]}
    response = remote.put("/api/bots/carry", json=body)
    assert response.status_code == HTTPStatus.FORBIDDEN


def test_unknown_bot(client: TestClient) -> None:
    assert client.get("/api/bots").json() == []
    response = client.get("/api/bots/none/logs")
    assert response.status_code == HTTPStatus.NOT_FOUND
    response = client.post("/api/bots/none/start")
    assert response.status_code == HTTPStatus.NOT_FOUND
