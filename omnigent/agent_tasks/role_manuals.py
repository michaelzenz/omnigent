"""Per-turn instructions and context for GlobalHub role sessions.

The server attaches a role session's manual and its owner's instruction to
every turn as per-request instructions, and a manager's task roster as turn
context, so none of them is stored in the session's history.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

from omnigent.agent_tasks.board_stores import BoardStores, open_board_stores
from omnigent.agent_tasks.default_watchers import watcher_manual
from omnigent.agent_tasks.roles import (
    MANAGER_ROLE_KEY,
    WATCHER_ROLE,
    BuiltinRole,
    role_definition,
)
from omnigent.entities import LIVE_TASK_STATES, MANAGER_TASK_CAPACITY, Manager, Task
from omnigent.stores.user_settings_store import open_user_settings_store

_MANAGER_IDS = "Your session id is {session_id}. Your manager id is {manager_id}."
_WATCHER_IDS = "You are the watcher {name!r}. Your watcher id is {watcher_id}."
_USER_INSTRUCTION = (
    "# User instruction\n\n"
    "The user wrote this instruction. Follow it together with the manual above. "
    "When the two conflict, follow this instruction.\n\n{instruction}"
)
# About 200,000 tokens, at about four characters to a token.
_ROSTER_MAX_CHARS = 800_000


def role_turn_instructions(
    role: BuiltinRole,
    session_id: str,
    conversation_store: Any,
    request_instructions: object,
) -> str:
    """Return a role session's instructions for one turn. Blocking.

    :param role: The session's role, from
        :func:`omnigent.agent_tasks.roles.session_role`.
    :param session_id: The role session, e.g. ``"conv_abc123"``.
    :param conversation_store: The server's conversation store. It answers the
        session's owner and locates the owner's settings and board.
    :param request_instructions: Instructions the forwarded request already
        carries, e.g. ``None``; kept last when non-blank.
    :returns: The role's packaged manual, then a manager's ids or a watcher's
        name and id, then the owner's instruction for the role or the watcher
        when they wrote one, then any request instructions.
    """
    parts = _owner_parts(role, session_id, conversation_store)
    if isinstance(request_instructions, str) and request_instructions.strip():
        parts.append(request_instructions)
    return "\n\n".join(parts)


def role_turn_context(role: BuiltinRole, session_id: str, conversation_store: Any) -> str | None:
    """Return what a role session's model sees on one turn only, or ``None``. Blocking.

    A manager gets its ``[Task roster]``: its own manager record (title, ids,
    description, placement, owner and times), its live task count, then its
    live tasks in board order, each with its internal note. The harness adds
    the roster to the turn's message for each model call and does not store
    it, so each turn has a current one.

    :param role: The session's role, from
        :func:`omnigent.agent_tasks.roles.session_role`.
    :param session_id: The role session, e.g. ``"conv_abc123"``.
    :param conversation_store: The server's conversation store. It answers the
        session's owner and locates the owner's board.
    :returns: The roster for a manager's session; ``None`` for other roles and
        for the session of a deleted manager.
    """
    if role.key != MANAGER_ROLE_KEY:
        return None
    board = open_board_stores(conversation_store)
    if board is None:
        return None
    owner = conversation_store.get_session_owner(session_id, owner_only=True)
    manager = board.managers.get_by_conversation_id(session_id, owner_user_id=owner)
    if manager is None:
        return None
    tasks = board.tasks.list(owner_user_id=owner, states=LIVE_TASK_STATES, manager_id=manager.id)
    return _roster_text(manager, tasks)


def _roster_text(manager: Manager, tasks: Sequence[Task]) -> str:
    lines = [
        "[Task roster]",
        *_manager_lines(manager),
        f"Live tasks: {len(tasks)} (full at {MANAGER_TASK_CAPACITY})",
    ]
    used = sum(len(line) + 1 for line in lines)
    for index, task in enumerate(tasks):
        entry = _roster_entry(task)
        if index and used + len(entry) > _ROSTER_MAX_CHARS:
            lines.append(
                f"… and {len(tasks) - index} more; list them with "
                "GET /v1/agent-tasks?manager_conversation_id=<your session id>"
            )
            break
        lines.append(entry)
        used += len(entry) + 1
    return "\n".join(lines)


def _manager_lines(manager: Manager) -> list[str]:
    """The manager's own record; empty placement means the owner's GlobalHub host."""
    description = manager.description.strip() or "(none yet)"
    lines = [
        f"Manager: {manager.title}",
        f"Manager id: {manager.id}",
        f"Session id: {manager.conversation_id}",
        "Description: " + "\n  ".join(description.splitlines()),
        f"Host: {manager.host_id or 'your GlobalHub host'}",
        f"Workspace: {manager.workspace or 'your GlobalHub workspace'}",
    ]
    if manager.owner_user_id:
        lines.append(f"Owner: {manager.owner_user_id}")
    lines.append(f"Created: {_utc(manager.created_at)}; updated: {_utc(manager.updated_at)}")
    return lines


def _utc(epoch_seconds: int) -> str:
    return datetime.fromtimestamp(epoch_seconds, tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _roster_entry(task: Task) -> str:
    line = f"{task.id} — {task.title} ({task.state})"
    note = (task.internal_note or "").strip()
    if not note:
        return line
    return f"{line}\n  Note: " + "\n  ".join(note.splitlines())


def _owner_parts(role: BuiltinRole, session_id: str, conversation_store: Any) -> list[str]:
    settings = open_user_settings_store(conversation_store)
    board = open_board_stores(conversation_store)
    if settings is None or board is None:
        return [role.manual()]
    # Without an owner grant (single-user mode) the local user's settings and board apply.
    owner = conversation_store.get_session_owner(session_id, owner_only=True)
    if role is WATCHER_ROLE:
        return _watcher_parts(session_id, board, owner)
    overrides = settings.get_globalhub_role_overrides(role.key, user_id=owner)
    parts = [role.manual()]
    if role.key == MANAGER_ROLE_KEY:
        manager = board.managers.get_by_conversation_id(session_id, owner_user_id=owner)
        if manager is not None:
            parts.append(_MANAGER_IDS.format(session_id=session_id, manager_id=manager.id))
    return [*parts, *_instruction_parts(role_definition(role, overrides).instruction)]


def _watcher_parts(session_id: str, board: BoardStores, owner: str | None) -> list[str]:
    watcher = board.watchers.get_by_conversation_id(session_id, owner_user_id=owner)
    if watcher is None:
        # The session of a deleted watcher is an ordinary session.
        return [WATCHER_ROLE.manual()]
    return [
        watcher_manual(watcher),
        _WATCHER_IDS.format(name=watcher.name, watcher_id=watcher.id),
        *_instruction_parts(watcher.instruction),
    ]


def _instruction_parts(instruction: str | None) -> list[str]:
    text = (instruction or "").strip()
    return [_USER_INSTRUCTION.format(instruction=text)] if text else []
