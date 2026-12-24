# Find the session that knows the answer

[Watch the 18-second example](demo/front-door-broker.mp4). The animation uses fictional requests and results.

A person can ask a front door broker about several topics in one direct message conversation.
The broker can search short work summaries before it reads a transcript.

| Question | What the broker can search | Session to inspect |
| --- | --- | --- |
| Why did you add a retry to pull request 42? | The full pull request link | The code review |
| How far did the export rollout get? | The feature name | The release |
| Did we fix the missing rows in reports? | A description of the symptom | The repair for incomplete reports |

The goal is for each worker to answer in context without a manual handoff.
This prototype finds candidates. It does not read direct messages, send replies, or grant access.

## Try the prototype locally

Use a development checkout with example data. Use this branch for the server and the host.
The prototype adds a nullable column to the session metadata table.
Use the normal database migration process before you enable the feature.

1. Follow the [development setup](../CONTRIBUTING.md#development-setup).
2. Start a local instance from the checkout with the feature enabled.

   ```bash
   OMNIGENT_FEATURES=session_discovery uv run omnigent start --server ""
   ```

3. Create two sessions with automatic titles enabled. Use Claude or Codex for the workers.
4. In one session, discuss the export rollout. In the other, discuss the issue at `https://example.org/issues/42`.
5. Let both workers finish. The server requests summaries after the turns settle.
6. In a third session, ask the agent to call these tools.

   ```python
   sys_session_list(discovery_query="export rollout", limit=3)
   sys_session_list(discovery_query="https://example.org/issues/42")
   ```

7. Compare the titles, work summaries, matched resources and current status. Check the session identifier before any handoff.

The broker can use Pi. The separate Pi history option limits its own model input.
This discovery branch does not include that option.

## Optional semantic search

Install the Databricks extra. Configure a trusted workspace and a text embedding endpoint with the server's credentials.
Set the following key in the server configuration before the workers start.

```yaml
session_embedding_endpoint: example-embedding-model
```

Use one model per endpoint name. A different name invalidates older vectors.
Only sessions with new eligible turns receive updated records. There is no historical backfill.
Ask the broker to search for a paraphrase, such as "missing rows" for "incomplete reports".
A semantic match without a keyword requires a cosine similarity of at least 0.5.

## Scope and cost

- The server uses the background title generator for an extra short inference after an eligible turn.
  It uses the previous summary and up to 1,600 characters each from the latest request and reply.
  Short summaries can omit details. Verify important claims in the original session.
- The server checks up to 32 recent items for references in the current turn.
  It keeps up to 16 distinct references. A reference can be a mention without any access to the resource.
- The tool searches up to 100 recent sessions that the caller owns. It omits the caller from the results.
  It returns five matches by default and accepts a limit from one to ten.
  It can filter by project or agent name. It does not scan full transcripts at query time.
- The optional endpoint receives the session title, summary and search text.
  A changed title or summary can require one vector request on the next eligible turn.
  Each search with eligible vectors requires one query vector. The server compares vectors locally.
  If the service fails, the summary remains available and the tool reports a search failure when it cannot embed a query.
- Search terms can appear in request logs. Use short topics or resource identifiers.
  Do not send private messages, secrets or signed links. Redaction cannot detect every sensitive value.
- The feature defaults to off. Disable it to stop new work. Stored records remain until the session is deleted.
