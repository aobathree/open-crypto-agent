"""LLM gateways: run agents on Ollama Cloud or through Cloudflare AI Gateway.

Harnesses like ``claude-native`` (Claude Code) speak the Anthropic Messages
API. Ollama Cloud and Cloudflare AI Gateway both take it, but they want
their own key, in their own header:

- Ollama Cloud: ``Authorization: Bearer <api_key>``, at ``https://ollama.com``.
- Cloudflare AI Gateway: ``cf-aig-authorization: Bearer <api_token>``, at
  ``https://gateway.ai.cloudflare.com/v1/<account>/<gateway>/anthropic``.
  With no Anthropic key in ``x-api-key``, the gateway pays with Unified
  Billing or uses the key stored in the gateway (BYOK). Claude Code cannot
  send this header by itself.

So the app passes the requests on. An Omnigent provider points the harness
at ``http://127.0.0.1:<port>/api/llm/<secret>``. The app drops the key the
harness sends (a dummy one), adds the real key from the secret ``<secret>``,
and streams the answer back. The key stays in the app: agents, bots, and
the harness never see it.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING

import httpx

from open_crypto_agent.secrets_store import (
    CLOUDFLARE_AI_GATEWAY,
    OLLAMA_CLOUD,
    SecretError,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

    from open_crypto_agent.secrets_store import SecretValues

OLLAMA_CLOUD_URL = "https://ollama.com"
CLOUDFLARE_URL = (
    "https://gateway.ai.cloudflare.com/v1/{account_id}/{gateway_id}/anthropic"
)

PATH_PREFIX = "v1/"
"""The only paths the app passes on, like ``v1/messages``."""

TIMEOUT = httpx.Timeout(600.0, connect=30.0)
"""A model may think for minutes before it sends the first token."""

DROP_REQUEST_HEADERS = frozenset(
    {
        # The harness's own credentials. The app sends the real ones.
        "authorization",
        "x-api-key",
        "cf-aig-authorization",
        # Set again by httpx for the upstream.
        "host",
        "content-length",
        "connection",
        "keep-alive",
        "transfer-encoding",
        "upgrade",
        "te",
        "trailer",
        "proxy-authorization",
        "proxy-connection",
        # Headers that tell where the request came from.
        "forwarded",
        "x-forwarded-for",
        "x-forwarded-host",
        "x-forwarded-proto",
        "x-real-ip",
        "cookie",
    }
)

DROP_RESPONSE_HEADERS = frozenset(
    {
        "connection",
        "keep-alive",
        "transfer-encoding",
        "content-length",
        "set-cookie",
    }
)


@dataclass(frozen=True)
class Upstream:
    """Where an LLM gateway secret sends requests, and the key it adds."""

    base_url: str
    headers: dict[str, str]


def upstream(secret: SecretValues) -> Upstream:
    """Return the upstream of an LLM gateway secret."""
    values = secret.values
    if secret.kind == OLLAMA_CLOUD:
        return Upstream(
            OLLAMA_CLOUD_URL, {"authorization": f"Bearer {values['api_key']}"}
        )
    if secret.kind == CLOUDFLARE_AI_GATEWAY:
        url = CLOUDFLARE_URL.format(
            account_id=values["account_id"], gateway_id=values["gateway_id"]
        )
        return Upstream(url, {"cf-aig-authorization": f"Bearer {values['api_token']}"})
    msg = f"{secret.name!r} is not an LLM gateway secret"
    raise SecretError(msg)


def request_headers(incoming: Mapping[str, str], upstream: Upstream) -> dict[str, str]:
    """Return the headers to send upstream: the harness's, with the real key."""
    headers = {
        name: value
        for name, value in incoming.items()
        if name.lower() not in DROP_REQUEST_HEADERS
    }
    return headers | upstream.headers


def response_headers(incoming: Mapping[str, str]) -> dict[str, str]:
    """Return the headers of the upstream answer to send back to the harness."""
    return {
        name: value
        for name, value in incoming.items()
        if name.lower() not in DROP_RESPONSE_HEADERS
    }


def check_path(path: str) -> None:
    """Raise ``SecretError`` for a path the app does not pass on."""
    parts = path.split("/")
    if not path.startswith(PATH_PREFIX) or any(p in {"", ".", ".."} for p in parts):
        msg = f"the app passes on only paths like v1/messages, not {path!r}"
        raise SecretError(msg)


def error_body(message: str) -> dict[str, object]:
    """Return an error in the shape of the Anthropic API, which harnesses show."""
    return {"type": "error", "error": {"type": "api_error", "message": message}}
