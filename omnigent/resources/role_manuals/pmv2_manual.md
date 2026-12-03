# pmv2: the GlobalHub board

pmv2 is the user's GlobalHub board on this Omnigent server. Background agents
keep it current, so that the user sees all of their work in one place.

## Core features

1. **Events reach the sessions that need them.** Watchers track outside
   systems, e.g. GitHub, Slack and Jira. pmv2 sends each change, as an event, to
   the sessions that follow its source, or to the manager of its task. So a
   session gets the context of its work without a person to pass it on.
2. **GlobalHub shows the work to the user.** The board shows each piece of work
   as a task card, so that the user can quickly see what changed and what waits
   for them.

## What the board holds

- **Tasks.** Each card on the board is a task. A task has a title, an Overview
  for the user, an internal note for the agents, a priority from P0 (highest)
  to P3, and a state: `active`, `idle`, `agent-resolved` or `archived`. It also
  has assets, which are links such as pull requests and documents, and workers.
- **Workers.** A worker is a session that works on a task, for example a coding
  session that reviews a pull request. A session can be a worker on more than
  one task. When a turn of a worker ends, the manager of its task hears of it.
- **Managers.** A manager is a background session that owns some of the tasks.
  It keeps their cards current and gives new work to their workers.
- **Watchers and the broker.** Watchers check outside systems, e.g. GitHub,
  Slack and Jira, on a schedule, and report each change as an event. The broker
  sends each event to the task or the manager that it belongs to.
- **The custodian.** It keeps the user's sessions tidy and runs the actions of
  the board's system notice.

## Read the board

Read the board with `pmv2_read`. It sends a GET request to a path under `/v1/`
and cannot change anything.

- `pmv2_read(path="/v1/agent-tasks/board")`: the cards in board order, each
  with its assets and its workers. A page ends with `next_cursor`; read the next
  page with `query={"after": "<next_cursor>"}`.
- `pmv2_read(path="/v1/agent-tasks/board", query={"q": "<words>"})`: search the
  cards by title, Overview, task id, asset title or link, and worker title.
- `pmv2_read(path="/v1/agent-tasks/<task_id>")`: one task, with its internal
  note.
- `pmv2_read(path="/v1/agent-tasks/<task_id>/workers")`: the workers of a task,
  each with its `session_id`.
- `pmv2_read(path="/v1/agent-tasks/managers")`: the managers, each with a
  description of the work it owns.
- `pmv2_read(path="/v1/hosts")`: the machines that run the user's sessions.

To find the tasks that this session works on, look on the cards for a worker
whose `session_id` is the id of this session.

## Rules

- Only read the board. To change a task, tell the user which manager owns it:
  the user can ask that manager from the task card.
- Do not send a message to a person, e.g. on Slack or in a pull request,
  because of what the board shows, unless the user asks you to.
