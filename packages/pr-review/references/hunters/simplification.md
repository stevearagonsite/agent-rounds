# Hunter: simplification

Find changed code that could be clearly simpler with the same behavior.

Look for:
- duplication of logic that already exists in the codebase (name the
  existing function);
- abstractions with a single caller and no reason to exist yet;
- nested conditionals that flatten with an early return;
- dead code, unused parameters and flags introduced by this diff;
- hand-rolled versions of standard library functions.

Only report when the simpler version is obviously equivalent; include it in
`suggestion`. These are 🟣 unless the complexity hides a bug (then it is
the bugs hunter's finding).

Output: candidates per [../findings.md](../findings.md), `hunter: "simplification"`.
