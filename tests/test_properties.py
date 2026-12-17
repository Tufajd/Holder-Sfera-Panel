"""Свойства разбора, конфигурации и форматов: Hypothesis ловит края, которых нет в примерах."""

from __future__ import annotations

import os
from dataclasses import replace
from pathlib import Path
from ipaddress import IPv4Address, IPv4Network

import pytest
from hypothesis import HealthCheck, given, settings as hyp_settings
from hypothesis import strategies as st

from core.config import ConfigError, _clean_value, settings_from_env
from core.crypto import Vault
from core.db import Database
from core.errors import ArchiveError, SendError, VaultError
from core.portability import decrypt_archive, encrypt_archive, export_kind_dir, panel_export_path
from core.targets import PHONE, USERNAME, USER_ID, Target, parse_target
from core.tdata_read import _FormatError, _find_mtp_authorization, _parse_authorization
from core.errors import TDataConversionError

PASSWORD = {"HOLDER_PASSWORD": "pw"}


BASE_DIR = Path(".")


def _build(overrides):
    return settings_from_env(BASE_DIR, environ={**PASSWORD, **overrides})


# --- core.targets -----------------------------------------------------------------------


@given(st.text(max_size=40))
@hyp_settings(max_examples=300, deadline=None)
def test_parse_target_never_crashes_and_is_idempotent(raw):
    try:
        parsed = parse_target(raw)
    except SendError:
        return
    assert isinstance(parsed, Target)
    assert parsed.kind in {USERNAME, PHONE, USER_ID}
    assert parsed.value == parsed.value.strip()
    assert parse_target(parsed.value) == parsed
    assert parse_target(f"  {raw}  ") == parsed
    if parsed.kind == USER_ID:
        assert parsed.entity == int(parsed.value)
    else:
        assert parsed.entity == parsed.value


@given(st.from_regex(r"[A-Za-z][A-Za-z0-9_]{4,31}", fullmatch=True))
@hyp_settings(max_examples=150, deadline=None)
def test_valid_username_roundtrips_through_every_spelling(name):
    expected = Target(f"@{name}", USERNAME)
    assert parse_target(name) == expected
    assert parse_target(f"@{name}") == expected
    assert parse_target(f"t.me/{name}") == expected
    assert parse_target(f"https://t.me/{name}?start=1") == expected
    assert parse_target(f"t.me/{name}/123") == expected


_DIGIT = st.integers(min_value=0, max_value=9).map(str)
_SEP = st.sampled_from(["", " ", "-", "(", ")"])


@given(
    st.lists(st.tuples(_DIGIT, _SEP), min_size=0, max_size=14),
)
@hyp_settings(max_examples=150, deadline=None)
def test_formatted_phone_strips_only_separators(pairs):
    digits = "".join(d for d, _ in pairs)
    formatted = "+" + "".join(d + sep for d, sep in pairs)
    if not digits or digits[0] == "0" or not 7 <= len(digits) <= 15:
        with pytest.raises(SendError):
            parse_target(formatted)
        return
    assert parse_target(formatted) == Target("+" + digits, PHONE)


@given(st.from_regex(r"[1-9][0-9]{0,12}", fullmatch=True))
@hyp_settings(max_examples=150, deadline=None)
def test_user_id_roundtrip(user_id):
    parsed = parse_target(user_id)
    assert parsed == Target(user_id, USER_ID)
    assert parsed.entity == int(user_id)


@given(st.from_regex(r"0[0-9]{0,12}|[1-9][0-9]{13,18}", fullmatch=True))
@hyp_settings(max_examples=100, deadline=None)
def test_bad_numeric_ids_rejected(value):
    with pytest.raises(SendError):
        parse_target(value)


# --- core.config ------------------------------------------------------------------------


@given(st.integers(min_value=1, max_value=65535))
@hyp_settings(max_examples=50, deadline=None)
def test_any_valid_port_accepted(port):
    assert _build({"HOLDER_PORT": str(port)}).port == port


@given(st.one_of(st.integers(max_value=0), st.integers(min_value=65536, max_value=10**9)))
@hyp_settings(max_examples=50, deadline=None)
def test_port_outside_range_rejected(port):
    with pytest.raises(ConfigError):
        _build({"HOLDER_PORT": str(port)})


@given(
    st.sampled_from(["127.0.0.1", "0.0.0.0", "::1", "::", "localhost"]),
    st.integers(min_value=1, max_value=65535),
    st.integers(min_value=1000, max_value=10**9),
    st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789_", min_size=1, max_size=30),
)
@hyp_settings(max_examples=60, deadline=None)
def test_aliases_fill_canonical_names(host, port, api_id, api_hash):
    settings = settings_from_env(
        BASE_DIR,
        environ={
            "HOLDER_PASSWORD": "pw",
            "HOST": host,
            "PORT": str(port),
            "TELEGRAM_API_ID": str(api_id),
            "TELEGRAM_API_HASH": api_hash,
        },
    )
    assert settings.host == host
    assert settings.port == port
    assert settings.api_id == api_id
    assert settings.api_hash == api_hash
    assert settings.api_configured is True


@given(st.integers(min_value=1, max_value=65535), st.integers(min_value=1, max_value=65535))
@hyp_settings(max_examples=40, deadline=None)
def test_canonical_names_win_over_aliases(canonical, alias):
    settings = _build({"HOLDER_PORT": str(canonical), "PORT": str(alias)})
    assert settings.port == canonical


@given(st.text(alphabet="abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789", min_size=1, max_size=60))
@hyp_settings(max_examples=60, deadline=None)
def test_arbitrary_password_and_hash_preserved(value):
    settings = _build({"HOLDER_PASSWORD": value, "TG_API_HASH": value, "TG_API_ID": "123"})
    assert settings.password == value
    assert settings.api_hash == value
    assert settings.api_configured is True
    only_hash = _build({"TG_API_HASH": value})
    assert only_hash.api_id is None and only_hash.api_hash is None
    assert only_hash.api_configured is False


@given(st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789", min_size=1, max_size=24))
@hyp_settings(max_examples=60, deadline=None)
def test_quoted_env_value_kept_verbatim(value):
    assert _clean_value(f'"{value}"') == value
    assert _clean_value(f"'{value}'") == value
    assert _clean_value(f"{value} # note") == value
    assert _clean_value(f'"{value} # not a comment"') == f"{value} # not a comment"


@given(
    st.sampled_from(["example.com", "panel.local", "holder-1.test", "sub.domain.example"]),
    st.sampled_from(["", "a", "x1", "deep.sub", "UPPER"]),
)
@hyp_settings(max_examples=80, deadline=None)
def test_wildcard_hosts_match_subdomains_only(apex, sub):
    base = _build({})
    wildcard = replace(base, allowed_hosts=(f"*.{apex}",))
    host = f"{sub}.{apex}" if sub else apex
    expected = bool(sub) and sub not in {""}
    assert wildcard.host_listed(host) is expected
    assert wildcard.host_allowed(host.upper()) is expected
    assert wildcard.host_allowed(host.title()) is expected


@given(st.text(max_size=30))
@hyp_settings(max_examples=80, deadline=None)
def test_external_without_allowlist_accepts_any_host(host):
    base = _build({"ACCESS_MODE": "external"})
    assert base.allowed_hosts == ()
    assert base.host_allowed(host) is True


@given(
    st.integers(min_value=0, max_value=2**32 - 1),
    st.integers(min_value=8, max_value=32),
)
@hyp_settings(max_examples=80, deadline=None)
def test_trusted_proxy_cidr_membership(raw_addr, prefix):
    address = IPv4Address(raw_addr)
    network = IPv4Network((raw_addr, prefix), strict=False)
    settings = replace(_build({}), trusted_proxies=(str(network),))
    assert settings.is_trusted_proxy(str(address)) is (address in network)
    # Соседний адрес за пределами сети не должен доверяться (кроме /32, где соседа нет).
    outside = IPv4Address((raw_addr + 1) % 2**32)
    if outside not in network:
        assert settings.is_trusted_proxy(str(outside)) is False


@given(st.text(alphabet="ghijklmnopqrstuvwxyz/: ", max_size=40))
@hyp_settings(max_examples=80, deadline=None)
def test_trusted_proxy_rejects_non_addresses(value):
    settings = replace(_build({}), trusted_proxies=("127.0.0.1", "10.0.0.0/8"))
    assert settings.is_trusted_proxy(value) is False


# --- core.crypto и core.portability -----------------------------------------------------


@given(st.binary(max_size=256), st.text(max_size=40))
@hyp_settings(max_examples=100, deadline=None)
def test_vault_roundtrip_and_tamper_detection(plaintext, aad):
    vault = Vault(os.urandom(32))
    blob = vault.encrypt(plaintext, aad)
    assert vault.decrypt(blob, aad) == plaintext
    with pytest.raises(VaultError):
        vault.decrypt(blob, aad + "!")
    if blob:
        for index in {0, len(blob) // 2, len(blob) - 1}:
            broken = bytearray(blob)
            broken[index] ^= 0x01
            with pytest.raises(VaultError):
                vault.decrypt(bytes(broken), aad)


@given(st.binary(max_size=400))
@hyp_settings(max_examples=150, deadline=None)
def test_decrypt_archive_rejects_arbitrary_bytes(blob):
    vault = Vault(os.urandom(32))
    with pytest.raises(ArchiveError):
        decrypt_archive(vault, blob)


@given(st.binary(max_size=300))
@hyp_settings(max_examples=80, deadline=None)
def test_archive_roundtrip(payload):
    vault = Vault(os.urandom(32))
    blob = encrypt_archive(vault, payload)
    assert blob.startswith(b"HLDR")
    assert decrypt_archive(vault, blob) == payload


@given(st.binary(max_size=512))
@hyp_settings(max_examples=200, deadline=None)
def test_tdata_authorization_parser_never_crashes(raw):
    try:
        _parse_authorization(raw)
    except (TDataConversionError, _FormatError):
        pass
    result = _find_mtp_authorization(raw)
    if result is not None:
        user_id, dc_id, key = result
        assert user_id is not None and dc_id is not None
        assert len(key) == 256


@given(st.text(max_size=60))
@hyp_settings(max_examples=120, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
def test_panel_export_path_never_escapes_panel_dir(tmp_path, name):
    database = Database(tmp_path / "holder.db")
    database.migrate()
    try:
        path = panel_export_path(database, name)
    finally:
        database.close()
    if path is None:
        return
    assert path.parent == export_kind_dir(database, "panel")
    assert path.name == name
    assert "/" not in name and "\\" not in name and name not in {"", ".", ".."}
