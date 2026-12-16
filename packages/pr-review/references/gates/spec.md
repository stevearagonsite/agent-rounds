# Gate: spec

Required when the review range carries an OpenSpec change (`rounds start
--change <name>`).

1. `python3 <skills>/spec-plan/scripts/spec_check.py --exec validate <change> --strict`
   must pass (the CLI that was checked, not whatever `openspec` is in PATH),
   and `python3 <skills>/spec-plan/scripts/spec_check.py --archive-check <change>`
   must be ok: a MODIFIED block older than the current spec is a 🔴.
2. Read the change's specs (`openspec/changes/<change>/specs/**/spec.md`).
   For every scenario, find the code that makes it hold and the test or
   recorded check that proves it. A scenario with neither is a 🔴
   candidate; with code but no test, a 🟡 candidate (`hunter: "spec"`).
3. Behavior added by the diff that no scenario describes is a 🟡 candidate:
   either the spec is missing a requirement or the code does too much.
4. Record `pass` when validation is green and no 🔴 survives the panel.
