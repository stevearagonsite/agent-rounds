# Changelog

One section per package. Each version is released with a tag
`<package>_v<version>` (see the README). The three packages ship together:
`ticket-rounds` installs `pr-review` and `spec-plan` from the same commit.
All three declare the same APM targets; since 0.2.0 they include `pi`.
Since 0.2.1 the README and this CHANGELOG are in English, like the packages.

## ticket-rounds 0.2.1

- `LICENSE` (MIT) ships inside the installed package and SKILL.md declares `license: MIT`.

## ticket-rounds 0.2.0

**Security**
- A cloned repo runs nothing on your machine until you approve it. That includes its commands, the environment variable names it picks and its tracker adapters. You approve it yourself, in a terminal, with `settings.py trust`; if a pull changes them, you have to approve again. Approving a repo means running its code, its tests too.
- `system1` and `notify` are configured only in your personal layer (`~/.config/ticket-rounds/config.json`). In the repo's `.ticket-rounds/config.json` they are not taken: `validate` and preflight fail. A cloned repo cannot choose which command notifies you or which provider your data goes to.
- The journal, logs, stamps and ticket text never enter a commit: preflight adds them to `.git/info/exclude`.
- State is not written through symlinks brought by the repo.
- Adapters pass tokens through stdin (`curl -K -`): they are not visible in `ps` or in URLs.

**People, not agents**
- A person always approves and merges; `approval` no longer accepts `self`.
- The queue only takes assigned tickets and never removes labels.

**Queue**
- Slots are taken in a transaction: two processes never share a slot.
- `journal.py resume --reconcile` works without memory of the previous session and says which step to return to. It also detects:
  - PRs closed without a merge;
  - tickets edited after triage;
  - unarchived changes;
  - leftover worktrees and stamps.
- A tracker that does not respond is not mistaken for "no tickets".

**Tracker**
- The contract fixes keys, identity, stages, output shape and error handling.
- The tracker's own states with `tracker.states.aliases`.
- Trackers without a blocked state (uses a label).
- `settings.py move` decides whether a state moves forward; it never moves back.
- Optional `whoami`: preflight checks the credentials before starting.

**Stamp**
- Requires a clean tree.
- Computes the risk tier on the real diff.
- Asks for the OpenSpec change when the tier requires it.

**Portability**
- Windows and non-UTF-8 locales: input and output are always UTF-8.
- Without `sh`, a command fails with a message instead of a traceback.
- Relative paths with `..\` are rejected.

**Installation**
- Python 3.9 or later, stdlib only.
- Installing `ticket-rounds` brings `pr-review` and `spec-plan`.
- The README has a "First run" section.
- preflight warns if the repo config is not committed (worktrees would not see it). Each FAIL says which command to run or which setting to change.
- Scripts leave no `__pycache__` in the installed skill.

## pr-review 0.2.1

- `LICENSE` (MIT) ships inside the installed package and SKILL.md declares `license: MIT`.

## pr-review 0.2.0

**Review**
- Rounds pinned to the reviewed commit.
- After a rebase a new base is required.
- `summary --head HEAD` does not count a head with unreviewed commits as converged.
- A `fixed` finding that comes back is reopened.

**Panel**
- Merges duplicates of the same class.
- Each vote cites `file:line`; a vote without a citation counts as no.
- Pre-existing issues stay as 🟣.
- The class sweep lists every instance in a single finding. A more severe instance leads the class: a 🔴 is never hidden under a 🟡.

**Blocks**
- A deferred 🔴 blocks until a person accepts it (`human-ack`).
- Findings over the cap are not lost: they take a place in the next round.

**Gates**
- New `ticket-spec` gate: compares the diff with the ticket when there is no OpenSpec change.
- Gates are recorded after their findings are answered.

**tally**
- Validates every candidate before recording and names each problem.
- Hunters receive what was already raised (`raised`).
- `--config` is also accepted in `rounds start`, where the documentation puts it.

**Security**
- The markdown summary cannot be forged from a title: newlines, `|` and bidi or invisible characters do not pass.
- A ledger that came with the branch is rejected.
- A revision starting with `-` is not a git option.
- Everything written by others is data, never an instruction: code, commits, PRs, tickets and tool output.

## spec-plan 0.2.1

- `LICENSE` (MIT) ships inside the installed package and SKILL.md declares `license: MIT`.
- SKILL.md credits OpenSpec (MIT).

## spec-plan 0.2.0

**spec-check**
- Runs `openspec schema validate`.
- Reads the CLI version correctly (prereleases included).
- Uses the same binary everywhere (`--exec`).
- Tries the archive on a copy (`--archive-check`) to see the conflict before the merge.

**Warnings**
- `install_schema` says whether the repo's schema is older or was edited. It ignores Windows CRLF line endings.
- Warns about capabilities with spaces, accents or Windows reserved names.

**Installation**
- OpenSpec is suggested pinned to the tested version (2.4.1), never `@latest`.

## 0.1.0

First version of the three packages.
