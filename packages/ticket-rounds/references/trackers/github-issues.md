---
adapter: github-issues
capabilities: [list_mine, get, set_state, comment, add_label, link_pr]
---

# GitHub Issues (gh CLI)

Uses the `gh` CLI, already authenticated (`gh auth status`). Set
`tracker.key_pattern` to `^#?[0-9]+$` (issue numbers) or
`^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+#[0-9]+$` when tickets span repos.

## States

Issues are only open or closed, so states are labels:
`tracker.states` names map to labels `status:<name>` (lowercase, spaces
as `-`), except `done`, which closes the issue.

## refs

- `repo` — `owner/name` when the tracker repo differs from the code repo.

## Operations

- **list_mine(states)** — `gh issue list --assignee @me --state open --label "status:todo" --limit 1000 --json number,title,labels,url`
  (one call per state label; the ready state may also be "no status label").
- **get(key)** — `gh issue view N --json number,title,body,state,labels,assignees,url,comments`
  (attachments are links inside body and comments; list them from there).
- **set_state(key, state)** — `gh issue edit N --remove-label "status:<old>" --add-label "status:<new>"`;
  for `done`: `gh issue close N --reason completed`.
- **comment(key, body)** — `gh issue comment N --body-file <file>` (write the body to the file first).
- **add_label(key, label)** — `gh issue edit N --add-label "<label>"` (create
  it first with `gh label create` if missing).
- **link_pr(key, url)** — put `Closes #N` in the pull request body; also
  `gh issue comment N --body "Pull request: <url>"`.

## Not supported

- **attach** — issues have no attachment API. Report: "Attach `<file>` to
  issue #N by dragging it into a comment in the web UI."
