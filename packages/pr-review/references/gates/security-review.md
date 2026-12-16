# Gate: security-review

Required on every round's final head.

1. If your harness ships a security review command or skill, run it on the
   review range. Otherwise review the diff yourself with this list:
   injection (SQL, shell, template, path), authentication and authorization
   on new entry points, secrets in code, config or logs, unsafe
   deserialization, SSRF and open redirects, missing input validation at
   trust boundaries, dependency additions with known advisories.
2. Keep only findings on lines the round's diff added or changed. Feed them
   to `tally.py caps` with `hunter: "security-review"`; the tally drops
   anything outside the diff lines.
3. Record the gate after the round's findings are answered:
   - `pass` when no 🔴 security finding of the round is open without a
     `fixed` response;
   - `fail` while one is; once it is fixed, record `pass` again on that
     round with `--round N`;
   - `skipped` is not allowed for this gate.

```sh
python3 <skills>/pr-review/scripts/tally.py gate --name security-review --result pass --note "no findings on diff lines"
```
