"""Secrets: exchange API keys and wallet keys.

The person saves them in the app. Agents and bots read them from the app's
HTTP API by name. They live in one JSON file outside the workspace, so they
never go into the workspace files or its Git.

Each secret has a **kind**, which says which fields it has:

- ``exchange``: ``api_key`` and ``api_secret``. Most exchanges, like
  Binance, Bybit, and Kraken.
- ``exchange-passphrase``: ``api_key``, ``api_secret``, and
  ``passphrase``. Exchanges like OKX, Bitget, and KuCoin.
- ``wallet``: ``private_key``, and maybe ``address``. A wallet for DEXs and
  DeFi, like Hyperliquid.
- ``ollama-cloud``: ``api_key``. An Ollama Cloud key, for agents that run on
  Ollama Cloud models.
- ``cloudflare-ai-gateway``: ``account_id``, ``gateway_id``, and
  ``api_token``. A Cloudflare AI Gateway, for agents that run through it.

The last two are **LLM gateway** secrets. Only the app uses them: it passes
the agents' model requests on and adds the key (see ``llm_gateways.py``).
:meth:`SecretStore.get` refuses them, so agents and bots never get them.

This is not strong security. The file is only readable by its owner (mode
``0600``), and that is all. It fits an app that runs on your own machine or
your own private network.

A secret can also be kept in 1Password. Then each of its secret fields
holds a **secret reference**, like ``op://Trading/Binance/api_key``, and not
the value. The app never sees the value, and does not give it to agents:
:meth:`SecretStore.get` refuses. Only bots get the values, as environment
variables, because the bot runner starts them with ``op run`` (see
``bot_runner.py``).
"""

import json
import os
import re
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

NAME_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
"""Short, lowercase names with dashes, like ``binance-main``."""

FILE_MODE = 0o600

REF_PREFIX = "op://"
REF_PATTERN = re.compile(r"^op://[^/\s]+/[^/]+/\S.*$")
"""A 1Password secret reference: ``op://<vault>/<item>/[<section>/]<field>``."""

SOURCE_APP = "app"
"""The app keeps the values, in its secrets file."""
SOURCE_1PASSWORD = "1password"
"""1Password keeps the values. The app keeps only the references."""


def is_ref(value: str) -> bool:
    """Return ``True`` if ``value`` is a 1Password secret reference."""
    return value.startswith(REF_PREFIX)


def env_name(secret: str, field: str) -> str:
    """Return the environment variable a bot gets a field in.

    For example, ``binance-main`` and ``api_key`` give
    ``BINANCE_MAIN_API_KEY``.
    """
    return f"{secret}_{field}".upper().replace("-", "_")


@dataclass(frozen=True)
class Field:
    """A field of a secret kind.

    ``secret`` is ``False`` for a public value, like a wallet address. The
    app does not hide public values in logs or Git. ``pattern``, if set,
    is a regular expression the whole value must match.
    """

    name: str
    required: bool = True
    secret: bool = True
    pattern: str | None = None


@dataclass(frozen=True)
class Kind:
    """A kind of secret.

    ``app_only`` is ``True`` for an LLM gateway: only the app uses its
    values (see ``llm_gateways.py``). Agents and bots cannot read them.
    """

    id: str
    label: str
    fields: tuple[Field, ...]
    app_only: bool = False


OLLAMA_CLOUD = "ollama-cloud"
URL_PART = r"[A-Za-z0-9_-]{1,64}"
"""An ID that goes into a URL, like a Cloudflare account ID."""
CLOUDFLARE_AI_GATEWAY = "cloudflare-ai-gateway"


KINDS: dict[str, Kind] = {
    kind.id: kind
    for kind in (
        Kind(
            "exchange",
            "Exchange: API key and secret",
            (Field("api_key"), Field("api_secret")),
        ),
        Kind(
            "exchange-passphrase",
            "Exchange: API key, secret, and passphrase",
            (Field("api_key"), Field("api_secret"), Field("passphrase")),
        ),
        Kind(
            "wallet",
            "Wallet: private key",
            (
                Field("private_key"),
                Field("address", required=False, secret=False),
            ),
        ),
        Kind(
            OLLAMA_CLOUD,
            "LLM: Ollama Cloud API key",
            (Field("api_key"),),
            app_only=True,
        ),
        Kind(
            CLOUDFLARE_AI_GATEWAY,
            "LLM: Cloudflare AI Gateway",
            (
                Field("account_id", secret=False, pattern=URL_PART),
                Field("gateway_id", secret=False, pattern=URL_PART),
                Field("api_token"),
            ),
            app_only=True,
        ),
    )
}


class SecretError(Exception):
    """A secret that is not usable, or a bad secrets file."""


class NoSecretError(SecretError):
    """There is no secret with this name."""

    def __init__(self, name: str) -> None:
        super().__init__(f"no secret named {name!r}")


class InOnePasswordError(SecretError):
    """The secret is kept in 1Password, so the app does not give its values."""

    def __init__(self, name: str) -> None:
        super().__init__(
            f"{name!r} is kept in 1Password. The app does not give its values to "
            f'agents. Start the bot with "secrets": ["{name}"]: the bot gets the '
            "values as environment variables, like "
            f"{env_name(name, 'api_key')}."
        )


class AppOnlySecretError(SecretError):
    """The secret is an LLM gateway key, which only the app uses."""

    def __init__(self, name: str) -> None:
        super().__init__(
            f"{name!r} is an LLM gateway key. Only the app uses it, to pass "
            "model requests on. Agents and bots cannot read it."
        )


class NotGatewayError(SecretError):
    """The secret is not an LLM gateway."""

    def __init__(self, name: str) -> None:
        super().__init__(f"{name!r} is not an LLM gateway secret")


@dataclass(frozen=True)
class SecretInfo:
    """A secret without its values. ``fields`` are the fields it has.

    ``source`` is :data:`SOURCE_APP` or :data:`SOURCE_1PASSWORD`.
    ``readable`` is ``False`` when agents cannot read the values: a secret
    kept in 1Password, or an LLM gateway, which only the app uses.
    """

    name: str
    kind: str
    venue: str
    note: str
    fields: list[str]
    updated_at: int
    source: str
    readable: bool = True


@dataclass(frozen=True)
class SecretValues:
    """A secret with its values."""

    name: str
    kind: str
    venue: str
    values: dict[str, str]


@dataclass(frozen=True)
class _Secret:
    kind: str
    venue: str
    note: str
    values: dict[str, str]
    updated_at: int

    @property
    def source(self) -> str:
        """Where the secret fields are kept. Public fields do not count."""
        kind = KINDS.get(self.kind)
        public = {f.name for f in kind.fields if not f.secret} if kind else set()
        if any(is_ref(v) for k, v in self.values.items() if k not in public):
            return SOURCE_1PASSWORD
        return SOURCE_APP

    @property
    def app_only(self) -> bool:
        kind = KINDS.get(self.kind)
        return kind is not None and kind.app_only

    def info(self, name: str) -> SecretInfo:
        return SecretInfo(
            name=name,
            kind=self.kind,
            venue=self.venue,
            note=self.note,
            fields=list(self.values),
            updated_at=self.updated_at,
            source=self.source,
            readable=not self.app_only and self.source == SOURCE_APP,
        )


def check_name(name: str) -> None:
    if not NAME_PATTERN.fullmatch(name):
        msg = (
            f"bad secret name {name!r}: use lowercase letters, digits, and "
            "dashes, like binance-main"
        )
        raise SecretError(msg)


def check_values(kind_id: str, values: dict[str, str]) -> dict[str, str]:
    """Return ``values`` without empty fields, or raise ``SecretError``."""
    kind = KINDS.get(kind_id)
    if kind is None:
        msg = f"unknown kind {kind_id!r}: use one of {', '.join(KINDS)}"
        raise SecretError(msg)
    known = {f.name for f in kind.fields}
    if unknown := sorted(set(values) - known):
        msg = f"{kind_id} has no field {', '.join(unknown)}"
        raise SecretError(msg)
    cleaned = {k: v.strip() for k, v in values.items() if v.strip()}
    if missing := [f.name for f in kind.fields if f.required and f.name not in cleaned]:
        msg = f"{kind_id} needs {', '.join(missing)}"
        raise SecretError(msg)
    _check_refs(kind, cleaned)
    for f in kind.fields:
        value = cleaned.get(f.name)
        if f.pattern and value is not None and not re.fullmatch(f.pattern, value):
            msg = f"bad {f.name}: use letters, digits, dashes, and underscores"
            raise SecretError(msg)
    return {f.name: cleaned[f.name] for f in kind.fields if f.name in cleaned}


def _check_refs(kind: Kind, values: dict[str, str]) -> None:
    """Check that the secret fields are all references, or none of them.

    A public field, like a wallet address, may be either. An LLM gateway
    key may not be a reference: the app adds the key to each model request
    itself, so it would have to read the value.
    """
    if kind.app_only and any(is_ref(v) for v in values.values()):
        msg = (
            "an LLM gateway key cannot be a 1Password reference: the app adds "
            "it to each model request, so save the key itself"
        )
        raise SecretError(msg)
    bad = sorted(k for k, v in values.items() if is_ref(v) and not REF_PATTERN.match(v))
    if bad:
        msg = (
            f"{', '.join(bad)} is not a 1Password secret reference. "
            "Use op://<vault>/<item>/<field>"
        )
        raise SecretError(msg)
    secret = [values[f.name] for f in kind.fields if f.secret and f.name in values]
    if any(is_ref(v) for v in secret) and not all(is_ref(v) for v in secret):
        msg = "use 1Password references (op://...) for all secret fields, or for none"
        raise SecretError(msg)


def _parse(item: object) -> _Secret | None:
    if not isinstance(item, dict):
        return None
    values = item.get("values")
    if not isinstance(values, dict):
        return None
    return _Secret(
        kind=str(item.get("kind", "")),
        venue=str(item.get("venue", "")),
        note=str(item.get("note", "")),
        values={str(k): str(v) for k, v in values.items()},
        updated_at=_int(item.get("updated_at")),
    )


def _int(value: object) -> int:
    """Return ``value`` as a whole number, or ``0`` (for a file edited by hand)."""
    try:
        return int(value)  # ty: ignore[invalid-argument-type]
    except TypeError, ValueError:
        return 0


class SecretStore:
    """The secrets in one JSON file, by name."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def _load(self) -> dict[str, _Secret]:
        if not self.path.is_file():
            return {}
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except ValueError as error:
            msg = f"{self.path} is not valid JSON"
            raise SecretError(msg) from error
        if not isinstance(raw, dict):
            msg = f"{self.path} must hold a JSON object"
            raise SecretError(msg)
        secrets = {str(name): _parse(item) for name, item in raw.items()}
        return {name: s for name, s in secrets.items() if s is not None}

    def _save(self, secrets: dict[str, _Secret]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data = {
            name: {
                "kind": s.kind,
                "venue": s.venue,
                "note": s.note,
                "values": s.values,
                "updated_at": s.updated_at,
            }
            for name, s in sorted(secrets.items())
        }
        tmp = self.path.with_name(self.path.name + ".tmp")
        # Create the file with mode 0600 from the start, so the values are
        # never readable by others, not even for a moment.
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, FILE_MODE)
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            json.dump(data, file, indent=2, ensure_ascii=False)
            file.write("\n")
        tmp.chmod(FILE_MODE)
        tmp.replace(self.path)

    def all(self) -> list[SecretInfo]:
        """Return all secrets without values, sorted by name."""
        return [s.info(name) for name, s in sorted(self._load().items())]

    def get(self, name: str) -> SecretValues:
        """Return a secret with its values, for agents and bots.

        Raise :class:`AppOnlySecretError` for an LLM gateway, and
        :class:`InOnePasswordError` for a secret kept in 1Password.
        """
        secret = self._load().get(name)
        if secret is None:
            raise NoSecretError(name)
        if secret.app_only:
            raise AppOnlySecretError(name)
        if secret.source == SOURCE_1PASSWORD:
            raise InOnePasswordError(name)
        return SecretValues(
            name=name, kind=secret.kind, venue=secret.venue, values=dict(secret.values)
        )

    def gateway(self, name: str) -> SecretValues:
        """Return an LLM gateway secret with its values, for the app itself.

        Raise :class:`NotGatewayError` for any other secret.
        """
        secret = self._load().get(name)
        if secret is None:
            raise NoSecretError(name)
        if not secret.app_only:
            raise NotGatewayError(name)
        return SecretValues(
            name=name, kind=secret.kind, venue=secret.venue, values=dict(secret.values)
        )

    def check_names(self, names: list[str]) -> None:
        """Raise if a bot cannot get a secret in ``names``.

        :class:`NoSecretError` if it does not exist, and
        :class:`AppOnlySecretError` for an LLM gateway key.
        """
        secrets = self._load()
        for name in names:
            secret = secrets.get(name)
            if secret is None:
                raise NoSecretError(name)
            if secret.app_only:
                raise AppOnlySecretError(name)

    def bot_env(self, names: list[str]) -> dict[str, str]:
        """Return the environment variables for a bot that uses ``names``.

        Each field of each secret is one variable (see :func:`env_name`).
        The value is the secret value, or, for a secret kept in 1Password,
        its reference. ``op run`` turns a reference into the value.
        """
        secrets = self._load()
        env: dict[str, str] = {}
        for name in names:
            secret = secrets.get(name)
            if secret is None:
                raise NoSecretError(name)
            if secret.app_only:
                raise AppOnlySecretError(name)
            env |= {env_name(name, k): v for k, v in secret.values.items()}
        return env

    def hidden_values(self) -> list[str]:
        """Return the values to hide in logs and keep out of Git.

        Public fields, like a wallet address, are not in it. Neither are
        1Password references: the app does not know those values, and
        ``op run`` hides them in a bot's output.
        """
        result = []
        for secret in self._load().values():
            kind = KINDS.get(secret.kind)
            public = {f.name for f in kind.fields if not f.secret} if kind else set()
            result += [
                v
                for k, v in secret.values.items()
                if v and k not in public and not is_ref(v)
            ]
        return result

    def set(
        self,
        name: str,
        kind: str,
        values: dict[str, str],
        *,
        venue: str = "",
        note: str = "",
    ) -> SecretInfo:
        """Add a secret, or replace it."""
        check_name(name)
        secret = _Secret(
            kind=kind,
            venue=venue.strip(),
            note=note.strip(),
            values=check_values(kind, values),
            updated_at=int(time.time()),
        )
        secrets = self._load()
        secrets[name] = secret
        self._save(secrets)
        return secret.info(name)

    def delete(self, name: str) -> None:
        """Delete a secret for good."""
        secrets = self._load()
        if secrets.pop(name, None) is None:
            raise NoSecretError(name)
        self._save(secrets)
