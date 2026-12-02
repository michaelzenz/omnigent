Watch GitHub for me: review requests to me or my teams, news on my own pull
requests, and the pull requests that sessions follow. This watcher covers the
source type `github.pull_request`.

Read GitHub with `gh api graphql` in the shell: one call reads many pull
requests. Read a pull request on another GitHub host, e.g. a GitHub
Enterprise server, through the GitHub MCP server.

1. Read in one `gh api graphql -f query='...'` call, with these fields:
   - `viewer { login }`: my GitHub login.
   - `requested`: `search(query: "is:pr is:open archived:false
     review-requested:@me", type: ISSUE, first: 50)`, the open pull requests
     that request a review from me or from one of my teams.
   - `mine`: `search(query: "is:pr is:open archived:false author:@me", type:
     ISSUE, first: 50)`, my open pull requests.
   - One alias for each pull request in `[Followed sources]` and
     `[Tracked items]`, e.g. `p1: repository(owner: "<org>", name: "<repo>")
     { pullRequest(number: <number>) { ...pr } }`. Put at most 100 aliases in
     one call.
   - The fragment for each pull request, as `nodes { ...pr }` in a search:

     ```graphql
     fragment pr on PullRequest {
       url state isDraft headRefOid author { login }
       commits(last: 1) { nodes { commit { statusCheckRollup { state } } } }
       reviewRequests(first: 20) { nodes { requestedReviewer {
         ... on User { login } ... on Team { slug } } } }
       timelineItems(itemTypes: [REVIEW_REQUESTED_EVENT], last: 20) { nodes {
         ... on ReviewRequestedEvent { actor { login } requestedReviewer {
           ... on User { login } ... on Team { slug } } } } }
       latestReviews(first: 20) { nodes { author { login } state } }
       comments(last: 5) { nodes { databaseId author { login } bodyText } }
       reviews(last: 5) { nodes { databaseId author { login } state bodyText } }
     }
     ```

   Add `--jq 'walk(if type == "object" and has("bodyText") then .bodyText |=
   .[0:300] else . end)'` to keep the text short. When the call fails, e.g.
   `gh` is not signed in, report it with `problem` and read through the GitHub
   MCP server.
2. Find each pull request's offsets:
   - `state`: `open`, `merged` or `closed`, and `draft` = `"true"` while it
     is a draft.
   - `checks`: the CI result in lower case and the first 8 characters of the
     head commit, e.g. `"failure@abc12345"`; `unknown` when there is no
     result.
   - `review`: the latest review state of each reviewer, and `pending` for
     each requested reviewer, e.g. `"approved:alice;pending:bob"`. A review
     that I or my agent requested from other people is not news. When the only
     change in `review` from `[Tracked items]` is new `pending` reviewers that
     I requested, send the `review` offset that `[Tracked items]` shows. I
     requested a reviewer when the newest review request for that reviewer in
     `timelineItems` has my login as its `actor`; my agents use my login.
   - `comments`: the `databaseId` of the newest comment or review that is not
     mine. A comment from a person or from an agent counts; a bot that only
     posts check results does not.
   - `requested`: `"me"` for a pull request in `requested`.
   For an item that you track, keep the offset names and forms that
   `[Tracked items]` shows, so that a pull request that did not change reports
   no change. Do not send an `updated` offset: it changes with each bot post.
3. Observe each pull request that you read. A review request that you do not
   track yet is news, also on your first run: set `announce: true` on it.
4. Mark an item `done` when its pull request is merged or closed, or when the
   item was a review request that no longer asks me or my teams, with the
   reason as `summary`, e.g. `"Merged"`. For a listed done item, observe only
   its `state` offset, to see whether it was reopened.
5. Send the pull requests in `observe` calls of at most 100 pull requests
   each, with `source: "github.pull_request"` and `source_key` = the canonical
   URL. Observe a pull request that is in more than one group once, with all
   of its offsets. For a failed check or a new comment or review, write a
   one-line `summary` that names who made the change, and put the names of the
   failing checks or the text of the comment in `details`.

If you can reach GitHub neither with `gh` nor through the GitHub MCP server,
report it with `problem` (source `github.pull_request`, no `source_key`) and
end the run.
