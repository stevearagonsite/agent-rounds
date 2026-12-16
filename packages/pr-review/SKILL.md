---
name: pr-review
description: Local code review that converges before a human looks. Rounds pinned to a commit range that review only the new diff, parallel hunters (bugs, compliance, tests, silent failures, simplification), gates (security limited to diff lines, react-doctor when .tsx changed, spec check when an OpenSpec change exists), a 3-voter panel, 🔴/🟡/🟣 findings with caps, a round cap that forces a rethink, and a response for every finding. Use before opening a pull request, when asked to review a branch or a range, or when a ticket queue needs its review to converge.
---

# pr-review

Review a branch locally, in rounds, until it converges. A human only sees
the result: the summary, every finding with its response, and the gates.

Paths below are relative to this skill's folder. All state goes through
`scripts/tally.py`; the ledger lives at `.pr-review/<branch>.json` in the
repo (add `.pr-review/` to `.gitignore`).

Settings: `references/defaults.json`, overridable with
`tally.py --config <file.json>` (a JSON with a `review` key; ticket-rounds
passes its merged settings here).

## Round loop

1. **Pin the range.** Round 1: `base` is the merge-base with the target
   branch. Later rounds: `base` is the previous round's head, so the round
   sees only the new diff.
   ```sh
   python3 scripts/tally.py rounds start --base "$(git merge-base origin/<target> HEAD)" [--change <openspec-change>]
   python3 scripts/tally.py rounds start            # round 2+: previous head..HEAD
   ```
   Exit 3 means the round cap was reached: go to **Round cap**. If the branch
   was rebased or amended since the last round, `rounds start` refuses to pin
   to the old head: pass `--base` with the new merge-base (the whole branch is
   reviewed again; answered findings still count as repeats).
2. **Hunt.** Run each hunter in `references/hunters/` over the round's diff
   (`git diff <base>..<head>`). Launch one subagent per hunter if your
   harness supports subagents; otherwise run them one after another, each
   with a fresh read of its hunter file. Hunters report candidates in the
   format of [references/findings.md](references/findings.md).
3. **Gates.** Run each gate in `references/gates/` that applies and record
   it: `tally.py gate --name <gate> --result pass|fail|skipped --note "..."`.
   Every round needs its own gates, because each round sees only its diff.
   - `security-review` always; only findings on diff lines count.
   - `react-doctor` only when the review range touches `.tsx` files.
   - `spec` when the branch carries an OpenSpec change.
4. **Panel.** Every candidate goes to 3 independent voters
   ([references/panel.md](references/panel.md)). Keep the yes-vote count in
   `votes`.
5. **Tally.** Write the voted candidates to `.pr-review/candidates.json`
   (git-ignored; a stray file in the worktree is untracked work) and run
   `tally.py caps --in .pr-review/candidates.json`. It drops what the panel
   rejected, what is outside the round's diff lines, suppressed fingerprints
   and repeats of answered findings, then applies the per-severity caps.
6. **Answer every open finding.** Fix it or answer it:
   ```sh
   tally.py respond --id R1-2 --kind fixed --sha <commit> --note "..."
   tally.py respond --id R1-3 --kind false-positive --note "why"
   ```
   Kinds: `fixed`, `wontfix`, `false-positive`, `deferred` (name the
   follow-up). A 🔴 cannot be `wontfix`. Recurrent noise:
   `tally.py suppress --id R1-4 --reason "..."`.
7. **Converge or loop.** If anything was fixed, start the next round (only
   the new commits). Otherwise:
   ```sh
   python3 scripts/tally.py summary --head HEAD   # 0 converged, 1 missing gate, 2 not converged
   python3 scripts/tally.py summary --head HEAD --markdown
   ```
   `--head HEAD` fails while there are commits after the last reviewed
   round (a fix is code nobody reviewed yet): start another round.

## Round cap

`round_cap` (default 3) rounds without converging means the approach is
wrong, not the last patch. Stop fixing findings. Write down what keeps
failing and the new approach (on the ticket if there is one), then
`tally.py replan --note "<new approach>"`. The counter restarts.

## Severity and caps

🔴 `red` blocks the merge · 🟡 `yellow` should be fixed in this branch ·
🟣 `purple` optional polish. Caps (default 🔴 none, 🟡 5, 🟣 3 per round)
keep the review on what matters; findings above the cap are recorded as
`over-cap` and not shown. Details in [references/findings.md](references/findings.md).

## Done

Converged = every required gate recorded and passing on every round,
every open finding answered, no 🔴 answered with `wontfix`, and the head
you hand over is the last reviewed head. Show the
`--markdown` summary to the human; do not paste raw hunter output.

Why this skill does not wrap a public review plugin:
[references/upstream.md](references/upstream.md).
