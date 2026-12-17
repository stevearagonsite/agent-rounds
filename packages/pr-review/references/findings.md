# Findings

## Candidate format (hunters → panel → tally)

A JSON array; one object per candidate:

```json
[
  {
    "sev": "red",
    "hunter": "bugs",
    "file": "src/orders/total.ts",
    "line": 42,
    "title": "Discount applied twice when coupon and promo overlap",
    "why": "total() subtracts promo, then applyCoupon() subtracts it again",
    "suggestion": "Apply the promo once, in total()",
    "class": "double-discount",
    "instances": [{"file": "src/cart/summary.ts", "line": 17}],
    "votes": [
      {"vote": "yes", "cite": "src/orders/total.ts:42"},
      {"vote": "yes", "cite": "src/orders/total.ts:57"},
      {"vote": "no", "cite": "src/orders/total.ts:40"}
    ]
  }
]
```

- `file` is repo-relative; `line` is the line in the head commit.
- `title` is one sentence about the defect, not the fix. Title + file make
  the fingerprint, so keep titles stable across rounds.
- `class` names the kind of mistake in a few words (`pii-in-logs`,
  `sql-injection`, `unchecked-fetch`): it drives the duplicate merge and the
  class sweep. Hunters set it; reuse a class already in `tally.py raised`.
- `instances` lists other places with the same class (the sweep fills it).
- `votes` is filled by the panel: one answer per voter, each with a
  `file:line` citation ([panel.md](panel.md)). A bare number is refused.
- `tally.py caps` refuses the whole batch, naming each bad candidate by its
  index, when `sev`, `file` or `title` is missing or wrong, `votes` is not a
  list of cited answers, or `line` is not one line number (a range `12-14` is not;
  use its first line). Nothing is recorded until all candidates are valid.
  Extra fields are ignored. The input is a JSON array, or an object with a
  `findings` array.
- Before hunting, read `tally.py raised`: a defect already there keeps its
  title, so a repeat or a fix that did not hold is recognized.

## Severity

| sev | meaning | examples |
|-----|---------|----------|
| 🔴 `red` | wrong behavior, data loss, security hole, broken build, a spec scenario that does not hold | off-by-one in billing, unchecked auth, migration that drops a column in use |
| 🟡 `yellow` | will cost someone later; fix in this branch | missing test for a new branch of logic, swallowed error, misleading name in a public API |
| 🟣 `purple` | polish; take it or leave it | simpler expression, duplicated helper |

When unsure between two levels, pick the lower one. Style that a linter or
formatter would catch is never a finding.

## Statuses after `tally.py caps`

| status | meaning |
|--------|---------|
| `open` | shown; needs a response |
| `over-cap` | above the per-severity cap; waits for a free slot in a later round (then `open`, with `promoted_in`) and blocks convergence until answered |
| `rejected-by-panel` | fewer than `min_votes` yes votes |
| `out-of-scope` | not on a line this round's diff added or changed |
| `suppressed` | fingerprint on the suppress list |
| `repeat` | same fingerprint already answered in an earlier round (not as `fixed`) |
| `merged` | another instance of a class already reported this round; listed under that finding (`merged_into`) |

A finding answered `fixed` that the panel confirms again in a later round is
not a repeat: the fix did not hold, so it opens again with `reopens` set to
the earlier id. `over-cap` findings are listed under the summary table
("and N more over the cap, pending"). The next `caps` moves them into the
free slots before the round's new findings; a round with nothing new
(`caps --in` with `[]`) still moves them. You may also answer one directly
with `respond`.

## Responses

Every `open` finding gets exactly one response:

- `fixed` + `--sha` of the fixing commit (the next round reviews it).
- `false-positive` + why the code is right.
- `wontfix` + why the cost is not worth it. Not allowed for 🔴.
- `deferred` + where it is tracked (ticket key or follow-up note). A 🔴
  answered `deferred` blocks convergence like an open one until a person
  accepts it (the `human-ack` command of `tally.py`, recorded as they said it).
  The agent never runs `human-ack` on its own judgment.
