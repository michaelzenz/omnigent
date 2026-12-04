"""Each user's GlobalHub role sessions, created on the user's GlobalHub host.

A role session is a plain session row bound to the role's built-in agent. Its
runner starts with the first message, the same way a session whose runner
stopped gets a new one. When the user moves GlobalHub to another host or
workspace, the role sessions move with it and keep their ids.
"""

from __future__ import annotations

import asyncio
import uuid
import weakref
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from omnigent.agent_tasks.roles import (
    BUILTIN_ROLES,
    WATCHER_ROLE,
    BuiltinRole,
    role_definition,
    session_role,
)
from omnigent.agent_tasks.session_labels import ROLE_LABEL
from omnigent.entities import WATCHER_ROLE_KEY_PREFIX, Conversation
from omnigent.errors import ErrorCode, OmnigentError
from omnigent.server.auth import LEVEL_OWNER
from omnigent.stores.manager_store import ManagerStore
from omnigent.stores.user_settings_store import GlobalHubPlacement, UserSettingsStore
from omnigent.stores.watcher_store import WatcherStore

GLOBALHUB_PROJECT_NAME = "GlobalHub"

# Serializes ensures per user and role so concurrent callers cannot both create
# a session. Process-local, so it assumes a single server replica.
_ensure_locks: weakref.WeakValueDictionary[tuple[str | None, str], asyncio.Lock] = (
    weakref.WeakValueDictionary()
)


@dataclass(frozen=True)
class RoleSessionStores:
    """The stores GlobalHub role sessions are created with.

    :param conversation_store: Holds the role sessions.
    :param agent_store: Finds each role's built-in agent by name.
    :param user_settings_store: Holds each user's GlobalHub placement, role
        overrides, and singleton role sessions.
    :param project_store: Files role sessions into the user's GlobalHub
        project; ``None`` leaves them unfiled.
    :param permission_store: Grants the user ownership of their role sessions;
        ``None`` on servers without permissions.
    :param on_project_created: Called with the user id when a role session
        also creates the user's GlobalHub project, so that the user's open
        apps can show the project; ``None`` tells nobody.
    """

    conversation_store: Any
    agent_store: Any
    user_settings_store: UserSettingsStore
    project_store: Any | None = None
    permission_store: Any | None = None
    on_project_created: Callable[[str | None], None] | None = None


def require_globalhub_placement(
    user_settings_store: UserSettingsStore, user_id: str | None
) -> GlobalHubPlacement:
    """Return where the user's role sessions run. Blocking.

    :raises OmnigentError: ``INVALID_INPUT`` when the user has not chosen a
        GlobalHub host and workspace.
    """
    placement = user_settings_store.get_globalhub_placement(user_id=user_id)
    if placement is None:
        raise OmnigentError(
            "Choose a GlobalHub host and workspace first (PUT /v1/settings/globalhub).",
            code=ErrorCode.INVALID_INPUT,
        )
    return placement


def create_role_session(
    role: BuiltinRole,
    *,
    user_id: str | None,
    placement: GlobalHubPlacement,
    title: str,
    stores: RoleSessionStores,
    model: str | None = None,
) -> Conversation:
    """Create a session for ``role`` owned by the user. Blocking.

    :param role: The role the session serves.
    :param user_id: The owner, or ``None`` in single-user mode.
    :param placement: The host and workspace the session runs on.
    :param title: The session title, e.g. ``"Task broker"``.
    :param stores: Where the session and its metadata live.
    :param model: The session's model, e.g. a watcher's own; ``None`` uses the
        user's model for the role, else the role agent's own model.
    :returns: The new session, labeled with the role.
    :raises OmnigentError: ``INTERNAL_ERROR`` when the role's agent is missing.
    """
    agent = stores.agent_store.get_by_name(role.agent_name)
    if agent is None:
        raise OmnigentError(
            f"GlobalHub agent {role.agent_name!r} is not installed",
            code=ErrorCode.INTERNAL_ERROR,
        )
    overrides = stores.user_settings_store.get_globalhub_role_overrides(role.key, user_id=user_id)
    conversation = stores.conversation_store.create_conversation(
        agent_id=agent.id,
        title=title,
        host_id=placement.host_id,
        workspace=placement.workspace,
        project_id=ensure_globalhub_project(
            stores.project_store, user_id, on_created=stores.on_project_created
        ),
        labels={ROLE_LABEL: role.session_label},
        model_override=model or role_definition(role, overrides).model,
    )
    if stores.permission_store is not None and user_id is not None:
        stores.permission_store.ensure_user(user_id)
        stores.permission_store.grant(user_id, conversation.id, LEVEL_OWNER)
    return conversation


async def ensure_role_session(
    role: BuiltinRole, *, user_id: str | None, stores: RoleSessionStores
) -> tuple[Conversation, bool]:
    """Return the user's session for a singleton role, creating it when needed.

    A new session replaces the recorded one when that one was deleted or
    archived. A recorded session on another host or workspace moves to the
    user's GlobalHub host and workspace.

    :param role: A singleton role, e.g. the broker.
    :param user_id: The owner, or ``None`` in single-user mode.
    :param stores: Where the session and its metadata live.
    :returns: The session, and whether this call created it.
    :raises ValueError: When ``role`` is not a singleton.
    :raises OmnigentError: ``INVALID_INPUT`` without a GlobalHub placement.
    """
    if not role.singleton:
        raise ValueError(f"role {role.key!r} has a session per manager, not one per user")
    lock = _ensure_locks.setdefault((user_id, role.key), asyncio.Lock())
    async with lock:
        return await asyncio.to_thread(_ensure_role_session, role, user_id, stores)


async def ensure_watcher_session(
    watcher_id: str, *, user_id: str | None, stores: RoleSessionStores, watchers: WatcherStore
) -> tuple[Conversation, bool]:
    """Return a watcher's session, creating it when needed.

    The same rules as a singleton role's apply: a new session replaces the
    recorded one when that one was deleted or archived, and a recorded session
    on another host or workspace moves to the GlobalHub host and workspace.

    :param watcher_id: One of the user's watchers.
    :param user_id: The owner, or ``None`` in single-user mode.
    :param stores: Where the session and its metadata live.
    :param watchers: Holds the watcher, which records its session.
    :returns: The session, and whether this call created it.
    :raises OmnigentError: ``NOT_FOUND`` when the watcher is missing or someone
        else's; ``INVALID_INPUT`` without a GlobalHub placement.
    """
    key = f"{WATCHER_ROLE_KEY_PREFIX}{watcher_id}"
    lock = _ensure_locks.setdefault((user_id, key), asyncio.Lock())
    async with lock:
        return await asyncio.to_thread(
            _ensure_watcher_session, watcher_id, user_id, stores, watchers
        )


async def move_role_sessions(
    placement: GlobalHubPlacement,
    *,
    user_id: str | None,
    stores: RoleSessionStores,
    managers: ManagerStore | None,
    watchers: WatcherStore | None,
    stop_runner: Callable[[Conversation], Awaitable[object]] | None = None,
) -> list[Conversation]:
    """Move all of the user's role sessions to the GlobalHub host and workspace.

    Covers the broker, the custodian, each watcher and each manager, and clears
    each manager's own host and workspace, so that all roles run on one host.

    :param placement: The user's GlobalHub host and workspace.
    :param user_id: The owner, or ``None`` in single-user mode.
    :param stores: Where the sessions and the singleton role records live.
    :param managers: Holds the user's managers; ``None`` moves none.
    :param watchers: Holds the user's watchers; ``None`` moves none.
    :param stop_runner: Ends the runner that a session has before it moves,
        e.g. on a host that is still online; ``None`` leaves runners as they are.
    :returns: The moved sessions.
    """
    sessions = await asyncio.to_thread(
        _sessions_off_placement, placement, user_id, stores, managers, watchers
    )
    moved = []
    for session in sessions:
        if stop_runner is not None and session.runner_id is not None:
            await stop_runner(session)
        moved.append(await asyncio.to_thread(_move_session, session.id, placement, stores))
    if managers is not None:
        await asyncio.to_thread(_clear_manager_placements, managers, user_id)
    return moved


def ensure_globalhub_project(
    project_store: Any | None,
    user_id: str | None,
    *,
    on_created: Callable[[str | None], None] | None = None,
) -> str | None:
    """Return the user's GlobalHub project id, creating the project when missing.

    :param project_store: The server's project store, or ``None``.
    :param user_id: The owner, or ``None`` in single-user mode.
    :param on_created: Called with ``user_id`` when this call creates the project.
    :returns: The project id, or ``None`` when the server has no project store.
    """
    return ensure_named_project(
        project_store, user_id, GLOBALHUB_PROJECT_NAME, on_created=on_created
    )


def ensure_named_project(
    project_store: Any | None,
    user_id: str | None,
    name: str,
    *,
    on_created: Callable[[str | None], None] | None = None,
) -> str | None:
    """Return the id of the user's project named ``name``, creating the project when missing.

    :param project_store: The server's project store, or ``None``.
    :param user_id: The owner, or ``None`` in single-user mode.
    :param name: The exact project name, e.g. ``"GlobalHub"``.
    :param on_created: Called with ``user_id`` when this call creates the project.
    :returns: The project id, or ``None`` when the server has no project store.
    """
    if project_store is None:
        return None
    existing = _find_project(project_store, user_id, name)
    if existing is not None:
        return existing
    try:
        project_id = project_store.create(uuid.uuid4().hex, name, user_id).id
    except OmnigentError as exc:
        # Another request created the project first; use theirs.
        found = (
            _find_project(project_store, user_id, name)
            if exc.code == ErrorCode.ALREADY_EXISTS
            else None
        )
        if found is None:
            raise
        return found
    if on_created is not None:
        on_created(user_id)
    return project_id


def is_role_session_current(
    session: Conversation,
    *,
    user_id: str | None,
    stores: RoleSessionStores,
    managers: ManagerStore,
    watchers: WatcherStore | None = None,
) -> bool:
    """Whether ``session`` still serves its role, so messages for the role may go to it. Blocking.

    A broker or custodian session must be the user's current one for that role;
    a manager session must belong to one of the user's managers, and a watcher
    session to one of the user's watchers.
    """
    role = session_role(session.labels)
    if role is None or session.archived:
        return False
    if role is WATCHER_ROLE:
        return (
            watchers is not None
            and watchers.get_by_conversation_id(session.id, owner_user_id=user_id) is not None
        )
    if not role.singleton:
        return managers.get_by_conversation_id(session.id, owner_user_id=user_id) is not None
    current = current_role_session(role, user_id=user_id, stores=stores)
    return current is not None and current.id == session.id


def current_role_session(
    role: BuiltinRole, *, user_id: str | None, stores: RoleSessionStores
) -> Conversation | None:
    """Return the user's session for a singleton role without creating one. Blocking.

    ``None`` when the user has no GlobalHub placement, or when the recorded
    session was deleted or archived.
    """
    if stores.user_settings_store.get_globalhub_placement(user_id=user_id) is None:
        return None
    return _recorded_session(role, user_id, stores)


def _recorded_session(
    role: BuiltinRole, user_id: str | None, stores: RoleSessionStores
) -> Conversation | None:
    """Return the recorded session for a singleton role unless it was deleted or archived."""
    session_id = stores.user_settings_store.get_globalhub_role_session(role.key, user_id=user_id)
    return _live_session(session_id, stores)


def _live_session(session_id: str | None, stores: RoleSessionStores) -> Conversation | None:
    """Return the session unless it is gone or archived."""
    session = stores.conversation_store.get_conversation(session_id) if session_id else None
    return session if session is not None and not session.archived else None


def _on_placement(session: Conversation, placement: GlobalHubPlacement) -> bool:
    return (session.host_id, session.workspace) == (placement.host_id, placement.workspace)


def _placed(
    session: Conversation, placement: GlobalHubPlacement, stores: RoleSessionStores
) -> Conversation:
    """Return the session on the GlobalHub host and workspace, moving it there when needed."""
    if _on_placement(session, placement):
        return session
    return _move_session(session.id, placement, stores)


def _move_session(
    session_id: str, placement: GlobalHubPlacement, stores: RoleSessionStores
) -> Conversation:
    """Bind the session to the GlobalHub host and workspace.

    The runner binding is cleared, so the session's next message starts a runner there.
    """
    stores.conversation_store.clear_runner_id(session_id)
    return stores.conversation_store.set_host_id(
        session_id, placement.host_id, workspace=placement.workspace
    )


def _sessions_off_placement(
    placement: GlobalHubPlacement,
    user_id: str | None,
    stores: RoleSessionStores,
    managers: ManagerStore | None,
    watchers: WatcherStore | None,
) -> list[Conversation]:
    """List the user's live role sessions that are not on the GlobalHub host and workspace."""
    settings = stores.user_settings_store
    session_ids: list[str | None] = [
        settings.get_globalhub_role_session(role.key, user_id=user_id)
        for role in BUILTIN_ROLES
        if role.singleton
    ]
    if watchers is not None:
        session_ids += [
            watcher.conversation_id for watcher in watchers.list(owner_user_id=user_id)
        ]
    if managers is not None:
        session_ids += [
            manager.conversation_id for manager in managers.list(owner_user_id=user_id)
        ]
    sessions = [_live_session(session_id, stores) for session_id in dict.fromkeys(session_ids)]
    return [
        session
        for session in sessions
        if session is not None and not _on_placement(session, placement)
    ]


def _clear_manager_placements(managers: ManagerStore, user_id: str | None) -> None:
    for manager in managers.list(owner_user_id=user_id):
        if manager.host_id is not None or manager.workspace is not None:
            managers.update(manager.id, owner_user_id=user_id, host_id=None, workspace=None)


def _ensure_role_session(
    role: BuiltinRole, user_id: str | None, stores: RoleSessionStores
) -> tuple[Conversation, bool]:
    settings = stores.user_settings_store
    placement = require_globalhub_placement(settings, user_id)
    current = _recorded_session(role, user_id, stores)
    if current is not None:
        return _placed(current, placement, stores), False
    created = create_role_session(
        role, user_id=user_id, placement=placement, title=role.title, stores=stores
    )
    settings.save_globalhub_role_session(role.key, created.id, user_id=user_id)
    return created, True


def _ensure_watcher_session(
    watcher_id: str, user_id: str | None, stores: RoleSessionStores, watchers: WatcherStore
) -> tuple[Conversation, bool]:
    watcher = watchers.get(watcher_id, owner_user_id=user_id)
    if watcher is None:
        raise OmnigentError("watcher not found", code=ErrorCode.NOT_FOUND)
    placement = require_globalhub_placement(stores.user_settings_store, user_id)
    current = _live_session(watcher.conversation_id, stores)
    if current is not None:
        return _placed(current, placement, stores), False
    created = create_role_session(
        WATCHER_ROLE,
        user_id=user_id,
        placement=placement,
        title=watcher.name,
        stores=stores,
        model=watcher.model,
    )
    watchers.update(watcher.id, owner_user_id=user_id, conversation_id=created.id)
    return created, True


def _find_project(project_store: Any, user_id: str | None, name: str) -> str | None:
    return next(
        (project.id for project in project_store.list(user_id=user_id) if project.name == name),
        None,
    )
