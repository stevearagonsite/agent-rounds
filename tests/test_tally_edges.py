"""pr-review tally: edge cases found in the critical review (each one failed before its fix)."""

import contextlib
import io
import json
import os
import subprocess
import unittest

import helpers
import tally


def finding(sev, file, line, title, votes=3):
    return {"sev": sev, "hunter": "bugs", "file": file, "line": line, "title": title, "votes": votes}


def git(repo, *args):
    return subprocess.run(["git"] + list(args), cwd=repo, check=True, capture_output=True, text=True).stdout.strip()


def run_cli(repo, *argv):
    out, err = io.StringIO(), io.StringIO()
    cwd = os.getcwd()
    os.chdir(repo)
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = tally.main(list(argv))
    finally:
        os.chdir(cwd)
    return code, out.getvalue(), err.getvalue()


class PathsTest(unittest.TestCase):
    def setUp(self):
        self.repo = helpers.git_repo(self)
        self.base = helpers.commit(self.repo, {"README": "x\n"})

    def test_unicode_and_space_file_names_are_in_scope(self):
        head = helpers.commit(self.repo, {"src/café.py": "a = 1\n", "docs/my notes.md": "hi\n"})
        files, lines = tally.diff_scope(self.base, head, cwd=self.repo)
        self.assertIn("src/café.py", files)
        self.assertIn("docs/my notes.md", files)
        self.assertEqual(lines["src/café.py"], [[1, 1]])

    def test_dot_slash_and_backslash_paths_match_the_diff(self):
        led = tally.Ledger(os.path.join(helpers.tempdir(self), "l.json"))
        led.start_round("b", "h", files=["src/a.py"], lines={"src/a.py": [[1, 10]]})
        added = led.apply_caps([finding("red", "./src/a.py", 3, "one"), finding("red", "src\\a.py", 4, "two")])
        self.assertEqual([f["status"] for f in added], ["open", "open"])
        self.assertEqual({f["file"] for f in added}, {"src/a.py"})


class RebaseTest(unittest.TestCase):
    def test_round_after_a_rebase_needs_an_explicit_base(self):
        repo = helpers.git_repo(self)
        base = helpers.commit(repo, {"app.py": "a = 1\n"})
        git(repo, "checkout", "-q", "-b", "feat")
        helpers.commit(repo, {"feature.py": "f = 1\n"})
        ledger = os.path.join(helpers.tempdir(self), "l.json")
        code, _, err = run_cli(repo, "--ledger", ledger, "rounds", "start", "--base", base)
        self.assertEqual(code, 0, err)
        git(repo, "checkout", "-q", "main")
        helpers.commit(repo, {"upstream.py": "u = 1\n"})
        git(repo, "checkout", "-q", "feat")
        git(repo, "rebase", "-q", "main")
        code, _, err = run_cli(repo, "--ledger", ledger, "rounds", "start")
        self.assertEqual(code, tally.EXIT_USAGE)
        self.assertIn("rebase", err)
        with open(ledger, encoding="utf-8") as fh:
            self.assertEqual(len(json.load(fh)["rounds"]), 1)
        mb = git(repo, "merge-base", "main", "HEAD")
        code, _, err = run_cli(repo, "--ledger", ledger, "rounds", "start", "--base", mb)
        self.assertEqual(code, 0, err)


class ConvergenceTest(unittest.TestCase):
    def setUp(self):
        self.led = tally.Ledger(os.path.join(helpers.tempdir(self), "l.json"))
        self.led.data["config"]["gates"] = {}
        self.led.start_round("b0", "h1", files=["a.py"], lines={"a.py": [[1, 100]]})

    def test_summary_fails_when_head_moved_after_the_last_round(self):
        self.assertTrue(self.led.summary(head="h1")["converged"])
        s = self.led.summary(head="h2")
        self.assertFalse(s["converged"])
        self.assertEqual(s["head_unreviewed"], "h2")
        self.assertEqual(s["exit"], tally.EXIT_NOT_CONVERGED)

    def test_cli_summary_head_checks_the_real_head(self):
        repo = helpers.git_repo(self)
        base = helpers.commit(repo, {"a.py": "a = 1\n"})
        helpers.commit(repo, {"a.py": "a = 2\n"})
        cfg = os.path.join(helpers.tempdir(self), "cfg.json")
        with open(cfg, "w") as fh:
            json.dump({"review": {"gates": {g: {"required": "never"} for g in ("security-review", "react-doctor",
                                                                                 "spec")}}}, fh)
        ledger = os.path.join(helpers.tempdir(self), "l.json")
        self.assertEqual(run_cli(repo, "--ledger", ledger, "--config", cfg, "rounds", "start", "--base", base)[0], 0)
        self.assertEqual(run_cli(repo, "--ledger", ledger, "summary", "--head", "HEAD")[0], 0)
        helpers.commit(repo, {"a.py": "a = 3\n"}, "fix after the last round")
        code, out, _ = run_cli(repo, "--ledger", ledger, "summary", "--head", "HEAD")
        self.assertEqual(code, tally.EXIT_NOT_CONVERGED)
        self.assertIn("head_unreviewed", out)

    def test_a_fixed_finding_that_comes_back_is_reopened(self):
        f = self.led.apply_caps([finding("red", "a.py", 5, "Total is wrong")])[0]
        self.led.respond(f["id"], "fixed", "patched", sha="h2")
        self.led.start_round(head="h2", files=["a.py"], lines={"a.py": [[5, 6]]})
        again = self.led.apply_caps([finding("red", "a.py", 5, "Total is wrong")])[0]
        self.assertEqual(again["status"], "open")
        self.assertEqual(again.get("reopens"), f["id"])

    def test_answered_as_false_positive_stays_a_repeat(self):
        f = self.led.apply_caps([finding("yellow", "a.py", 5, "Odd name")])[0]
        self.led.respond(f["id"], "false-positive", "it is fine")
        self.led.start_round(head="h2", files=["a.py"], lines={"a.py": [[5, 6]]})
        self.assertEqual(self.led.apply_caps([finding("yellow", "a.py", 5, "Odd name")])[0]["status"], "repeat")

    def test_markdown_lists_findings_over_the_cap(self):
        self.led.data["config"]["caps"] = {"red": None, "yellow": 1, "purple": 0}
        self.led.apply_caps([finding("yellow", "a.py", 1, "first"), finding("yellow", "a.py", 2, "second"),
                             finding("purple", "a.py", 3, "polish")])
        md = tally.render_markdown(self.led, self.led.summary())
        self.assertIn("second", md)
        self.assertIn("polish", md)
        self.assertIn("over the cap", md)


if __name__ == "__main__":
    unittest.main()
