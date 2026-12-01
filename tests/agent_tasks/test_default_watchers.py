"""Tests for the watchers that a new GlobalHub user starts with."""

from __future__ import annotations

import uuid

import pytest

from omnigent.agent_tasks.default_watchers import (
    DEFAULT_WATCHERS,
    FALLBACK_WATCHER_DESCRIPTION,
    FALLBACK_WATCHER_NAME,
    DefaultWatcher,
    custom_watcher_manual,
    ensure_fallback_watcher,
    watcher_manual,
)
from omnigent.agent_tasks.role_schedules import DEFAULT_WATCHER_RRULE, require_role_schedule
from omnigent.agent_tasks.roles import WATCHER_ROLE
from omnigent.db.enum_codecs import WATCHER_PRESET
from omnigent.entities import Watcher
from omnigent.stores.role_schedule_store.sqlalchemy_store import SqlAlchemyRoleScheduleStore
from omnigent.stores.watcher_store.sqlalchemy_store import SqlAlchemyWatcherStore

ALICE = "alice@example.com"
BOB = "bob@example.com"
NOW = 1_800_000_000


@pytest.mark.parametrize("default", DEFAULT_WATCHERS, ids=lambda default: default.name)
def test_a_default_watcher_runs_the_template_with_its_own_watch_section(
    default: DefaultWatcher,
) -> None:
    template = WATCHER_ROLE.manual().rstrip()

    watch_section = default.manual().removeprefix(f"{template}\n\n")

    assert "## What to watch" not in template
    assert watch_section.startswith("## What to watch\n\n")
    assert "If you do not have access to the" in watch_section
    require_role_schedule(default.rrule, "UTC")


def test_each_default_watcher_preset_has_a_stored_code() -> None:
    assert {default.preset for default in DEFAULT_WATCHERS} == set(WATCHER_PRESET)


def test_each_owner_gets_one_scheduled_fallback_watcher(db_uri: str) -> None:
    watchers = SqlAlchemyWatcherStore(db_uri)
    schedules = SqlAlchemyRoleScheduleStore(db_uri)

    def ensure(owner: str | None) -> Watcher:
        return ensure_fallback_watcher(watchers, schedules, owner_user_id=owner, now=NOW)

    first = ensure(ALICE)
    again = ensure(ALICE)
    bobs, single_user = ensure(BOB), ensure(None)

    assert (first.name, first.description, first.instruction, first.preset, first.builtin) == (
        FALLBACK_WATCHER_NAME,
        FALLBACK_WATCHER_DESCRIPTION,
        None,
        None,
        True,
    )
    assert again == first
    assert len({first.id, bobs.id, single_user.id}) == 3
    assert [watcher.id for watcher in watchers.list(owner_user_id=ALICE)] == [first.id]
    schedule = schedules.get(first.role_key, owner_user_id=ALICE)
    assert schedule is not None
    assert (schedule.rrule, schedule.timezone, schedule.enabled) == (
        DEFAULT_WATCHER_RRULE,
        "UTC",
        True,
    )


def test_a_racing_call_returns_the_fallback_watcher_that_the_first_call_created(
    db_uri: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    watchers = SqlAlchemyWatcherStore(db_uri)
    schedules = SqlAlchemyRoleScheduleStore(db_uri)
    created = ensure_fallback_watcher(watchers, schedules, owner_user_id=ALICE, now=NOW)
    read_builtin = watchers.get_builtin
    stale_reads: list[Watcher | None] = [None]

    def racing_get_builtin(*, owner_user_id: str | None) -> Watcher | None:
        return stale_reads.pop() if stale_reads else read_builtin(owner_user_id=owner_user_id)

    monkeypatch.setattr(watchers, "get_builtin", racing_get_builtin)

    raced = ensure_fallback_watcher(watchers, schedules, owner_user_id=ALICE, now=NOW + 60)

    assert raced == created
    assert [watcher.id for watcher in watchers.list(owner_user_id=ALICE)] == [created.id]


def test_a_watcher_runs_the_watch_section_of_its_kind() -> None:
    def watcher(*, builtin: bool = False, preset: str | None = None) -> Watcher:
        return Watcher(
            id=uuid.uuid4().hex,
            owner_user_id=ALICE,
            name="Watcher",
            description="",
            created_at=NOW,
            updated_at=NOW,
            builtin=builtin,
            preset=preset,
        )

    head = f"{WATCHER_ROLE.manual().rstrip()}\n\n## What to watch\n\n"
    fallback = watcher_manual(watcher(builtin=True))
    custom = watcher_manual(watcher())

    assert fallback.startswith(f"{head}You are the built-in fallback watcher.")
    assert "[Followed sources]" in fallback
    for default in DEFAULT_WATCHERS:
        assert watcher_manual(watcher(preset=default.preset)) == default.manual()
    assert custom == custom_watcher_manual()
    assert custom.startswith(f"{head}Check what the user instruction below names")
