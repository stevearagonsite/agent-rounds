import json
import os
import unittest

import helpers
import tally


def finding(sev, file, line, title, votes=3, hunter="bugs"):
    return {"sev": sev, "hunter": hunter, "file": file, "line": line, "title": title, "votes": votes}


class ParseDiffTest(unittest.TestCase):
    def test_ranges_and_header_like_content(self):
        text = "\n".join([
            "diff --git a/a.py b/a.py",
            "--- a/a.py",
            "+++ b/a.py",
            "@@ -1,0 +2,3 @@",
            "+x",
            "+--- not a header",
            "+++ also not a header",
            "@@ -10 +13 @@",
            "-old",
            "+new",
            "diff --git a/gone.py b/gone.py",
            "--- a/gone.py",
            "+++ /dev/null",
            "@@ -1,2 +0,0 @@",
            "--- removed line that looks like a header",
            "-bye",
            "diff --git a/new.tsx b/new.tsx",
            "--- /dev/null",
            "+++ b/new.tsx",
            "@@ -0,0 +1 @@",
            "+export const A = 1",
        ])
        files, lines = tally.parse_unified_zero(text)
        self.assertEqual(files, ["a.py", "gone.py", "new.tsx"])
        self.assertEqual(lines["a.py"], [[2, 4], [13, 13]])
        self.assertEqual(lines["gone.py"], [])
        self.assertEqual(lines["new.tsx"], [[1, 1]])


class LedgerTest(unittest.TestCase):
    def setUp(self):
        self.dir = helpers.tempdir(self)
        self.path = os.path.join(self.dir, "ledger.json")
        self.led = tally.Ledger(self.path)
        self.scope = (["src/a.py", "src/b.py"], {"src/a.py": [[1, 50]], "src/b.py": [[10, 20]]})

    def start(self, base="b0", head="h1", **kw):
        files, lines = kw.pop("scope", self.scope)
        return self.led.start_round(base, head, files=files, lines=lines, **kw)

    def test_round_pinning_uses_previous_head(self):
        self.start("base", "h1")
        rnd = self.led.start_round(head="h2", files=[], lines={})
        self.assertEqual((rnd["n"], rnd["base"], rnd["head"]), (2, "h1", "h2"))

    def test_empty_range_is_refused(self):
        self.start("base", "h1")
        with self.assertRaises(tally.TallyError) as ctx:
            self.led.start_round(head="h1", files=[], lines={})
        self.assertIn("nothing new to review", str(ctx.exception))
        self.assertEqual(len(self.led.rounds), 1, "a refused round does not count toward the cap")

    def test_bad_input_file_is_a_clean_error(self):
        self.start()
        self.led.save()
        with helpers.quiet() as (_, err):
            code = tally.main(["--ledger", self.path, "caps", "--in", os.path.join(self.dir, "missing.json")])
        self.assertEqual(code, tally.EXIT_USAGE)
        self.assertIn("cannot read input", err.getvalue())

    def test_first_round_needs_base(self):
        with self.assertRaises(tally.TallyError):
            self.led.start_round(head="h1", files=[], lines={})

    def test_round_cap_forces_replan(self):
        for i in range(3):
            self.start("b%d" % i, "h%d" % i)
        with self.assertRaises(tally.TallyError) as ctx:
            self.start("b3", "h3")
        self.assertEqual(ctx.exception.code, tally.EXIT_ROUND_CAP)
        self.led.replan("split the parser from the renderer")
        self.assertEqual(self.start("b3", "h3")["n"], 4)

    def test_caps_panel_scope_and_dedupe(self):
        self.start()
        added = self.led.apply_caps([
            finding("yellow", "src/a.py", 5, "Y1"),
            finding("yellow", "src/a.py", 6, "Y2"),
            finding("red", "src/a.py", 7, "R1", votes=2),
            finding("purple", "src/a.py", 8, "P1", votes=1),
            finding("yellow", "src/b.py", 99, "outside diff lines"),
            finding("yellow", "src/other.py", 1, "file not in diff"),
            finding("yellow", "src/a.py", 9, "Y1"),
        ])
        status = {f["title"]: f["status"] for f in added}
        self.assertEqual(status["R1"], "open")
        self.assertEqual(status["P1"], "rejected-by-panel")
        self.assertEqual(status["outside diff lines"], "out-of-scope")
        self.assertEqual(status["file not in diff"], "out-of-scope")
        self.assertEqual(len(added), 6, "duplicate fingerprint must be dropped")
        self.assertEqual(added[0]["sev"], "red", "red is processed first")

    def test_caps_per_severity(self):
        self.led.data["config"]["caps"] = {"red": None, "yellow": 2, "purple": 0}
        self.start()
        added = self.led.apply_caps([finding("yellow", "src/a.py", i, "Y%d" % i, votes=2 + (i == 3))
                                     for i in range(1, 5)] + [finding("purple", "src/a.py", 1, "P")])
        by_title = {f["title"]: f["status"] for f in added}
        self.assertEqual(by_title["Y3"], "open", "highest votes kept first")
        self.assertEqual(sorted(by_title.values()).count("open"), 2)
        self.assertEqual(by_title["P"], "over-cap")

    def test_suppress_and_repeat(self):
        self.start()
        first = self.led.apply_caps([finding("yellow", "src/a.py", 3, "noisy"),
                                     finding("yellow", "src/a.py", 4, "real")])
        fp = self.led.suppress("known false alarm", fid=first[0]["id"])
        self.assertEqual(self.led.find(first[0]["id"])["status"], "suppressed")
        self.led.respond(first[1]["id"], "deferred", "follow-up ABC-9")
        self.led.start_round(head="h2", files=["src/a.py"], lines={"src/a.py": [[1, 10]]})
        again = self.led.apply_caps([finding("yellow", "src/a.py", 3, "noisy"),
                                     finding("yellow", "src/a.py", 5, "real")])
        self.assertEqual([f["status"] for f in again], ["suppressed", "repeat"])
        self.assertTrue(fp)

    def test_response_rules(self):
        self.start()
        f = self.led.apply_caps([finding("red", "src/a.py", 1, "boom")])[0]
        with self.assertRaises(tally.TallyError):
            self.led.respond(f["id"], "fixed", "done")  # no sha
        with self.assertRaises(tally.TallyError):
            self.led.respond(f["id"], "ignored", "x")
        with self.assertRaises(tally.TallyError):
            self.led.respond(f["id"], "wontfix", "  ")

    def test_summary_exit_codes(self):
        self.start(scope=(["ui/App.tsx"], {"ui/App.tsx": [[1, 5]]}))
        s = self.led.summary()
        self.assertEqual(s["exit"], tally.EXIT_MISSING_GATE)
        self.assertEqual(s["missing_gates"], ["R1:react-doctor", "R1:security-review"])
        self.led.gate("security-review", "pass")
        self.led.gate("react-doctor", "pass")
        self.assertEqual(self.led.summary()["exit"], tally.EXIT_OK)
        red = self.led.apply_caps([finding("red", "ui/App.tsx", 2, "hook in a loop")])[0]
        self.assertEqual(self.led.summary()["exit"], tally.EXIT_NOT_CONVERGED)
        self.led.respond(red["id"], "wontfix", "later")
        s = self.led.summary()
        self.assertEqual((s["exit"], s["red_wontfix"]), (tally.EXIT_NOT_CONVERGED, [red["id"]]))
        self.led.respond(red["id"], "fixed", "moved out of the loop", sha="def456")
        self.led.gate("react-doctor", "skipped", "no network")
        self.assertEqual(self.led.summary()["exit"], tally.EXIT_NOT_CONVERGED, "skipped required gate blocks")

    def test_every_round_needs_its_own_gates(self):
        self.start("b", "h1", scope=(["ui/App.tsx"], {"ui/App.tsx": [[1, 5]]}))
        self.led.start_round(head="h2", files=["api.py"], lines={"api.py": [[1, 2]]})
        self.led.gate("security-review", "pass")
        s = self.led.summary()
        self.assertEqual(s["missing_gates"], ["R1:react-doctor", "R1:security-review"])
        self.assertEqual(s["exit"], tally.EXIT_MISSING_GATE)
        self.led.gate("security-review", "pass", round_n=1)
        self.led.gate("react-doctor", "fail", "hooks rule", round_n=1)
        s = self.led.summary()
        self.assertEqual((s["exit"], s["failed_gates"]), (tally.EXIT_NOT_CONVERGED, ["R1:react-doctor=fail"]))
        self.led.gate("react-doctor", "pass", round_n=1)
        self.assertEqual(self.led.summary()["exit"], tally.EXIT_OK, "round 2 has no .tsx, so no react-doctor")
        with self.assertRaises(tally.TallyError):
            self.led.gate("security-review", "pass", round_n=9)

    def test_spec_gate_required_with_change(self):
        self.start(change="add-greeting", scope=(["a.py"], {"a.py": [[1, 1]]}))
        self.assertIn("R1:spec", self.led.summary()["missing_gates"])

    def test_cli_roundtrip_and_markdown(self):
        scope = os.path.join(self.dir, "scope.json")
        cand = os.path.join(self.dir, "cand.json")
        with open(scope, "w") as fh:
            json.dump({"files": ["src/a.py"], "lines": {"src/a.py": [[1, 9]]}}, fh)
        with open(cand, "w") as fh:
            cited = dict(finding("yellow", "src/a.py", 2, "swallowed error", hunter="silent-failures"),
                         votes=[{"vote": "yes", "cite": "src/a.py:2"}] * 3)
            json.dump([cited], fh)
        base = ["--ledger", self.path]
        with helpers.quiet() as (out, _):
            self.assertEqual(tally.main(base + ["rounds", "start", "--base", "b", "--head", "h",
                                                "--scope-json", scope]), 0)
            self.assertEqual(tally.main(base + ["caps", "--in", cand]), 0)
            self.assertEqual(tally.main(base + ["summary"]), tally.EXIT_MISSING_GATE)
            tally.main(base + ["gate", "--name", "security-review", "--result", "pass"])
            self.assertEqual(tally.main(base + ["summary"]), tally.EXIT_NOT_CONVERGED)
            tally.main(base + ["respond", "--id", "R1-1", "--kind", "fixed", "--sha", "0123456789ab",
                               "--note", "re-raised"])
            self.assertEqual(tally.main(base + ["summary", "--markdown"]), 0)
        text = out.getvalue()
        self.assertIn("| R1-1 | 🟡 | src/a.py:2 | swallowed error | fixed 012345678: re-raised |", text)

    def test_config_override(self):
        cfg = os.path.join(self.dir, "review.json")
        with open(cfg, "w") as fh:
            json.dump({"review": {"round_cap": 1, "gates": {"react-doctor": {"required": "never"}}}}, fh)
        led = tally.Ledger(os.path.join(self.dir, "other.json"), cfg)
        self.assertEqual(led.cfg["round_cap"], 1)
        self.assertEqual(led.cfg["caps"]["yellow"], 5, "defaults still apply")
        led.start_round("b", "h", files=["x.tsx"], lines={})
        self.assertEqual(led.required_gates(), ["security-review"])


class GitScopeTest(unittest.TestCase):
    def test_rounds_start_reads_git(self):
        repo = helpers.git_repo(self)
        base = helpers.commit(repo, {"a.py": "one\ntwo\n"})
        head = helpers.commit(repo, {"a.py": "one\nTWO\nthree\n", "b.tsx": "x\n"})
        led = tally.Ledger(os.path.join(repo, ".pr-review", "main.json"))
        rnd = led.start_round(base[:7], "HEAD", cwd=repo)
        self.assertEqual((rnd["base"], rnd["head"]), (base, head), "range is pinned to full SHAs")
        self.assertEqual(sorted(rnd["files"]), ["a.py", "b.tsx"])
        with self.assertRaises(tally.TallyError):
            led.start_round(cwd=repo)
        self.assertEqual(rnd["lines"]["a.py"], [[2, 3]])


if __name__ == "__main__":
    unittest.main()
