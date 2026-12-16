---
adapter: github-issues
capabilities: [list_mine, get, set_state, comment, add_label, link_pr, whoami]
whoami_cmd: gh api user --jq .login
---

# GitHub Issues (gh CLI)

Uses the `gh` CLI, already authenticated (`gh auth status`). Set
`tracker.key_pattern` to `^#?[0-9]+$` (issue numbers) or
`^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+#[0-9]+$` when tickets span repos.

## Credentials

None of its own: `gh auth login` once (`gh auth status` shows the account).
In CI, `GH_TOKEN` in the environment.

## refs

- `repo` — `owner/name` when the tracker repo differs from the code repo;
  then every command takes `-R <repo>`.

## Keys

Issue numbers. A key `#42` or `42` is issue 42 of `refs.repo` (or the
current repo); a key `owner/name#42` is issue 42 with `-R owner/name`.

## Identity

`@me` is the account `gh` is logged in to; no email needed. An issue can
have several assignees and shows up in each of their lists: the contract's
rule applies (read it again before dispatch; the first to move it takes it).

## States

Issues are only open or closed, so states are labels:
`tracker.states` names map to labels `status:<name>` (lowercase, spaces
as `-`, for example `status:en-revisión-qa`), except `done`, which closes the
issue. Create the status labels once (`gh label create "status:<name>"`)
before the queue starts; `gh issue edit --add-label` fails on a label that
does not exist. A ready state may be "open with no status label"; list
those with `gh issue list --assignee @me --state open --search "-label:status:<a> -label:status:<b> …"`.
`blocked: null` works too (the core adds the `blocked` label).

## Operations

- **list_mine(states)** — `gh issue list --assignee @me --state open --label "status:todo" --limit 1000 --json number,title,labels,url`
  (one call per state label; the ready state may also be "no status label").
- **get(key)** — `gh issue view N --json number,title,body,state,labels,assignees,url,comments`
  (a closed issue is `done` whatever its labels)
  (attachments are links inside body and comments; list them from there).
- **set_state(key, state)** — `<old>` is the status label `get` shows;
  `gh issue edit N --remove-label "status:<old>" --add-label "status:<new>"`;
  for `done`: `gh issue close N --reason completed`.
- **comment(key, body)** — `gh issue comment N --body-file <file>` (write the body to the file first).
- **add_label(key, label)** — `gh issue edit N --add-label "<label>"` (create
  it first with `gh label create` if missing).
- **link_pr(key, url)** — put `Closes #N` in the pull request body; also
  `gh issue comment N --body "Pull request: <url>"`.

- **whoami** — `whoami_cmd` in the frontmatter; preflight runs it and stops the
  queue when it fails (expired or wrong credentials).

## Failures

- `gh` exits non-zero on any error and prints it; an empty JSON list with
  exit 0 is a result.
- Not found: "Could not resolve to an issue".
- Rate limit: "API rate limit exceeded" (or "secondary rate limit"): wait
  and retry per the contract.

## Not supported

- **attach** — issues have no attachment API. Report: "Attach `<file>` to
  issue #N by dragging it into a comment in the web UI."
