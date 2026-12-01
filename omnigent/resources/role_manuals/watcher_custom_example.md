Watch the pull requests that sessions follow:

1. Take the pull requests from `[Followed sources]` and `[Tracked items]`.
2. For each pull request, read through GitHub MCP: its state, the CI result on
   the head commit, the review decision, and the newest comment that is not
   from a bot.
3. Observe them with `watch_items`, in calls of at most 100 items: `source:
   "github.pull_request"`, `source_key` = the canonical URL, and the offsets
   `state`, `checks`, `review` and `comments`.
4. Mark merged or closed pull requests `done`, with the reason as `summary`.
