---
adapter: jira
capabilities: [list_mine, get, set_state, comment, add_label, link_pr, attach]
---

# Jira (Cloud REST API v3)

Use the Atlassian MCP server when it is available (map each operation to
the tool with that purpose); otherwise the REST API with `curl`.

## Credentials

- `JIRA_BASE_URL` — site URL (kept in the environment, not in settings).
- `JIRA_EMAIL` and `JIRA_API_TOKEN` — basic auth with an API token.

```sh
jira() { curl -sS -u "$JIRA_EMAIL:$JIRA_API_TOKEN" -H "Accept: application/json" \
  -H "Content-Type: application/json" "$JIRA_BASE_URL/rest/api/3/$1" "${@:2}"; }
```

(The function uses bash arrays; under plain `sh` call `curl` directly.)
Request bodies that carry text (comments, JQL with state names) are written
to a JSON file with your file tool and sent with `--data @file`; never build
them inside the shell line.

## refs

- `project` — project key, used to scope searches.

## Operations

- **list_mine(states)** — `jira 'search/jql' -X POST --data '{"jql":"assignee = currentUser() AND status in (\"Todo\") AND project = KEY","fields":["summary","status","labels"]}'`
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
- **attach(key, path, title)** — `curl -sS -u "$JIRA_EMAIL:$JIRA_API_TOKEN" -H "X-Atlassian-Token: no-check" -F "file=@<path>" "$JIRA_BASE_URL/rest/api/3/issue/KEY-1/attachments"`.
