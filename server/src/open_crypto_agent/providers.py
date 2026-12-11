"""Omnigent providers: other places a harness can get its model from.

By default, a harness uses its own login, like Claude Code with a Claude
account. An Omnigent **provider** sends the harness somewhere else, like
Ollama Cloud or Cloudflare AI Gateway (see ``llm_gateways.py``). Providers
are in the ``providers:`` block of ``~/.omnigent/config.yaml``. An agent
created with a provider has ``executor.auth: {type: provider, name: ...}``
(see :func:`~open_crypto_agent.bundle.bundle_agent`).

Each provider serves one or more API **families**: ``anthropic`` for
Claude harnesses, ``openai`` for Codex harnesses. A harness can use a
provider only if the provider serves its family.
"""

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

from omnigent.errors import OmnigentError
from omnigent.onboarding.provider_config import (
    load_config,
    load_providers,
    provider_family_for_harness,
)

from open_crypto_agent.errors import AgentError

NAME_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")
"""Provider names the app takes. The name goes into an agent's ``config.yaml``."""

if TYPE_CHECKING:
    from omnigent.onboarding.provider_config import FamilyConfig


@dataclass(frozen=True)
class Provider:
    """An Omnigent provider, without its credentials.

    ``families`` maps each family it serves to the models it lists there,
    the default first.
    """

    id: str
    kind: str
    families: dict[str, tuple[str, ...]]


def list_providers() -> list[Provider]:
    """Return the providers in ``~/.omnigent/config.yaml`` that serve a family.

    Providers without families, like a CLI login, are left out: they are
    what a harness does without a provider.
    """
    try:
        entries = load_providers(load_config())
    except OmnigentError as error:
        msg = f"~/.omnigent/config.yaml has a bad provider: {error}"
        raise AgentError(msg) from error
    result = []
    for name, entry in sorted(entries.items()):
        families = {
            family: _models(config) for family, config in sorted(entry.families.items())
        }
        if families:
            result.append(Provider(id=name, kind=entry.kind, families=families))
    return result


def _models(config: FamilyConfig) -> tuple[str, ...]:
    """Return the model ids in a family's ``models:`` map, the default first."""
    models = config.models
    ordered = ([models["default"]] if "default" in models else []) + list(
        models.values()
    )
    return tuple(dict.fromkeys(config.resolve_model_tier(m) for m in ordered if m))


def family(harness: str) -> str | None:
    """Return the family a harness uses, like ``anthropic``, or ``None``."""
    return provider_family_for_harness(harness)


def check_provider(provider: str, harness: str) -> Provider:
    """Return ``provider``, or raise ``AgentError`` if ``harness`` cannot use it."""
    found = {p.id: p for p in list_providers()}.get(provider)
    if not NAME_PATTERN.fullmatch(provider):
        msg = f"bad provider name {provider!r}: use letters, digits, and dashes"
        raise AgentError(msg)
    if found is None:
        msg = (
            f"no provider {provider!r} in ~/.omnigent/config.yaml. "
            "Add it under providers: first"
        )
        raise AgentError(msg)
    wanted = family(harness)
    if wanted is None or wanted not in found.families:
        served = ", ".join(found.families)
        msg = (
            f"{harness} cannot use provider {provider!r}: it serves {served}, "
            f"and {harness} needs {wanted or 'its own login'}"
        )
        raise AgentError(msg)
    return found
