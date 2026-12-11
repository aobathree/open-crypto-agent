import json
import stat
from typing import TYPE_CHECKING

import pytest
from open_crypto_agent.secrets_store import (
    FILE_MODE,
    SOURCE_1PASSWORD,
    SOURCE_APP,
    InOnePasswordError,
    NoSecretError,
    SecretError,
    SecretStore,
)

if TYPE_CHECKING:
    from pathlib import Path

BINANCE = {"api_key": "k3y", "api_secret": "s3cret"}


def test_save_list_get_delete(tmp_path: Path) -> None:
    store = SecretStore(tmp_path / "config" / "secrets.json")
    assert store.all() == []
    store.set("binance-main", "exchange", BINANCE, venue="binance", note="Trade")
    store.set(
        "okx-main",
        "exchange-passphrase",
        {"api_key": "a", "api_secret": "b", "passphrase": "pass-phrase"},
        venue="okx",
    )
    infos = store.all()
    assert [s.name for s in infos] == ["binance-main", "okx-main"]
    assert infos[0].kind == "exchange"
    assert infos[0].venue == "binance"
    assert infos[0].note == "Trade"
    assert infos[0].fields == ["api_key", "api_secret"]
    got = store.get("okx-main")
    assert got.values == {
        "api_key": "a",
        "api_secret": "b",
        "passphrase": "pass-phrase",
    }
    store.delete("okx-main")
    with pytest.raises(NoSecretError):
        store.get("okx-main")
    with pytest.raises(NoSecretError):
        store.delete("okx-main")


def test_wallet_address_is_optional_and_public(tmp_path: Path) -> None:
    store = SecretStore(tmp_path / "secrets.json")
    store.set("hl", "wallet", {"private_key": "0xabc123", "address": ""})
    assert store.get("hl").values == {"private_key": "0xabc123"}
    store.set("hl", "wallet", {"private_key": "0xabc123", "address": "0xpub"})
    assert store.all()[0].fields == ["private_key", "address"]
    assert store.hidden_values() == ["0xabc123"]


def test_values_are_trimmed_and_checked(tmp_path: Path) -> None:
    store = SecretStore(tmp_path / "secrets.json")
    store.set("b", "exchange", {"api_key": " k ", "api_secret": "s\n"})
    assert store.get("b").values == {"api_key": "k", "api_secret": "s"}
    with pytest.raises(SecretError, match="needs passphrase"):
        store.set("o", "exchange-passphrase", BINANCE)
    with pytest.raises(SecretError, match="no field passphrase"):
        store.set("b", "exchange", {**BINANCE, "passphrase": "x"})
    with pytest.raises(SecretError, match="unknown kind"):
        store.set("b", "other", BINANCE)


def test_file_is_only_for_the_owner(tmp_path: Path) -> None:
    store = SecretStore(tmp_path / "secrets.json")
    store.set("a", "exchange", BINANCE)
    assert stat.S_IMODE(store.path.stat().st_mode) == FILE_MODE


@pytest.mark.parametrize("name", ["", "Upper", "a b", "../x", "-a", "a" * 64])
def test_bad_names(tmp_path: Path, name: str) -> None:
    with pytest.raises(SecretError):
        SecretStore(tmp_path / "secrets.json").set(name, "exchange", BINANCE)


def test_bad_file(tmp_path: Path) -> None:
    path = tmp_path / "secrets.json"
    path.write_text("not json")
    with pytest.raises(SecretError):
        SecretStore(path).all()


def test_a_hand_edited_date_reads_as_zero(tmp_path: Path) -> None:
    path = tmp_path / "secrets.json"
    store = SecretStore(path)
    store.set("a", "exchange", {"api_key": "k", "api_secret": "s"})
    data = json.loads(path.read_text())
    data["a"]["updated_at"] = "yesterday"
    path.write_text(json.dumps(data))
    assert [s.updated_at for s in store.all()] == [0]


BINANCE_REFS = {
    "api_key": "op://Trading/Binance/api_key",
    "api_secret": "op://Trading/Binance/api_secret",
}


def test_a_secret_kept_in_1password(tmp_path: Path) -> None:
    store = SecretStore(tmp_path / "secrets.json")
    store.set("binance-main", "exchange", BINANCE_REFS, venue="binance")
    store.set("plain", "exchange", BINANCE)
    assert [(s.name, s.source) for s in store.all()] == [
        ("binance-main", SOURCE_1PASSWORD),
        ("plain", SOURCE_APP),
    ]
    # The app does not give the values to agents, nor the references.
    with pytest.raises(InOnePasswordError, match='"secrets": \\["binance-main"\\]'):
        store.get("binance-main")
    # References are not values: nothing to hide in logs or Git.
    assert sorted(store.hidden_values()) == ["k3y", "s3cret"]


def test_bot_env(tmp_path: Path) -> None:
    store = SecretStore(tmp_path / "secrets.json")
    store.set("binance-main", "exchange", BINANCE_REFS)
    store.set("plain", "exchange", BINANCE)
    assert store.bot_env(["binance-main", "plain"]) == {
        "BINANCE_MAIN_API_KEY": "op://Trading/Binance/api_key",
        "BINANCE_MAIN_API_SECRET": "op://Trading/Binance/api_secret",
        "PLAIN_API_KEY": "k3y",
        "PLAIN_API_SECRET": "s3cret",
    }
    assert store.bot_env([]) == {}
    with pytest.raises(NoSecretError):
        store.bot_env(["none"])
    store.check_names(["plain"])
    with pytest.raises(NoSecretError):
        store.check_names(["plain", "none"])


def test_references_for_all_secret_fields_or_none(tmp_path: Path) -> None:
    store = SecretStore(tmp_path / "secrets.json")
    mixed = {"api_key": "op://Trading/Binance/api_key", "api_secret": "s3cret"}
    with pytest.raises(SecretError, match="all secret fields, or for none"):
        store.set("b", "exchange", mixed)
    with pytest.raises(SecretError, match="not a 1Password secret reference"):
        store.set("b", "exchange", {"api_key": "op://x", "api_secret": "op://y"})
    # A public field may be a plain value either way.
    wallet = {"private_key": "op://Trading/Hyperliquid/private_key", "address": "0xpub"}
    store.set("hl", "wallet", wallet)
    assert store.all()[0].source == SOURCE_1PASSWORD
    store.set("hl", "wallet", {"private_key": "0xabc", "address": "op://T/H/address"})
    assert store.all()[0].source == SOURCE_APP
    assert store.get("hl").values["private_key"] == "0xabc"
