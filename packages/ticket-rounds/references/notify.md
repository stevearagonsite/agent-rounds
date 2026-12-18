# Notifications

`python3 <skills>/ticket-rounds/scripts/notify.py --event <event> --tier <tier> --key KEY --message TEXT`

Events: `blocked`, `ready_for_human`, `merged`, `round_cap`, `queue_empty`.
`notify.events_by_tier.<tier>` lists which events reach the developer for
tickets of that tier (defaults: low → blocked; medium → blocked,
ready_for_human; high → blocked, ready_for_human, merged).

Adapters (`notify.adapter`):

| adapter | delivery |
|---------|----------|
| `none` | nothing is sent |
| `push` | the script prints `{"deliver": "push", ...}`; send it with your harness's push notification if it has one, otherwise show it in the session |
| `webhook` | JSON POST to the URL held in the env var named by `notify.webhook_env` |
| `command` | runs `notify.command` with `sh`; message on stdin, `TR_EVENT`, `TR_KEY`, `TR_TIER` in the environment |

`notify` is set in the developer layer only
(`~/.config/ticket-rounds/config.json`); in the repo layer it is ignored and
preflight fails ([config.md](config.md)). The webhook URL and any token are
environment values, never settings.
