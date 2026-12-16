---
adapter: template
capabilities: []
---

# Tracker adapter template

Copy to `<extensions_dir>/trackers/<name>.md` in the repo (or to this
folder for a reusable adapter), set `adapter:` to the file name and list
the operations you implement in `capabilities`.

## Credentials

- `<TRACKER>_API_TOKEN` — what it is and where the developer creates it.

## refs

Keys this adapter reads from `tracker.refs` (ids, not secrets).

## Operations

### list_mine(states)
Command or MCP tool, with the fields to return.

### get(key)
Must include comments and attachments.

### set_state(key, state)
How a state name maps to the tracker (status, column, label…).

### comment(key, body)

### add_label(key, label)

### link_pr(key, url)

### attach(key, path, title)

## Failures

How this tracker signals not found, auth errors and rate limits (status
codes, error fields), and how pages are followed. See the contract's
Failures section for what the core expects.

## Not supported

List contract operations this tracker cannot do and the manual step to
write in the report instead.
