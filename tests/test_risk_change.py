"""Medium and high risk need a validated OpenSpec change, judged on the real diff at stamp time."""

import json
import os
import subprocess
import unittest

import helpers
import journal
import quality_stamp as qs
import tally


def git(repo, *args):
    return subprocess.run(["git"] + list(args), cwd=repo, check=True, capture_output=True, text=True).stdout.strip()


def write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(data if isinstance(data, str) else json.dumps(data))


class RiskNeedsChangeTest(unittest.TestCase):
    def setUp(self):
        self.repo = helpers.git_repo(self)
        write(os.path.join(self.repo, ".gitignore"), ".ticket-rounds/*\n!.ticket-rounds/config.json\n"
                                                     "!.ticket-rounds/extensions/\n.pr-review/\n")
        write(os.path.join(self.repo, ".ticket-rounds", "config.json"), {"tracker": {"adapter": "github-issues"}})
        write(os.path.join(self.repo, ".ticket-rounds", "extensions", "risk-tiers.json"),
              {"default": "low", "rules": [{"tier": "high", "lane": "infra", "paths": ["migrations/**"]}]})
        helpers.commit(self.repo, {"src/app.py": "a = 1\n"}, "base")
        git(self.repo, "checkout", "-q", "-b", "feat/K-1")
        self.db = os.path.join(helpers.tempdir(self), "j.sqlite")
        j = journal.Journal(self.db)
        j.add("K-1", tier="low", lane="fix")
        j.close()

    def stamp(self, change=None):
        sha = git(self.repo, "rev-parse", "HEAD")
        summary = {"head": sha, "converged": True, "change": change}
        return qs.stamp(self.repo, "HEAD", summary, [("tests", "true")], key="K-1", db=self.db)

    def test_low_risk_needs_no_change(self):
        helpers.commit(self.repo, {"src/app.py": "a = 2\n"}, "low fix")
        data = self.stamp()
        self.assertTrue(data["ok"], data["reasons"])
        self.assertEqual(data["risk"]["tier"], "low")

    def test_a_fix_that_touches_a_migration_becomes_high_and_needs_a_change(self):
        helpers.commit(self.repo, {"src/app.py": "a = 2\n"}, "round 1")
        self.assertTrue(self.stamp()["ok"])
        helpers.commit(self.repo, {"migrations/001.sql": "alter table t add c int;\n"}, "round 2 fix")
        data = self.stamp()
        self.assertFalse(data["ok"])
        self.assertEqual(data["risk"]["tier"], "high")
        self.assertTrue(any("OpenSpec change" in r for r in data["reasons"]), data["reasons"])

    def test_the_change_must_be_in_the_commit(self):
        helpers.commit(self.repo, {"migrations/001.sql": "x\n"}, "high")
        data = self.stamp(change="add-column")
        self.assertFalse(data["ok"])
        self.assertTrue(any("add-column" in r for r in data["reasons"]), data["reasons"])
        helpers.commit(self.repo, {"openspec/changes/add-column/tracker.md": "# Tracker\n"}, "spec")
        data = self.stamp(change="add-column")
        self.assertTrue(data["ok"], data["reasons"])

    def test_journal_tier_is_a_floor(self):
        j = journal.Journal(self.db)
        j.set("K-1", tier="medium")
        j.close()
        helpers.commit(self.repo, {"src/app.py": "a = 2\n"}, "small")
        data = self.stamp()
        self.assertFalse(data["ok"])
        self.assertEqual(data["risk"]["tier"], "medium")


class SummaryCarriesChangeTest(unittest.TestCase):
    def test_summary_names_the_change(self):
        led = tally.Ledger(os.path.join(helpers.tempdir(self), "l.json"))
        led.data["config"]["gates"] = {}
        led.start_round("b", "h", change="add-column", files=["a.py"], lines={"a.py": [[1, 2]]})
        self.assertEqual(led.summary()["change"], "add-column")


class DocsUseTheCheckedCliTest(unittest.TestCase):
    def test_stamp_command_checks_risk_and_runs_the_checked_cli(self):
        with open(os.path.join(helpers.TICKET, "references", "workflow.md"), encoding="utf-8") as fh:
            text = fh.read()
        stamp = text.split("quality_stamp.py stamp", 1)[1].split("```", 1)[0]
        self.assertIn("--key KEY", stamp)
        self.assertIn("spec_check.py", stamp)
        self.assertIn("--exec validate --all --strict", stamp)
        self.assertNotIn('openspec="openspec ', text)

    def test_skill_says_the_queue_takes_only_assigned_tickets(self):
        with open(os.path.join(helpers.TICKET, "SKILL.md"), encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn("only takes tickets already assigned", text)
        self.assertIn("never\n  removes labels", text)


if __name__ == "__main__":
    unittest.main()
