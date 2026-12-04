"""Tests for each user's GlobalHub role sessions."""

from __future__ import annotations

import asyncio
import dataclasses
import uuid

import pytest

from omnigent.agent_tasks.role_sessions import (
    GLOBALHUB_PROJECT_NAME,
    RoleSessionStores,
    create_role_session,
    ensure_globalhub_project,
    ensure_role_session,
    ensure_watcher_session,
    is_role_session_current,
    move_role_sessions,
)
from omnigent.agent_tasks.roles import (
    BROKER_ROLE_KEY,
    CUSTODIAN_ROLE_KEY,
    MANAGER_ROLE_KEY,
    BuiltinRole,
    builtin_role,
)
from omnigent.agent_tasks.session_labels import BROKER_ROLE_VALUE, ROLE_LABEL, WATCHER_ROLE_VALUE
from omnigent.entities import Conversation
from omnigent.errors import ErrorCode, OmnigentError
from omnigent.stores.agent_store.sqlalchemy_store import SqlAlchemyAgentStore
from omnigent.stores.conversation_store.sqlalchemy_store import SqlAlchemyConversationStore
from omnigent.stores.manager_store.sqlalchemy_store import SqlAlchemyManagerStore
from omnigent.stores.permission_store.sqlalchemy_store import SqlAlchemyPermissionStore
from omnigent.stores.project_store.sqlalchemy_store import SqlAlchemyProjectStore
from omnigent.stores.user_settings_store import GlobalHubPlacement, UserSettingsStore
from omnigent.stores.watcher_store.sqlalchemy_store import SqlAlchemyWatcherStore

ALICE = "alice@example.com"
PLACEMENT = GlobalHubPlacement(
    host_id="0f1e2d3c4b5a69788796a5b4c3d2e1f0", workspace="/Users/alice/globalhub"
)
MOVED = GlobalHubPlacement(host_id="9e8d7c6b5a4f30211203f4a5b6c7d8e9", workspace="/home/alice/hub")


@pytest.fixture()
def stores(db_uri: str) -> RoleSessionStores:
    agent_store = SqlAlchemyAgentStore(db_uri)
    for name in ("onih-pmv2", "onih-custodian", "onih-watcher"):
        agent_store.create(uuid.uuid4().hex, name, f"bundles/{name}.tar.gz")
    return RoleSessionStores(
        conversation_store=SqlAlchemyConversationStore(db_uri),
        agent_store=agent_store,
        user_settings_store=UserSettingsStore(db_uri),
        project_store=SqlAlchemyProjectStore(db_uri),
        permission_store=SqlAlchemyPermissionStore(db_uri),
    )


def _broker() -> BuiltinRole:
    role = builtin_role(BROKER_ROLE_KEY)
    assert role is not None
    return role


def _custodian() -> BuiltinRole:
    role = builtin_role(CUSTODIAN_ROLE_KEY)
    assert role is not None
    return role


async def test_ensure_creates_one_owned_session_per_user_and_role(
    stores: RoleSessionStores,
) -> None:
    settings = stores.user_settings_store
    settings.save_globalhub_placement(PLACEMENT, user_id=ALICE)
    settings.save_globalhub_role_overrides(
        BROKER_ROLE_KEY, {"model": "example-model"}, user_id=ALICE
    )

    first, second = await asyncio.gather(
        ensure_role_session(_broker(), user_id=ALICE, stores=stores),
        ensure_role_session(_broker(), user_id=ALICE, stores=stores),
    )

    (session, _), (same_session, _) = first, second
    assert same_session.id == session.id
    assert sorted([first[1], second[1]]) == [False, True]
    assert (session.host_id, session.workspace, session.title) == (
        PLACEMENT.host_id,
        PLACEMENT.workspace,
        "Task broker",
    )
    assert session.labels[ROLE_LABEL] == BROKER_ROLE_VALUE
    assert session.model_override == "example-model"
    broker_agent = stores.agent_store.get_by_name("onih-pmv2")
    assert broker_agent is not None and session.agent_id == broker_agent.id
    assert session.project_id == ensure_globalhub_project(stores.project_store, ALICE)
    assert stores.conversation_store.get_session_owner(session.id, owner_only=True) == ALICE


@pytest.mark.parametrize("change", ["deleted", "archived"])
async def test_ensure_replaces_a_session_the_user_can_no_longer_use(
    stores: RoleSessionStores, change: str
) -> None:
    settings = stores.user_settings_store
    settings.save_globalhub_placement(PLACEMENT, user_id=ALICE)
    old, _ = await ensure_role_session(_broker(), user_id=ALICE, stores=stores)
    if change == "deleted":
        await stores.conversation_store.delete_conversation(old.id)
    else:
        stores.conversation_store.update_conversation(old.id, archived=True)

    new, created = await ensure_role_session(_broker(), user_id=ALICE, stores=stores)

    assert created is True
    assert new.id != old.id
    assert settings.get_globalhub_role_session(BROKER_ROLE_KEY, user_id=ALICE) == new.id
    assert new.workspace == PLACEMENT.workspace


async def test_ensure_moves_the_recorded_session_when_globalhub_moves(
    stores: RoleSessionStores, db_uri: str
) -> None:
    settings = stores.user_settings_store
    watchers = SqlAlchemyWatcherStore(db_uri)
    watcher = watchers.create(uuid.uuid4().hex, owner_user_id=ALICE, name="PR watcher")
    settings.save_globalhub_placement(PLACEMENT, user_id=ALICE)
    broker, _ = await ensure_role_session(_broker(), user_id=ALICE, stores=stores)
    watcher_session, _ = await ensure_watcher_session(
        watcher.id, user_id=ALICE, stores=stores, watchers=watchers
    )
    stores.conversation_store.set_runner_id(broker.id, "runner-on-old-host")
    settings.save_globalhub_placement(MOVED, user_id=ALICE)

    moved_broker, broker_created = await ensure_role_session(
        _broker(), user_id=ALICE, stores=stores
    )
    moved_watcher, watcher_created = await ensure_watcher_session(
        watcher.id, user_id=ALICE, stores=stores, watchers=watchers
    )

    assert (broker_created, watcher_created) == (False, False)
    assert (moved_broker.id, moved_watcher.id) == (broker.id, watcher_session.id)
    for session in (moved_broker, moved_watcher):
        assert (session.host_id, session.workspace, session.runner_id) == (
            MOVED.host_id,
            MOVED.workspace,
            None,
        )
    assert settings.get_globalhub_role_session(BROKER_ROLE_KEY, user_id=ALICE) == broker.id


async def test_moving_globalhub_takes_every_role_session_along(
    stores: RoleSessionStores, db_uri: str
) -> None:
    settings = stores.user_settings_store
    managers = SqlAlchemyManagerStore(db_uri)
    watchers = SqlAlchemyWatcherStore(db_uri)
    watcher = watchers.create(uuid.uuid4().hex, owner_user_id=ALICE, name="PR watcher")
    settings.save_globalhub_placement(PLACEMENT, user_id=ALICE)
    broker, _ = await ensure_role_session(_broker(), user_id=ALICE, stores=stores)
    custodian, _ = await ensure_role_session(_custodian(), user_id=ALICE, stores=stores)
    watcher_session, _ = await ensure_watcher_session(
        watcher.id, user_id=ALICE, stores=stores, watchers=watchers
    )
    manager_role = builtin_role(MANAGER_ROLE_KEY)
    assert manager_role is not None
    pinned_host = GlobalHubPlacement(
        host_id="a1b2c3d4e5f60718293a4b5c6d7e8f90", workspace="/home/alice"
    )
    manager_session, archived_session = [
        create_role_session(
            manager_role, user_id=ALICE, placement=placement, title=title, stores=stores
        )
        for placement, title in ((pinned_host, "Storage"), (PLACEMENT, "Former manager"))
    ]
    manager = managers.create(
        uuid.uuid4().hex,
        owner_user_id=ALICE,
        title="Storage",
        conversation_id=manager_session.id,
        host_id=pinned_host.host_id,
        workspace=pinned_host.workspace,
    )
    managers.create(
        uuid.uuid4().hex,
        owner_user_id=ALICE,
        title="Former manager",
        conversation_id=archived_session.id,
    )
    stores.conversation_store.update_conversation(archived_session.id, archived=True)
    for session in (broker, manager_session):
        stores.conversation_store.set_runner_id(session.id, f"runner-{session.id}")
    settings.save_globalhub_placement(MOVED, user_id=ALICE)
    stopped: list[tuple[str, str | None, str | None]] = []

    async def stop_runner(session: Conversation) -> None:
        stopped.append((session.id, session.host_id, session.runner_id))

    moved = await move_role_sessions(
        MOVED,
        user_id=ALICE,
        stores=stores,
        managers=managers,
        watchers=watchers,
        stop_runner=stop_runner,
    )
    again = await move_role_sessions(
        MOVED, user_id=ALICE, stores=stores, managers=managers, watchers=watchers
    )

    moved_ids = {broker.id, custodian.id, watcher_session.id, manager_session.id}
    assert {session.id for session in moved} == moved_ids
    for session_id in moved_ids:
        session = stores.conversation_store.get_conversation(session_id)
        assert session is not None
        assert (session.host_id, session.workspace, session.runner_id) == (
            MOVED.host_id,
            MOVED.workspace,
            None,
        )
    assert sorted(stopped) == sorted(
        [
            (broker.id, PLACEMENT.host_id, f"runner-{broker.id}"),
            (manager_session.id, pinned_host.host_id, f"runner-{manager_session.id}"),
        ]
    )
    unpinned = managers.get(manager.id, owner_user_id=ALICE)
    assert unpinned is not None and (unpinned.host_id, unpinned.workspace) == (None, None)
    left = stores.conversation_store.get_conversation(archived_session.id)
    assert left is not None and left.workspace == PLACEMENT.workspace
    assert again == []


async def test_only_a_roles_current_session_takes_its_messages(
    stores: RoleSessionStores, db_uri: str
) -> None:
    settings = stores.user_settings_store
    settings.save_globalhub_placement(PLACEMENT, user_id=ALICE)
    broker, _ = await ensure_role_session(_broker(), user_id=ALICE, stores=stores)
    manager_role = builtin_role(MANAGER_ROLE_KEY)
    assert manager_role is not None
    owned, unowned = [
        create_role_session(
            manager_role, user_id=ALICE, placement=PLACEMENT, title=title, stores=stores
        )
        for title in ("Storage", "Former manager")
    ]
    managers = SqlAlchemyManagerStore(db_uri)
    managers.create(
        uuid.uuid4().hex, owner_user_id=ALICE, title="Storage", conversation_id=owned.id
    )
    plain = stores.conversation_store.create_conversation(title="Fix S3 retries")

    def current(session_id: str, user_id: str | None = ALICE) -> bool:
        session = stores.conversation_store.get_conversation(session_id)
        assert session is not None
        return is_role_session_current(session, user_id=user_id, stores=stores, managers=managers)

    before = [current(session.id) for session in (broker, owned, unowned, plain)]
    for_bob = current(broker.id, user_id="bob@example.com")
    stores.conversation_store.update_conversation(owned.id, archived=True)
    settings.save_globalhub_placement(MOVED, user_id=ALICE)

    assert before == [True, True, False, False]
    assert for_bob is False
    assert (current(broker.id), current(owned.id)) == (True, False)


async def test_a_watcher_gets_its_own_session_until_it_is_archived(
    stores: RoleSessionStores, db_uri: str
) -> None:
    watchers = SqlAlchemyWatcherStore(db_uri)
    watcher = watchers.create(
        uuid.uuid4().hex, owner_user_id=ALICE, name="PR watcher", model="example-model"
    )
    stores.user_settings_store.save_globalhub_placement(PLACEMENT, user_id=ALICE)

    first, second = await asyncio.gather(
        ensure_watcher_session(watcher.id, user_id=ALICE, stores=stores, watchers=watchers),
        ensure_watcher_session(watcher.id, user_id=ALICE, stores=stores, watchers=watchers),
    )
    (session, _), (same_session, _) = first, second
    stores.conversation_store.update_conversation(session.id, archived=True)
    replaced, created = await ensure_watcher_session(
        watcher.id, user_id=ALICE, stores=stores, watchers=watchers
    )
    with pytest.raises(OmnigentError) as missing:
        await ensure_watcher_session(
            watcher.id, user_id="bob@example.com", stores=stores, watchers=watchers
        )

    assert same_session.id == session.id
    assert sorted([first[1], second[1]]) == [False, True]
    assert (session.title, session.labels[ROLE_LABEL], session.model_override) == (
        "PR watcher",
        WATCHER_ROLE_VALUE,
        "example-model",
    )
    assert created is True and replaced.id != session.id
    recorded = watchers.get(watcher.id, owner_user_id=ALICE)
    assert recorded is not None and recorded.conversation_id == replaced.id
    assert missing.value.code == ErrorCode.NOT_FOUND


async def test_only_a_watchers_current_session_takes_its_runs(
    stores: RoleSessionStores, db_uri: str
) -> None:
    watchers = SqlAlchemyWatcherStore(db_uri)
    managers = SqlAlchemyManagerStore(db_uri)
    watcher = watchers.create(uuid.uuid4().hex, owner_user_id=ALICE, name="PR watcher")
    stores.user_settings_store.save_globalhub_placement(PLACEMENT, user_id=ALICE)
    session, _ = await ensure_watcher_session(
        watcher.id, user_id=ALICE, stores=stores, watchers=watchers
    )

    def current(store: SqlAlchemyWatcherStore | None) -> bool:
        loaded = stores.conversation_store.get_conversation(session.id)
        assert loaded is not None
        return is_role_session_current(
            loaded, user_id=ALICE, stores=stores, managers=managers, watchers=store
        )

    before, without_store = current(watchers), current(None)
    watchers.delete(watcher.id, owner_user_id=ALICE)

    assert (before, without_store, current(watchers)) == (True, False, False)


async def test_ensure_requires_a_placement_and_a_singleton_role(
    stores: RoleSessionStores,
) -> None:
    with pytest.raises(OmnigentError) as unplaced:
        await ensure_role_session(_broker(), user_id=ALICE, stores=stores)
    manager = builtin_role(MANAGER_ROLE_KEY)
    assert manager is not None
    with pytest.raises(ValueError, match="not one per user"):
        await ensure_role_session(manager, user_id=ALICE, stores=stores)

    assert unplaced.value.code == ErrorCode.INVALID_INPUT
    assert (
        stores.user_settings_store.get_globalhub_role_session(BROKER_ROLE_KEY, user_id=ALICE)
        is None
    )


def test_globalhub_project_is_created_once_per_user(stores: RoleSessionStores) -> None:
    project_id = ensure_globalhub_project(stores.project_store, ALICE)

    assert ensure_globalhub_project(stores.project_store, ALICE) == project_id
    assert ensure_globalhub_project(stores.project_store, "bob@example.com") != project_id
    assert [project.name for project in stores.project_store.list(user_id=ALICE)] == [
        GLOBALHUB_PROJECT_NAME
    ]
    assert ensure_globalhub_project(None, ALICE) is None


def test_the_first_role_session_announces_the_new_globalhub_project(
    stores: RoleSessionStores,
) -> None:
    """Open apps learn about the project, so they can show the session inside it."""
    announced: list[str | None] = []
    announcing = dataclasses.replace(stores, on_project_created=announced.append)
    manager = builtin_role(MANAGER_ROLE_KEY)
    assert manager is not None

    first = create_role_session(
        manager, user_id=ALICE, placement=PLACEMENT, title="First", stores=announcing
    )
    second = create_role_session(
        manager, user_id=ALICE, placement=PLACEMENT, title="Second", stores=announcing
    )

    assert announced == [ALICE]
    assert first.project_id == second.project_id
    assert first.project_id == ensure_globalhub_project(stores.project_store, ALICE)
