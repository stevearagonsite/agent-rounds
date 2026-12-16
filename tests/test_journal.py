import json
import os
import subprocess
import unittest

import helpers
import journal
import metrics
from fake_tracker import FakeTracker

STATES = {"ready": ["Todo"], "in_progress": "In Progress", "in_review": "In Review", "done": "Done",
          "blocked": "Blocked"}


class JournalTest(unittest.TestCase):
    def setUp(self):
        self.dir = helpers.tempdir(self)
        self.db = os.path.join(self.dir, ".ticket-rounds", "journal.sqlite")
        self.j = journal.Journal(self.db)
        self.addCleanup(self.j.close)

    def test_lifecycle_and_events(self):
        self.j.add("ABC-1", "Greet by name", "medium", "feature")
        self.j.set("ABC-1", state="implementing", slot="1", branch="feature/ABC-1-greet")
        t = self.j.get("ABC-1")
        self.assertEqual((t["state"], t["slot"], t["branch"]), ("implementing", 1, "feature/ABC-1-greet"))
        kinds = [e["kind"] for e in self.j.events("ABC-1")]
        self.assertEqual(kinds, ["added", "set"])

    def test_rejects_bad_input(self):
        self.j.add("ABC-1")
        with self.assertRaises(journal.JournalError):
            self.j.add("ABC-1")
        with self.assertRaises(journal.JournalError):
            self.j.set("ABC-1", state="flying")
        with self.assertRaises(journal.JournalError):
            self.j.set("ABC-1", colour="blue")
        with self.assertRaises(journal.JournalError):
            self.j.set("NOPE-1", state="queued")

    def test_survives_reopen(self):
        self.j.add("ABC-1", "x")
        self.j.close()
        again = journal.Journal(self.db)
        self.addCleanup(again.close)
        self.assertEqual(again.get("ABC-1")["title"], "x")

    def test_resume_lists_next_steps(self):
        self.j.add("A-1")
        self.j.add("A-2")
        self.j.set("A-2", state="blocked", blocked_reason="needs a product decision")
        self.j.add("A-3")
        self.j.set("A-3", state="closed")
        plan = {p["key"]: p for p in self.j.resume()}
        self.assertEqual(set(plan), {"A-1", "A-2"})
        self.assertIn("needs a product decision", plan["A-2"]["next"])


class SharedRootTest(unittest.TestCase):
    def test_worktrees_share_the_journal(self):
        repo = helpers.git_repo(self)
        helpers.commit(repo, {"a.txt": "a\n"})
        wt = os.path.join(helpers.tempdir(self), "wt")
        subprocess.run(["git", "worktree", "add", "-q", "-b", "feature/x", wt], cwd=repo, check=True)
        self.assertEqual(os.path.realpath(journal.default_path(wt)), os.path.realpath(journal.default_path(repo)))
        self.assertEqual(os.path.realpath(journal.shared_root(wt)), os.path.realpath(repo))
        sub_dir = os.path.join(repo, "nested")
        os.makedirs(sub_dir)
        self.assertEqual(os.path.realpath(journal.shared_root(sub_dir)), os.path.realpath(repo))

    def test_outside_git(self):
        d = helpers.tempdir(self)
        self.assertEqual(journal.shared_root(d), os.path.abspath(d))


class ReconcileTest(unittest.TestCase):
    def setUp(self):
        self.dir = helpers.tempdir(self)
        self.j = journal.Journal(os.path.join(self.dir, "j.sqlite"))
        self.addCleanup(self.j.close)
        self.tracker = FakeTracker()
        for key in ("T-1", "T-2", "T-3", "T-4", "T-5"):
            self.tracker.seed(key, "ticket %s" % key, state="In Review")
            self.j.add(key)
        self.j.set("T-1", state="ready", branch="b/T-1", pr_number=11, pr_state="OPEN")
        self.j.set("T-2", state="reviewing", branch="b/T-2", worktree=os.path.join(self.dir, "missing-wt"))
        self.j.set("T-3", state="ready", branch="b/T-3", pr_number=13, pr_state="OPEN")
        self.j.set("T-4", state="merged", branch="b/T-4", pr_number=14, pr_state="MERGED")
        self.j.set("T-5", state="implementing", branch="b/T-5")
        self.tracker.set_state("T-4", "Done")
        self.tracker.set_state("T-5", "Done")
        self.prs = [
            {"number": 11, "headRefName": "b/T-1", "state": "MERGED", "mergedAt": "2026-12-01T00:00:00Z"},
            {"number": 12, "headRefName": "b/T-2", "state": "OPEN"},
            {"number": 13, "headRefName": "b/T-3", "state": "CLOSED"},
            {"number": 14, "headRefName": "b/T-4", "state": "MERGED"},
        ]

    def test_dry_run_reports_drift_without_writing(self):
        plan = {p["key"]: p for p in self.j.resume(True, self.tracker.snapshot(), self.prs, STATES)}
        self.assertIn("pull request #11 was merged", plan["T-1"]["drift"])
        self.assertTrue(any("worktree missing" in d for d in plan["T-2"]["drift"]))
        self.assertTrue(any("would set" in d and '"pr_number": 12' in d for d in plan["T-2"]["drift"]))
        self.assertTrue(any("closed without merge" in d for d in plan["T-3"]["drift"]))
        self.assertTrue(any("would set" in d and '"closed"' in d for d in plan["T-4"]["drift"]))
        self.assertTrue(any("nothing was merged" in d for d in plan["T-5"]["drift"]))
        self.assertEqual(self.j.get("T-1")["state"], "ready", "dry run must not write")

    def test_apply_writes_safe_corrections(self):
        self.j.resume(True, self.tracker.snapshot(), self.prs, STATES, apply=True)
        self.assertEqual(self.j.get("T-1")["state"], "merged")
        self.assertEqual(self.j.get("T-2")["pr_number"], 12)
        self.assertEqual(self.j.get("T-3")["state"], "ready", "closed PR is for a human to decide")
        self.assertEqual(self.j.get("T-3")["pr_state"], "CLOSED")
        self.assertEqual(self.j.get("T-4")["state"], "closed")
        self.assertEqual(self.j.get("T-5")["state"], "implementing", "tracker-only 'done' is not trusted")

    def test_merged_and_done_in_one_pass(self):
        self.tracker.set_state("T-1", "Done")
        self.j.resume(True, self.tracker.snapshot(), self.prs, STATES, apply=True)
        self.assertEqual(self.j.get("T-1")["state"], "closed")

    def test_cli_resume_reconcile(self):
        snap = os.path.join(self.dir, "snap.json")
        prs = os.path.join(self.dir, "prs.json")
        states = os.path.join(self.dir, "states.json")
        for path, data in ((snap, self.tracker.snapshot()), (prs, self.prs), (states, STATES)):
            with open(path, "w") as fh:
                json.dump(data, fh)
        db = ["--db", self.j.path]
        with helpers.quiet() as (out, _):
            code = journal.main(db + ["resume", "--reconcile", "--tracker-snapshot", snap, "--gh-snapshot", prs,
                                      "--states-json", states, "--json"])
        self.assertEqual(code, 0)
        self.assertEqual(len(json.loads(out.getvalue())), 5)
        with helpers.quiet():
            self.assertEqual(journal.main(db + ["resume", "--reconcile"]), 1, "reconcile needs a snapshot")


class MetricsTest(unittest.TestCase):
    def test_lead_time_rounds_and_convergence(self):
        d = helpers.tempdir(self)
        j = journal.Journal(os.path.join(d, "j.sqlite"))
        self.addCleanup(j.close)
        j.add("M-1", tier="low")
        j.add("M-2", tier="high")
        j.db.execute("UPDATE events SET ts = '2026-12-01T10:00:00+00:00' WHERE kind = 'added'")
        j.db.commit()
        j.event("M-1", "review_round", {"round": 1, "red": 0, "yellow": 1, "purple": 2})
        j.event("M-1", "state", {"state": "merged"}, ts="2026-12-01T16:00:00+00:00")
        j.event("M-2", "review_round", {"round": 1, "red": 1})
        j.event("M-2", "review_round", {"round": 2, "red": 0})
        j.event("M-2", "replan", {"note": "x"})
        m = metrics.compute(j.list(), j.events())
        rows = {r["key"]: r for r in m["tickets"]}
        self.assertEqual(rows["M-1"]["lead_time_h"], 6.0)
        self.assertEqual(rows["M-2"]["rounds"], 2)
        self.assertEqual(m["summary"]["first_round_convergence"], 0.5)
        self.assertEqual(m["summary"]["findings"], {"red": 1, "yellow": 1, "purple": 2})
        self.assertEqual(m["summary"]["replans"], 1)


if __name__ == "__main__":
    unittest.main()
