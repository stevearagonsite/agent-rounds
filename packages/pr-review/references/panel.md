# Panel of 3 voters

Hunters over-report. The panel keeps only what independent readers agree
is real.

For each candidate, three voters answer on their own, without seeing each
other's votes or the other candidates:

1. **Real?** Does the defect exist in the head commit? Read the code around
   the line, not just the hunk.
2. **Introduced here?** Was it added or changed by this round's diff?
   Pre-existing problems are out of scope (they can become a follow-up).
3. **Severity?** `red`, `yellow` or `purple` per
   [findings.md](findings.md).

A voter says yes only when the answer to 1 and 2 is yes. `votes` is the
number of yes answers. The candidate's `sev` becomes the median severity
among the yes voters.

How to run it:

- If your harness can launch subagents, launch three per candidate batch,
  each with: the candidate list, the round's diff, and this file. Ask for a
  JSON array of `{fingerprint-or-index, vote, sev}`.
- Otherwise, vote three times yourself, sequentially, re-reading the code
  for each pass and ignoring earlier passes, and pass `--panel sequential`
  to `tally.py caps`: the summary then says the panel ran sequentially.

`min_votes` (default 2) is the threshold `tally.py caps` applies.
