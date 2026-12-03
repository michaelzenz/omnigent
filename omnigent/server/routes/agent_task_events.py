"""Events on the caller's GlobalHub board (``/v1/task-events``)."""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Callable
from typing import cast

from fastapi import APIRouter, Request

from omnigent.agent_tasks.board_stores import BoardStores
from omnigent.entities import LIVE_TASK_STATES, SESSION_EVENT_SOURCE, EventTag, Task, TaskEvent
from omnigent.errors import ErrorCode, OmnigentError
from omnigent.server.auth import AuthProvider
from omnigent.server.routes._agent_task_callers import runner_bound_caller
from omnigent.server.routes._auth_helpers import require_user
from omnigent.server.routes.agent_task_workers import adopt_worker
from omnigent.server.schemas import (
    AgentTaskEventAssignment,
    AgentTaskEventList,
    AgentTaskEventResponse,
    AgentTaskEventState,
    AgentTaskEventTag,
    AssignAgentTaskEventRequest,
    CreateAgentTaskEventRequest,
    ReturnAgentTaskEventsRequest,
    RouteAgentTaskEventsRequest,
    RouteAgentTaskEventsToFollowerRequest,
    RouteAgentTaskEventsToTaskRequest,
    RouteAgentTaskEventsToTasksRequest,
)
from omnigent.stores import ConversationStore
from omnigent.stores.subscription_store import (
    BROKER_ROUTING,
    SourceError,
    is_reserved_source_type,
    normalize_source_key,
    normalize_source_type,
)
from omnigent.util.uuid import normalize_uuid

# Session events come only from the server's own session hooks.
_SESSION_EVENT_PREFIX = "session."
_COPY_OF_TAG_TYPE = "copy_of"


def create_agent_task_events_router(
    board: BoardStores,
    auth_provider: AuthProvider | None = None,
    conversation_store: ConversationStore | None = None,
) -> APIRouter:
    """Build the router for the events on the caller's GlobalHub board.

    :param board: The board's events, tasks, managers, workers and subscriptions.
    :param auth_provider: Identifies the caller; ``None`` is single-user mode.
    :param conversation_store: Confirms that a session event's session still
        exists before it becomes a worker, and that a manager's session can
        take events; ``None`` skips the checks.
    :returns: A configured :class:`APIRouter`.
    """
    router = APIRouter()
    events = board.events
    managers = board.managers
    subscriptions = board.subscriptions

    @router.post("/task-events", response_model=AgentTaskEventResponse)
    async def create_event(
        request: Request, body: CreateAgentTaskEventRequest
    ) -> AgentTaskEventResponse:
        """Record an event on the caller's board.

        Each session that follows the event's source key gets a copy, except
        the session the event came from, and the response is the first copy.
        When only that session follows the key, the event is recorded as
        handled. When no session follows the key, the broker routes the event.
        An event of a source type with ``broker`` routing goes only to the
        broker. A report that names its source type and source key is recorded
        once.
        """
        user_id = require_user(request, auth_provider)
        if body.event_type.startswith(_SESSION_EVENT_PREFIX):
            raise OmnigentError(
                "session events come only from the server's session hooks",
                code=ErrorCode.INVALID_INPUT,
            )
        try:
            source = normalize_source_type(body.source) if body.source is not None else None
            source_key = (
                normalize_source_key(body.source_key) if body.source_key is not None else None
            )
        except SourceError as exc:
            raise OmnigentError(str(exc), code=ErrorCode.INVALID_INPUT) from exc
        if source is not None and is_reserved_source_type(source):
            raise OmnigentError(
                f"the source type {source!r} is the server's own", code=ErrorCode.INVALID_INPUT
            )

        def create() -> TaskEvent:
            if source is not None and source_key is not None:
                earlier = events.get_by_source(
                    owner_user_id=user_id,
                    event_type=body.event_type,
                    source=source,
                    source_key=source_key,
                    source_offset=body.source_offset,
                )
                if earlier is not None:
                    return earlier
            to_broker_only = (
                source is not None
                and subscriptions.routing(owner_user_id=user_id, source_type=source)
                == BROKER_ROUTING
            )
            followers = (
                subscriptions.subscribers(owner_user_id=user_id, source_key=source_key)
                if source_key is not None and not to_broker_only
                else []
            )
            reporter = (
                normalize_uuid(body.source_session_id) or body.source_session_id
                if body.source_session_id is not None
                else None
            )
            targets: list[str | None] = [
                follower for follower in followers if follower != reporter
            ]
            own_report = bool(followers) and not targets
            if own_report:
                targets = [reporter]
            created = [
                events.create(
                    uuid.uuid4().hex,
                    owner_user_id=user_id,
                    event_type=body.event_type,
                    title=body.title,
                    payload=body.payload,
                    source=source,
                    source_key=source_key,
                    source_offset=body.source_offset,
                    source_session_id=body.source_session_id,
                    tags=[EventTag(tag_type=tag.tag_type, tag=tag.tag) for tag in body.tags],
                    target_session_id=target,
                )
                for target in targets or [None]
            ]
            if own_report:
                return events.dismiss(created[0].id, owner_user_id=user_id) or created[0]
            return created[0]

        return task_event_response(await asyncio.to_thread(create))

    def route_waiting_events(
        event_ids: list[str],
        *,
        owner_user_id: str | None,
        session_id: str,
        task_id: str | None = None,
        check: Callable[[TaskEvent], None] | None = None,
    ) -> list[TaskEvent]:
        for event_id in event_ids:
            event = events.get(event_id, owner_user_id=owner_user_id)
            if event is None:
                raise OmnigentError(f"task event {event_id} not found", code=ErrorCode.NOT_FOUND)
            routed_here = (
                event.state == "routed"
                and event.target_session_id == session_id
                and event.task_id == task_id
            )
            if event.state != "unrouted" and not routed_here:
                raise OmnigentError(
                    f"task event {event_id} is {event.state}, not waiting for the broker",
                    code=ErrorCode.CONFLICT,
                )
            if check is not None:
                check(event)
        routed = events.route_to_session(
            event_ids, owner_user_id=owner_user_id, session_id=session_id, task_id=task_id
        )
        if routed is None:
            raise OmnigentError("task events changed while routing", code=ErrorCode.CONFLICT)
        return routed

    def manager_session(manager_id: str, *, owner_user_id: str | None) -> str:
        manager = managers.get(manager_id, owner_user_id=owner_user_id)
        if manager is None:
            raise OmnigentError("manager not found", code=ErrorCode.NOT_FOUND)
        session_id = manager.conversation_id
        if session_id is None:
            raise OmnigentError("the manager has no session yet", code=ErrorCode.CONFLICT)
        if conversation_store is not None:
            session = conversation_store.get_conversation(session_id)
            if session is None or session.archived:
                raise OmnigentError(
                    "the manager's session is gone; route to another manager",
                    code=ErrorCode.CONFLICT,
                )
        return session_id

    def task_manager_session(task_id: str, *, owner_user_id: str | None) -> tuple[Task, str]:
        task = board.tasks.get(task_id, owner_user_id=owner_user_id)
        if task is None:
            raise OmnigentError("task not found", code=ErrorCode.NOT_FOUND)
        if task.state not in LIVE_TASK_STATES:
            raise OmnigentError(
                "the task is archived; route to a manager", code=ErrorCode.CONFLICT
            )
        if task.manager_id is None:
            raise OmnigentError(
                "the task has no manager; route to a manager", code=ErrorCode.CONFLICT
            )
        return task, manager_session(task.manager_id, owner_user_id=owner_user_id)

    def route_to_manager(
        event_ids: list[str], *, owner_user_id: str | None, manager_id: str
    ) -> list[TaskEvent]:
        return route_waiting_events(
            event_ids,
            owner_user_id=owner_user_id,
            session_id=manager_session(manager_id, owner_user_id=owner_user_id),
        )

    def home_task(
        event_id: str, targets: list[tuple[Task, str]], *, owner_user_id: str | None
    ) -> str:
        event = events.get(event_id, owner_user_id=owner_user_id)
        if event is None:
            raise OmnigentError(f"task event {event_id} not found", code=ErrorCode.NOT_FOUND)
        if event.state == "unrouted":
            return targets[0][0].id
        for task, session_id in targets:
            if event.state == "routed" and (event.target_session_id, event.task_id) == (
                session_id,
                task.id,
            ):
                return task.id
        raise OmnigentError(
            f"task event {event_id} is {event.state}, not waiting for the broker",
            code=ErrorCode.CONFLICT,
        )

    def copy_to(
        event: TaskEvent, task: Task, session_id: str, *, owner_user_id: str | None
    ) -> TaskEvent:
        mark = EventTag(tag_type=_COPY_OF_TAG_TYPE, tag=event.id)
        for earlier in events.list(
            owner_user_id=owner_user_id,
            target_session_id=session_id,
            event_type=event.event_type,
            source_key=event.source_key,
        ):
            if earlier.task_id == task.id and mark in earlier.tags:
                return earlier
        return events.create(
            uuid.uuid4().hex,
            owner_user_id=owner_user_id,
            event_type=event.event_type,
            title=event.title,
            payload=event.payload,
            source=event.source,
            source_key=event.source_key,
            source_offset=event.source_offset,
            source_session_id=event.source_session_id,
            tags=[mark],
            task_id=task.id,
            target_session_id=session_id,
        )

    def route_to_tasks(
        event_ids: list[str], *, owner_user_id: str | None, task_ids: list[str]
    ) -> list[TaskEvent]:
        targets = [
            task_manager_session(task_id, owner_user_id=owner_user_id)
            for task_id in dict.fromkeys(task_ids)
        ]
        sessions = {task.id: session_id for task, session_id in targets}
        by_home: dict[str, list[str]] = {}
        for event_id in event_ids:
            home = home_task(event_id, targets, owner_user_id=owner_user_id)
            by_home.setdefault(home, []).append(event_id)
        taken = {
            event.id: event
            for home, home_event_ids in by_home.items()
            for event in route_waiting_events(
                home_event_ids,
                owner_user_id=owner_user_id,
                session_id=sessions[home],
                task_id=home,
            )
        }
        routed: list[TaskEvent] = []
        for event_id in dict.fromkeys(event_ids):
            event = taken[event_id]
            routed.append(event)
            routed.extend(
                copy_to(event, task, session_id, owner_user_id=owner_user_id)
                for task, session_id in targets
                if task.id != event.task_id
            )
        return routed

    @router.post("/task-events/batch-route-manager", response_model=AgentTaskEventList)
    async def route_events_to_manager(
        request: Request, body: RouteAgentTaskEventsRequest
    ) -> AgentTaskEventList:
        """Route events that wait for the broker to the session of one of the caller's managers.

        Either every event is routed or none is. Events already routed to that
        manager are left as they are, so a retry is safe. A manager whose
        session is gone or archived takes no events. The manager does not
        follow the events' sources: a later event about a source that no
        session follows comes to the broker again.
        """
        user_id = require_user(request, auth_provider)
        routed = await asyncio.to_thread(
            route_to_manager, body.event_ids, owner_user_id=user_id, manager_id=body.manager_id
        )
        return AgentTaskEventList(data=[task_event_response(event) for event in routed])

    @router.post("/task-events/batch-route-task", response_model=AgentTaskEventList)
    async def route_events_to_task(
        request: Request, body: RouteAgentTaskEventsToTaskRequest
    ) -> AgentTaskEventList:
        """Route events that wait for the broker to the manager of one of the caller's tasks.

        Each event records the task, and the manager's notice names it. Either
        every event is routed or none is. Events already routed to that task
        are left as they are, so a retry is safe. An archived task, or a task
        without a manager, takes no events. The manager does not follow the
        events' sources.
        """
        user_id = require_user(request, auth_provider)
        routed = await asyncio.to_thread(
            route_to_tasks, body.event_ids, owner_user_id=user_id, task_ids=[body.task_id]
        )
        return AgentTaskEventList(data=[task_event_response(event) for event in routed])

    @router.post("/task-events/batch-route-tasks", response_model=AgentTaskEventList)
    async def route_events_to_tasks(
        request: Request, body: RouteAgentTaskEventsToTasksRequest
    ) -> AgentTaskEventList:
        """Route events that wait for the broker to the managers of several of the caller's tasks.

        The first task takes each event, and each other task gets a copy of it.
        Each event and copy records its task, and the manager's notice names
        it. The response lists each event, then its copies. The route checks
        every task and event before it routes any. An event already routed to
        one of the tasks stays there, and a task that has its copy of an event
        gets no second copy, so a retry is safe. An archived task, or a task
        without a manager, takes no events. The managers do not follow the
        events' sources.
        """
        user_id = require_user(request, auth_provider)
        routed = await asyncio.to_thread(
            route_to_tasks, body.event_ids, owner_user_id=user_id, task_ids=body.task_ids
        )
        return AgentTaskEventList(data=[task_event_response(event) for event in routed])

    @router.post("/task-events/batch-return", response_model=AgentTaskEventList)
    async def return_events_to_broker(
        request: Request, body: ReturnAgentTaskEventsRequest
    ) -> AgentTaskEventList:
        """Give events that one of the caller's managers holds back to the broker.

        A manager gives back an event that it does not take, e.g. new work
        outside its scope or while it is full. Each event waits for the broker
        again, with the tags ``returned_by`` (the manager id) and
        ``return_reason``. Only events routed to the manager's session go back,
        all or none, and a manager's own session can give back only its own
        events. Events that the manager gave back already stay as they are, so
        a retry is safe.
        """
        user_id = require_user(request, auth_provider)

        def give_back() -> list[TaskEvent]:
            manager = managers.get(body.manager_id, owner_user_id=user_id)
            if manager is None or manager.conversation_id is None:
                raise OmnigentError("manager not found", code=ErrorCode.NOT_FOUND)
            caller = (
                runner_bound_caller(request, conversation_store)
                if conversation_store is not None
                else None
            )
            if caller is not None and caller.id != manager.conversation_id:
                raise OmnigentError(
                    "a manager gives back only its own events", code=ErrorCode.FORBIDDEN
                )
            returned = events.return_to_broker(
                body.event_ids,
                owner_user_id=user_id,
                session_id=manager.conversation_id,
                returned_by=manager.id,
                reason=body.reason,
            )
            if returned is None:
                raise OmnigentError(
                    "every event must be one that the manager holds and has not handled",
                    code=ErrorCode.CONFLICT,
                )
            return returned

        returned = await asyncio.to_thread(give_back)
        return AgentTaskEventList(data=[task_event_response(event) for event in returned])

    @router.post("/task-events/batch-route-follower", response_model=AgentTaskEventList)
    async def route_events_to_follower(
        request: Request, body: RouteAgentTaskEventsToFollowerRequest
    ) -> AgentTaskEventList:
        """Route events that wait for the broker to a session that follows their sources.

        The session gets each event once, as it gets the events of the sources
        that it follows. Either every event is routed or none is. Events already
        routed to that session are left as they are, so a retry is safe. A
        session that is gone or archived, or that does not follow the source of
        an event, takes no events.
        """
        user_id = require_user(request, auth_provider)
        session_id = normalize_uuid(body.session_id) or body.session_id

        def follows(event: TaskEvent) -> None:
            followers = (
                subscriptions.subscribers(owner_user_id=user_id, source_key=event.source_key)
                if event.source_key
                else []
            )
            if session_id not in followers:
                raise OmnigentError(
                    f"the session does not follow the source of task event {event.id}; "
                    "route it to a task or a manager",
                    code=ErrorCode.CONFLICT,
                )

        def route() -> list[TaskEvent]:
            if conversation_store is not None:
                session = conversation_store.get_conversation(session_id)
                if session is None or session.archived:
                    raise OmnigentError(
                        "the session is gone; route the events to its task",
                        code=ErrorCode.CONFLICT,
                    )
            return route_waiting_events(
                body.event_ids, owner_user_id=user_id, session_id=session_id, check=follows
            )

        routed = await asyncio.to_thread(route)
        return AgentTaskEventList(data=[task_event_response(event) for event in routed])

    @router.post("/task-events/{event_id}/dismiss", response_model=AgentTaskEventResponse)
    async def dismiss_event(request: Request, event_id: str) -> AgentTaskEventResponse:
        """Mark one of the caller's events handled, or noise.

        Dismissing an event again changes nothing.
        """
        user_id = require_user(request, auth_provider)
        event = await asyncio.to_thread(events.dismiss, event_id, owner_user_id=user_id)
        if event is None:
            raise OmnigentError("task event not found", code=ErrorCode.NOT_FOUND)
        return task_event_response(event)

    @router.post("/task-events/{event_id}/assign", response_model=AgentTaskEventAssignment)
    async def assign_event(
        request: Request, event_id: str, body: AssignAgentTaskEventRequest
    ) -> AgentTaskEventAssignment:
        """Assign one of the caller's events to one of their tasks, and mark it handled.

        The assignment is a record on the event. A session event also makes the
        session the task's worker (``title`` names the worker), which the task's
        manager then follows. Assigning again changes only the worker's title.
        An event filed into an FYI cluster cannot be assigned.
        """
        user_id = require_user(request, auth_provider)

        def assign() -> AgentTaskEventAssignment:
            event = events.get(event_id, owner_user_id=user_id)
            if event is None:
                raise OmnigentError("task event not found", code=ErrorCode.NOT_FOUND)
            if event.state == "fyi":
                raise OmnigentError(
                    "the event is filed in an FYI cluster", code=ErrorCode.CONFLICT
                )
            task = board.tasks.get(body.task_id, owner_user_id=user_id)
            if task is None:
                raise OmnigentError("task not found", code=ErrorCode.NOT_FOUND)
            worker_id = None
            if event.source == SESSION_EVENT_SOURCE and event.source_key:
                session_id = event.source_key
                # A deleted session does not become a worker.
                if (
                    conversation_store is None
                    or conversation_store.get_conversation(session_id) is not None
                ):
                    worker, _ = adopt_worker(
                        board,
                        owner_user_id=user_id,
                        task=task,
                        session_id=session_id,
                        title=body.title,
                    )
                    worker_id = worker.id
            assigned = events.assign(event.id, owner_user_id=user_id, task_id=task.id)
            return AgentTaskEventAssignment(
                event=task_event_response(assigned or event), worker_id=worker_id
            )

        return await asyncio.to_thread(assign)

    return router


def task_event_response(event: TaskEvent) -> AgentTaskEventResponse:
    """Return the API form of a task event."""
    return AgentTaskEventResponse(
        id=event.id,
        event_type=event.event_type,
        title=event.title,
        state=cast(AgentTaskEventState, event.state),
        payload=event.payload,
        source=event.source,
        source_key=event.source_key,
        source_offset=event.source_offset,
        source_session_id=event.source_session_id,
        tags=[AgentTaskEventTag(tag_type=tag.tag_type, tag=tag.tag) for tag in event.tags],
        task_id=event.task_id,
        target_session_id=event.target_session_id,
        fyi_cluster_id=event.fyi_cluster_id,
        created_at=event.created_at,
        updated_at=event.updated_at,
        routed_at=event.routed_at,
        processed_at=event.processed_at,
    )
