"""Tests for per-user settings the server applies on a user's behalf."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from sqlalchemy import column, insert, table

from omnigent.agent_tasks.roles import BROKER_ROLE_KEY, MANAGER_ROLE_KEY
from omnigent.db.db_models import workspace_scope
from omnigent.db.utils import get_or_create_engine
from omnigent.server.server_config import (
    GLOBALHUB_HOST_ID_MAX_CHARS,
    GLOBALHUB_ROLE_DESCRIPTION_MAX_CHARS,
    GLOBALHUB_ROLE_INSTRUCTION_MAX_CHARS,
    GLOBALHUB_ROLE_MODEL_MAX_CHARS,
    GLOBALHUB_WORKSPACE_MAX_CHARS,
    SESSION_TITLE_INSTRUCTIONS_MAX_CHARS,
)
from omnigent.stores.user_settings_store import (
    GLOBALHUB_PLACEMENT_PREFERENCE_KEY,
    GLOBALHUB_ROLE_PREFERENCE_PREFIX,
    SESSION_TITLE_INSTRUCTIONS_PREFERENCE_KEY,
    GlobalHubPlacement,
    UserSettingsStore,
    open_user_settings_store,
    session_owner_title_instructions,
)

ALICE = "alice@example.com"
BOB = "bob@example.com"
PLACEMENT = GlobalHubPlacement(host_id="host_alice", workspace="/Users/alice/globalhub")


@pytest.fixture()
def store(db_uri: str) -> UserSettingsStore:
    return UserSettingsStore(db_uri)


def _write_raw_value(
    db_uri: str,
    user_id: str,
    value: bytes,
    *,
    key: str = SESSION_TITLE_INSTRUCTIONS_PREFERENCE_KEY,
) -> None:
    with get_or_create_engine(db_uri).begin() as connection:
        # Untyped columns skip the value codec while letting each dialect quote ``key``.
        raw_preferences = table(
            "preferences",
            column("workspace_id"),
            column("user_id"),
            column("key"),
            column("value"),
        )
        connection.execute(
            insert(raw_preferences).values(
                workspace_id=0,
                user_id=user_id,
                key=key,
                value=value,
            )
        )


def test_save_round_trips_stripped_instructions(store: UserSettingsStore) -> None:
    saved = store.save_session_title_instructions("  Start with an emoji.  ", user_id=ALICE)

    assert saved == "Start with an emoji."
    assert store.get_session_title_instructions(user_id=ALICE) == "Start with an emoji."


def test_save_replaces_previous_instructions(store: UserSettingsStore) -> None:
    store.save_session_title_instructions("First rule.", user_id=ALICE)
    store.save_session_title_instructions("Second rule.", user_id=ALICE)

    assert store.get_session_title_instructions(user_id=ALICE) == "Second rule."


@pytest.mark.parametrize("cleared", [None, "", "   \n"])
def test_blank_save_clears_instructions(store: UserSettingsStore, cleared: str | None) -> None:
    store.save_session_title_instructions("Start with an emoji.", user_id=ALICE)

    assert store.save_session_title_instructions(cleared, user_id=ALICE) is None
    assert store.get_session_title_instructions(user_id=ALICE) is None


def test_instructions_are_isolated_per_user(store: UserSettingsStore) -> None:
    store.save_session_title_instructions("Alice rule.", user_id=ALICE)
    store.save_session_title_instructions("Local rule.", user_id=None)

    assert store.get_session_title_instructions(user_id=ALICE) == "Alice rule."
    assert store.get_session_title_instructions(user_id=BOB) is None
    assert store.get_session_title_instructions(user_id=None) == "Local rule."


def test_instructions_are_isolated_per_workspace(store: UserSettingsStore) -> None:
    with workspace_scope(101):
        store.save_session_title_instructions("Workspace one rule.", user_id=ALICE)
    with workspace_scope(102):
        assert store.get_session_title_instructions(user_id=ALICE) is None
        store.save_session_title_instructions("Workspace two rule.", user_id=ALICE)
    with workspace_scope(101):
        assert store.get_session_title_instructions(user_id=ALICE) == "Workspace one rule."
    with workspace_scope(102):
        store.save_session_title_instructions(None, user_id=ALICE)
        assert store.get_session_title_instructions(user_id=ALICE) is None
    with workspace_scope(101):
        assert store.get_session_title_instructions(user_id=ALICE) == "Workspace one rule."


@pytest.mark.parametrize(
    "character",
    [pytest.param("x", id="ascii"), pytest.param("\N{ROCKET}", id="four-byte")],
)
def test_save_accepts_limit_and_rejects_longer(store: UserSettingsStore, character: str) -> None:
    at_limit = character * SESSION_TITLE_INSTRUCTIONS_MAX_CHARS
    assert store.save_session_title_instructions(at_limit, user_id=ALICE) == at_limit
    assert store.get_session_title_instructions(user_id=ALICE) == at_limit

    with pytest.raises(ValueError, match="exceed 4000 characters"):
        store.save_session_title_instructions(at_limit + character, user_id=ALICE)
    assert store.get_session_title_instructions(user_id=ALICE) == at_limit


@pytest.mark.parametrize(
    "stored",
    [
        pytest.param(b"\x00\x07unknown codec", id="unknown-codec"),
        pytest.param(b"\x00\x01not a zstd frame", id="corrupt-zstd"),
        pytest.param(b"\xff\xfe not utf-8", id="invalid-utf8"),
        pytest.param(b"x" * (SESSION_TITLE_INSTRUCTIONS_MAX_CHARS + 1), id="over-limit"),
        pytest.param(b"   ", id="blank"),
    ],
)
def test_invalid_stored_value_falls_back_to_default(
    store: UserSettingsStore, db_uri: str, stored: bytes
) -> None:
    _write_raw_value(db_uri, ALICE, stored)

    assert store.get_session_title_instructions(user_id=ALICE) is None


def test_globalhub_placement_round_trips_and_clears(store: UserSettingsStore) -> None:
    assert store.get_globalhub_placement(user_id=ALICE) is None

    store.save_globalhub_placement(PLACEMENT, user_id=ALICE)

    assert store.get_globalhub_placement(user_id=ALICE) == PLACEMENT
    assert store.get_globalhub_placement(user_id=BOB) is None
    assert store.get_session_title_instructions(user_id=ALICE) is None

    store.save_globalhub_placement(None, user_id=ALICE)

    assert store.get_globalhub_placement(user_id=ALICE) is None


@pytest.mark.parametrize(
    "stored",
    [
        pytest.param(b"\x00\x01not a zstd frame", id="corrupt-zstd"),
        pytest.param(b"not json", id="not-json"),
        pytest.param(b'["host_alice", "/Users/alice"]', id="not-object"),
        pytest.param(b'{"host_id": "host_alice"}', id="missing-workspace"),
        pytest.param(b'{"host_id": 7, "workspace": "/Users/alice"}', id="non-string-host"),
    ],
)
def test_invalid_stored_globalhub_placement_is_ignored(
    store: UserSettingsStore, db_uri: str, stored: bytes
) -> None:
    _write_raw_value(db_uri, ALICE, stored, key=GLOBALHUB_PLACEMENT_PREFERENCE_KEY)

    assert store.get_globalhub_placement(user_id=ALICE) is None


def test_globalhub_role_overrides_are_kept_per_user_and_role(store: UserSettingsStore) -> None:
    overrides = {"instruction": "Alice instruction.", "model": "example-model"}

    store.save_globalhub_role_overrides(MANAGER_ROLE_KEY, overrides, user_id=ALICE)

    assert store.get_globalhub_role_overrides(MANAGER_ROLE_KEY, user_id=ALICE) == overrides
    assert store.get_globalhub_role_overrides(MANAGER_ROLE_KEY, user_id=BOB) == {}
    assert store.get_globalhub_role_overrides(BROKER_ROLE_KEY, user_id=ALICE) == {}

    store.save_globalhub_role_overrides(MANAGER_ROLE_KEY, {}, user_id=ALICE)

    assert store.get_globalhub_role_overrides(MANAGER_ROLE_KEY, user_id=ALICE) == {}


def test_globalhub_settings_at_their_limits_read_back_as_emoji(store: UserSettingsStore) -> None:
    emoji = "\N{ROCKET}"
    overrides = {
        "description": emoji * GLOBALHUB_ROLE_DESCRIPTION_MAX_CHARS,
        "model": emoji * GLOBALHUB_ROLE_MODEL_MAX_CHARS,
        "instruction": emoji * GLOBALHUB_ROLE_INSTRUCTION_MAX_CHARS,
    }
    placement = GlobalHubPlacement(
        host_id=emoji * GLOBALHUB_HOST_ID_MAX_CHARS,
        workspace="/" + emoji * (GLOBALHUB_WORKSPACE_MAX_CHARS - 1),
    )

    store.save_globalhub_role_overrides(MANAGER_ROLE_KEY, overrides, user_id=ALICE)
    store.save_globalhub_placement(placement, user_id=ALICE)

    assert store.get_globalhub_role_overrides(MANAGER_ROLE_KEY, user_id=ALICE) == overrides
    assert store.get_globalhub_placement(user_id=ALICE) == placement


@pytest.mark.parametrize(
    "stored",
    [
        pytest.param(b"not json", id="not-json"),
        pytest.param(b'["instruction"]', id="not-object"),
        pytest.param(b'{"instruction": 7}', id="non-string-value"),
    ],
)
def test_invalid_stored_role_overrides_are_ignored(
    store: UserSettingsStore, db_uri: str, stored: bytes
) -> None:
    key = GLOBALHUB_ROLE_PREFERENCE_PREFIX + MANAGER_ROLE_KEY
    _write_raw_value(db_uri, ALICE, stored, key=key)

    assert store.get_globalhub_role_overrides(MANAGER_ROLE_KEY, user_id=ALICE) == {}


def test_open_store_requires_sql_storage(db_uri: str) -> None:
    assert open_user_settings_store(object()) is None
    first = open_user_settings_store(SimpleNamespace(storage_location=db_uri))
    assert first is not None
    assert open_user_settings_store(SimpleNamespace(storage_location=db_uri)) is first


def test_owner_resolver_reads_session_owner(store: UserSettingsStore) -> None:
    store.save_session_title_instructions("Alice rule.", user_id=ALICE)
    owners = {"conv_alice": ALICE, "conv_bob": BOB}
    calls: list[tuple[str, bool]] = []

    def get_session_owner(session_id: str, *, owner_only: bool = False) -> str | None:
        calls.append((session_id, owner_only))
        return owners.get(session_id)

    resolve = session_owner_title_instructions(
        store, SimpleNamespace(get_session_owner=get_session_owner), single_user=False
    )

    assert resolve("conv_alice") == "Alice rule."
    assert resolve("conv_bob") is None
    assert resolve("conv_unowned") is None
    assert calls == [("conv_alice", True), ("conv_bob", True), ("conv_unowned", True)]


def test_single_user_resolver_reads_local_user(store: UserSettingsStore) -> None:
    store.save_session_title_instructions("Local rule.", user_id=None)

    def unexpected_owner_lookup(*_args: object, **_kwargs: object) -> str:
        raise AssertionError("single-user mode has one owner")

    resolve = session_owner_title_instructions(
        store, SimpleNamespace(get_session_owner=unexpected_owner_lookup), single_user=True
    )

    assert resolve("conv_any") == "Local rule."
