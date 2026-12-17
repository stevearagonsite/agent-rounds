---
adapter: template
capabilities: []
# whoami_cmd: <one shell command that prints the current user; optional>
---

# Tracker adapter template

Copy to `<extensions_dir>/trackers/<name>.md` in the repo (or to this
folder for a reusable adapter), set `adapter:` to the file name and list
the operations you implement in `capabilities`.

## Credentials

- `<TRACKER>_API_TOKEN` — what it is and where the developer creates it
  ("None" if the tracker needs no credentials).
  Commands read it from the environment and pass it on stdin, never as an
  argument or in a URL (see contract.md, `curl -K -`).

## refs

Keys this adapter reads from `tracker.refs` (ids, not secrets).

## Keys

What a key looks like, the `tracker.key_pattern` to set, and how a key
becomes the tracker's id.

## Identity

How the tracker resolves "me" from the credentials (never an email or a
user name in settings), and what happens with several assignees.

## States

How a state name maps to the tracker (status, column, label…), what to put
in `tracker.states` and `aliases`, and what to do when the tracker has no
blocked state (`blocked: null`).

## Operations

### list_mine(states)
Command or MCP tool, with the fields to return and how to follow pages.

### get(key)
Must include comments and attachments.

### set_state(key, state)
The write itself; run `settings.py move` first (contract, States).

### comment(key, body)

### add_label(key, label)

### link_pr(key, url)

### attach(key, path, title)

### whoami() (optional)
The shell command in `whoami_cmd`, or the tool to call before the queue
starts. It prints the user and fails on bad credentials.

## Failures

How this tracker signals not found, auth errors and rate limits (status
codes, error fields), how an error is told apart from an empty answer, and
how pages are followed. See the contract's Failures section for what the
core expects.

## Not supported

List contract operations this tracker cannot do and the manual step to
write in the report instead.
