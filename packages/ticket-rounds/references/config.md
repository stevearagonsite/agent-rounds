# Settings

JSON, validated by [config.schema.json](config.schema.json) in preflight.

## Layers

1. Package defaults — [defaults.json](defaults.json).
2. Repo — `.ticket-rounds/config.json` (committed; shared by the team).
3. Developer — `$XDG_CONFIG_HOME/ticket-rounds/config.json`, default
   `~/.config/ticket-rounds/config.json` (personal: slots, models,
   notifications). The only layer for `system1` and `notify`: they run
   commands and choose where data goes, so a clone never sets them. In the
   repo layer the merge ignores them and `validate` and preflight fail
   (`$.notify: only allowed in the developer layer`).

Deep merge, most specific wins: objects merge key by key, arrays and
scalars are replaced. `python3 <skills>/ticket-rounds/scripts/settings.py show --layers` lists the
files in use; `show` prints the result; `validate` checks it.

Commands in settings (`qa.smoke_cmd`, `review.gates.*.cmd`, and in the
developer layer `notify.command` and `system1.command`) run with `sh` in the
repo. The repo layer comes with a clone, so what it brings runs only after
the developer trusts it: every command, every `*_env` name (it decides which
secret goes where) and every tracker adapter under
`<extensions_dir>/trackers/`. The developer reads them with
`python3 <skills>/ticket-rounds/scripts/settings.py trust --show` and accepts
them at a terminal with the same command without `--show`; an agent never
runs `trust`, even when preflight asks for it. Until then preflight fails
(`repo-trust`). A pull that changes any of them needs trust again. Commands
in the developer layer need no trust. Trusting a repo means running its
code, its tests included (`qa.smoke_cmd`, `review.gates.*.cmd`).

**Never** put keys, tokens, hosts, URLs or absolute paths in any layer. The
lint rejects them. Secrets are referenced by environment variable name
(`*_env` keys).

## Keys

| key | meaning |
|-----|---------|
| `tracker.adapter` | adapter file name in `references/trackers/` or `<extensions_dir>/trackers/` (required) |
| `tracker.key_pattern` | regex a ticket key must match |
| `tracker.branch_pattern` | branch name with `{key}` (required), `{lane}`, `{slug}` |
| `tracker.states` | tracker state names: `ready` (list), `in_progress`, `in_review`, `done`, `blocked` (`null` when the tracker has none) |
| `tracker.states.aliases` | other states of the tracker's workflow and the stage each belongs to (`{"En revisión QA": "in_review"}`) |
| `tracker.labels` | label names the core adds (`needs_human`, `spec_change`, `blocked` when there is no blocked state) |
| `tracker.refs` | adapter-specific ids (team, project, board, list ids) |
| `spec.provider` | always `openspec` |
| `spec.schema` | OpenSpec schema the repo must use (default `spec-plan`) |
| `spec.min_cli_version` | minimum OpenSpec CLI (default `2.1.0`) |
| `spec.require_change_for` | `all`, `tiers` (uses `change_tiers`) or `lanes` (uses `change_lanes`) |
| `spec.languages` | `specs` (default `en`) and `tracker` (default `es`) |
| `repo.base_branch` | default target branch (v1 works with GitHub through `gh`; a code host contract for other hosts is future work) |
| `repo.branches.<branch>` | `environment` it deploys to and review `bar` for pull requests into it |
| `queue.slots` | tickets worked in parallel |
| `queue.max_local_stacks` | local service stacks running at once |
| `queue.min_free_disk_pct` | below this the queue takes no new ticket |
| `review.caps` | max findings shown per round per severity (`null` = no cap) |
| `review.round_cap` | rounds before a forced rethink |
| `review.panel` | `voters`, `min_votes` |
| `review.gates.<gate>` | `required`: `always`, `if_tsx`, `if_change`, `never`; optional `cmd` |
| `review.bars.<bar>` | overrides of `caps`, `round_cap`, `gates` for a bar (future work, not in v1: review criteria per target branch, such as a rubric for promotions) |
| `approval.<tier>` | `owner`, `human`, `owner+human`: a person always approves and merges; the agent never does |
| `owners.<area>` | `paths` (repo-relative globs) and `handles` |
| `models.<role>` / `efforts.<role>` | per role (`implementer`, `planner`, `hunter`, `voter`); `null` model = harness default |
| `system1` | developer layer only; see [system1/contract.md](system1/contract.md) |
| `notify` | developer layer only; see [notify.md](notify.md) |
| `qa.smoke_cmd` | command run before review and recorded in the stamp |
| `qa.evidence.adapter` | `none`, `tracker-attachment`, `pr-comment`, `command` |
| `extensions_dir` | repo-relative folder with project rules ([extensions.md](extensions.md)) |

## Example repo layer

```json
{
  "tracker": {
    "adapter": "<file name from references/trackers/>",
    "states": { "ready": ["Todo", "Ready"], "in_progress": "Doing", "in_review": "Review", "done": "Done", "blocked": "Blocked" },
    "refs": { "project": "APP" }
  },
  "repo": {
    "base_branch": "main",
    "branches": {
      "main": { "environment": "production", "bar": "strict" },
      "develop": { "environment": "staging", "bar": "standard" }
    }
  },
  "qa": { "smoke_cmd": "make smoke" }
}
```
