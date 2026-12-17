---
adapter: jira
capabilities: [list_mine, get, set_state, comment, add_label, link_pr, attach, whoami]
whoami_cmd: printf 'user = "%s:%s"\n' "$JIRA_EMAIL" "$JIRA_API_TOKEN" | curl -sS --fail-with-body -K - -H "Accept: application/json" "$JIRA_BASE_URL/rest/api/3/myself"
---

# Jira (Cloud REST API v3)

Jira Cloud only. Jira Server / Data Center speaks REST API v2
(`/rest/api/2/`, `search` instead of `search/jql`, plain-text comment
bodies, a personal access token as `Authorization: Bearer`): copy this file
to `<extensions_dir>/trackers/jira.md` and change those parts.

Use the Atlassian MCP server when it is available (map each operation to
the tool with that purpose); otherwise the REST API with `curl`.

## Credentials

- `JIRA_BASE_URL` — site URL (kept in the environment, not in settings).
- `JIRA_EMAIL` and `JIRA_API_TOKEN` — basic auth with an API token.

```sh
jira_auth() { printf 'user = "%s:%s"\n' "$JIRA_EMAIL" "$JIRA_API_TOKEN"; }   # on stdin, never in ps
jira() { jira_auth | curl -sS --fail-with-body -K - -H "Accept: application/json" \
  -H "Content-Type: application/json" "$JIRA_BASE_URL/rest/api/3/$1" "${@:2}"; }
```

(The function uses bash arrays; under plain `sh` call `curl` directly.)
Request bodies that carry text (comments, JQL with state names) are written
to a JSON file with your file tool and sent with `--data @file`; never build
them inside the shell line.

## refs

- `project` — project key, used to scope searches.

## Keys

Issue keys (`ABC-123`), the default `tracker.key_pattern`; the key is the
id in every call.

## Identity

`currentUser()` in JQL is the owner of the API token. `JIRA_EMAIL` is the
account's login email (it does not have to be public). Jira has one
assignee per issue.

## States

Statuses come from the project's workflow and move only through
transitions. Put the workflow's names in `tracker.states` and any extra
status in `tracker.states.aliases`. A workflow without a blocked status:
`blocked: null`. If no transition leads to the target status, that is an
error: report the transitions that exist.

## Operations

- **list_mine(states)** — write `search.json` =
  `{"jql":"assignee = currentUser() AND status in (\"Todo\") AND project = KEY","fields":["summary","status","labels"],"maxResults":100}`,
  run `jira 'search/jql' -X POST --data @search.json`, and while the answer
  has a `nextPageToken`, repeat with it added to `search.json`.
- **get(key)** — `jira "issue/KEY-1?fields=summary,description,status,labels,assignee,comment,attachment"`
  (comments in `fields.comment.comments`, attachments in `fields.attachment`).
- **set_state(key, state)** — states move through transitions:
  `jira "issue/KEY-1/transitions"` lists them; pick the one whose `to.name`
  is the target state, then
  `jira "issue/KEY-1/transitions" -X POST --data '{"transition":{"id":"<id>"}}'`.
- **comment(key, body)** — write `comment.json` =
  `{"body":{"type":"doc","version":1,"content":[{"type":"paragraph","content":[{"type":"text","text":<body as a JSON string>}]}]}}`
  (Atlassian Document Format; one paragraph per block of text), then
  `jira "issue/KEY-1/comment" -X POST --data @comment.json`.
- **add_label(key, label)** — `jira "issue/KEY-1" -X PUT --data '{"update":{"labels":[{"add":"spec"}]}}'`.
- **link_pr(key, url)** — `jira "issue/KEY-1/remotelink" -X POST --data '{"object":{"url":"<pr url>","title":"Pull request"}}'`.
- **attach(key, path, title)** — `jira_auth | curl -sS --fail-with-body -K - -H "X-Atlassian-Token: no-check" -F "file=@<path>" "$JIRA_BASE_URL/rest/api/3/issue/KEY-1/attachments"`.

- **whoami** — `whoami_cmd` in the frontmatter; preflight runs it and stops the
  queue when it fails (expired or wrong credentials).

## Failures

- HTTP status decides (`--fail-with-body` keeps the error body for the
  report): 401/403 auth, 404 not found (or not visible to this user), 429
  rate limit with `Retry-After`, 5xx server error.
- An empty `issues` list with HTTP 200 is a result.
