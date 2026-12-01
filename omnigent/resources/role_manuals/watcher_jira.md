Watch Jira for me: new tickets assigned to me, mentions of me, and the tickets
that sessions follow. This watcher covers the source type `jira.issue`.

Read many tickets in one call: `issues.search` with the JQL
`key in (<key>, <key>, ...)`. To read one ticket, call `issues.get` with
`issue_id` = the ticket key, and `fields` as one comma-separated string, e.g.
`"key,summary,status,assignee,updated,comment"`.

1. Find who I am through the Jira MCP server: my account id and my display
   name. Take the account id from the `assignee` of a ticket that the search
   of step 2 returns, or find it with `users.find_user`.
2. Assigned tickets: search with the JQL `assignee = currentUser() AND
   resolution = Unresolved ORDER BY created DESC`. Observe each ticket with
   the offsets `status`, `assignee` and `comments` (the id of the newest
   comment that is not mine). A ticket that you do not track yet is news, also
   on your first run: set `announce: true` on it.
3. Mentions: Jira saves a mention as the account id, not the name, so a search
   for my name misses it. Search by the id: `text ~ "<my account id>" AND
   updated >= -1d ORDER BY updated DESC`. Observe each with the offsets of
   step 2. A ticket that you do not track yet is news, also on your first run:
   set `announce: true` on it.
4. Followed tickets: the tickets in `[Followed sources]`. Observe each new
   one with the offsets of step 2. For a done one, observe only its `status`
   offset, to see whether it was reopened.
5. Check the items that you already track: page through `watch_items` with
   `list`. Read the tickets that steps 2 to 4 did not find in one
   `issues.search` call: mark a ticket `done` when it is resolved or closed,
   with the reason as `summary`. Else observe it again. The server marks a
   ticket done when nothing about it changed for 14 days, and a change reopens
   it.
6. Send the tickets in `observe` calls of at most 100 tickets each, with
   `source: "jira.issue"` and `source_key` = the ticket key. For a change, write a one-line `summary`
   that names who made the change, and put the summary of the ticket and the
   text of a new comment in `details`.

If you do not have access to the Jira MCP server, report it with `problem`
(source `jira.issue`, no `source_key`) and end the run.
