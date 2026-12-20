# agent-rounds

Personal APM packages, independent of the agentic harness:

| package | what it does |
|---------|--------------|
| [`packages/ticket-rounds`](packages/ticket-rounds/SKILL.md) | ticket queue: the dev picks, subagents solve in parallel slots, review converges before a human looks, notifies by risk tier and closes the ticket after the merge |
| [`packages/pr-review`](packages/pr-review/SKILL.md) | local review in rounds pinned to a range: hunters, gates, 3-voter panel, caps by severity, round cap, `tally.py` |
| [`packages/spec-plan`](packages/spec-plan/SKILL.md) | OpenSpec schema: behavior specs in the repo, plan and progress in the tracker; `spec_check.py` |

`ticket-rounds` uses the other two: installing it brings them. Requires OpenSpec CLI >= 2.1.

## Install

Each package is released with a tag `<package>_v<version>` (for example
`ticket-rounds_v0.2.1`, `pr-review_v0.2.1`, `spec-plan_v0.2.1`). The three
ship together with the same version; the
[CHANGELOG](CHANGELOG.md) says what changed in each one.

```sh
apm install stevearagonsite/agent-rounds/packages/ticket-rounds#ticket-rounds_v0.2.1   # brings pr-review and spec-plan
apm install stevearagonsite/agent-rounds/packages/pr-review#pr-review_v0.2.1           # review only
```

From a local checkout (development):

```sh
apm install <path>/packages/ticket-rounds --target claude,codex,copilot
```

## First run

At the root of the repo you will work in (`<skills>` is the folder where
APM put the skills, for example `.claude/skills`):

1. Install `ticket-rounds` (see above). You need OpenSpec: either it is on
   the `PATH`, or you export `OPENSPEC_BIN="npx -y @fission-ai/openspec@2.4.1"`
   in every session.
2. Tracker: if it is Linear, Jira, GitHub Issues or Trello, use its adapter.
   Otherwise copy `<skills>/ticket-rounds/references/trackers/_template.md` to
   `.ticket-rounds/extensions/trackers/<name>.md` and fill it in.
3. Write the minimal config in `.ticket-rounds/config.json`:
   `{"tracker": {"adapter": "<name>"}}`. States, branches and caps have
   defaults
   ([config.md](packages/ticket-rounds/references/config.md)).
   `notify` and `system1` go only in your personal config
   (`~/.config/ticket-rounds/config.json`), never in the repo's.
4. Run `python3 <skills>/ticket-rounds/scripts/preflight.py`. The first
   time it installs the OpenSpec schema in `openspec/`.
5. If the repo brings its own commands or adapter, preflight fails at
   `repo-trust`. Read what
   `python3 <skills>/ticket-rounds/scripts/settings.py trust --show` lists and,
   in your terminal, approve it with `settings.py trust` (without `--show`).
   Approving means accepting that this code runs on your machine.
6. Commit `.ticket-rounds/config.json`, `.ticket-rounds/extensions/`
   and `openspec/` on the base branch. Worktrees start from `origin/<base>`:
   without that commit they do not see the config.
7. Ask the agent to work the queue. It starts with
   `python3 <skills>/ticket-rounds/scripts/journal.py resume`, shows you
   your ready tickets and waits for you to choose. Then it follows
   [workflow.md](packages/ticket-rounds/references/workflow.md) up to the PR.
   You approve and merge it; then the agent closes the ticket.

A small ticket end to end takes about 70 agent commands. Most of them
(tracker, journal and tally) are short and need no input from you.

## Configure

Layers: package defaults < the repo's `.ticket-rounds/config.json` <
the dev's `~/.config/ticket-rounds/config.json`. See
[config.md](packages/ticket-rounds/references/config.md). No keys,
hosts or absolute paths: secrets go by environment variable name.

## Tests

```sh
python3 -m unittest discover -s tests
OPENSPEC_BIN=$(command -v openspec) python3 -m unittest discover -s tests   # + integration with real OpenSpec
```

Requires Python 3.9 or later (stdlib only; tested from 3.9 to 3.15) and `git`. On Windows,
`python3` is usually `py -3`; commands defined by a setting run with `sh` (Git Bash).
