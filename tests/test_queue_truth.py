"""The journal tells the truth: PRs beyond the first page, tracker outages, changed tickets, leftovers."""

import contextlib
import io
import json
import os
import subprocess
import unittest
from unittest import mock

import helpers
import journal
import quality_stamp as qs
import tally

FAKE_GH = r'''#!/usr/bin/env python3
import json, os, sys
prs = json.load(open(os.environ["FAKE_GH_PRS"]))
args = sys.argv[1:]
if args[:2] != ["pr", "list"]:
    sys.exit(1)
limit = int(args[args.index("--limit") + 1]) if "--limit" in args else 30
head = args[args.index("--head") + 1] if "--head" in args else None
rows = sorted(prs, key=lambda p: -p["number"])
if head:
    rows = [p for p in rows if p["headRefName"] == head]
print(json.dumps(rows[:limit]))
'''


def git(repo, *args):
    return subprocess.run(["git"] + list(args), cwd=repo, check=True, capture_output=True, text=True).stdout.strip()


class ManyPullRequestsTest(unittest.TestCase):
    def test_an_old_pull_request_is_not_false_drift(self):
        d = helpers.tempdir(self)
        prs = [{"number": n, "headRefName": "feat/other-%d" % n, "state": "MERGED", "mergedAt": "x",
                "headRefOid": "a"} for n in range(2, 252)]
        prs.append({"number": 1, "headRefName": "feat/K-1", "state": "OPEN", "mergedAt": None, "headRefOid": "b"})
        with open(os.path.join(d, "prs.json"), "w") as fh:
            json.dump(prs, fh)
        with open(os.path.join(d, "gh"), "w") as fh:
            fh.write(FAKE_GH)
        os.chmod(os.path.join(d, "gh"), 0o755)
        j = journal.Journal(os.path.join(d, "j.sqlite"))
        self.addCleanup(j.close)
        j.add("K-1")
        j.set("K-1", state="ready", branch="feat/K-1", pr_number=1, pr_state="OPEN")
        env = {"PATH": d + os.pathsep + os.environ["PATH"], "FAKE_GH_PRS": os.path.join(d, "prs.json")}
        with mock.patch.dict(os.environ, env):
            prs_seen = journal._gh_prs([t["branch"] for t in j.list() if t.get("branch")])
        plan = j.resume(reconcile=True, prs=prs_seen)
        self.assertEqual(plan[0]["drift"], [])


class TrackerOutageTest(unittest.TestCase):
    def test_a_tracker_that_did_not_answer_is_not_not_found(self):
        j = journal.Journal(os.path.join(helpers.tempdir(self), "j.sqlite"))
        self.addCleanup(j.close)
        j.add("K-2")
        j.set("K-2", state="implementing")
        plan = j.resume(reconcile=True, tracker={"K-2": {"error": "timeout after 3 tries"}})
        drift = " ".join(plan[0]["drift"])
        self.assertIn("did not answer", drift)
        self.assertNotIn("not found", drift)


class TicketChangedTest(unittest.TestCase):
    def test_a_ticket_edited_after_triage_is_noticed(self):
        d = helpers.tempdir(self)
        ticket = os.path.join(d, "ticket.json")
        with open(ticket, "w") as fh:
            json.dump({"key": "K-5", "title": "t", "description": "show 0 for an empty cart"}, fh)
        db = os.path.join(d, "j.sqlite")
        with helpers.quiet():
            self.assertEqual(journal.main(["--db", db, "add", "K-5", "--ticket-file", ticket]), 0)
            self.assertEqual(journal.main(["--db", db, "check-ticket", "K-5", "--ticket-file", ticket]), 0)
        with open(ticket, "w") as fh:
            json.dump({"key": "K-5", "title": "t", "description": "show 0 and hide the pay button"}, fh)
        with helpers.quiet():
            self.assertEqual(journal.main(["--db", db, "check-ticket", "K-5", "--ticket-file", ticket]), 3)
        j = journal.Journal(db)
        self.addCleanup(j.close)
        self.assertTrue(any(e["kind"] == "ticket_changed" for e in j.events("K-5")))


class LeftoversTest(unittest.TestCase):
    def setUp(self):
        self.repo = helpers.git_repo(self)
        with open(os.path.join(self.repo, ".gitignore"), "w") as fh:
            fh.write(".ticket-rounds/\n")
        self.sha = helpers.commit(self.repo, {"a.py": "x = 1\n"})

    def test_stamps_of_a_closed_ticket_are_pruned(self):
        summary = {"head": self.sha, "converged": True}
        db = os.path.join(helpers.tempdir(self), "j.sqlite")
        j = journal.Journal(db)
        j.add("K-1", tier="low")
        j.close()
        with mock.patch.dict(os.environ, {}):
            qs.stamp(self.repo, "HEAD", summary, [], key="K-1", db=db)
        stamps = os.path.join(self.repo, ".ticket-rounds", "stamps")
        self.assertEqual(len(os.listdir(stamps)), 1)
        with helpers.quiet():
            self.assertEqual(qs.main(["--repo", self.repo, "prune", "--key", "K-1"]), 0)
        self.assertEqual(os.listdir(stamps), [])

    def test_closed_ticket_with_its_worktree_still_on_disk_is_drift(self):
        wt = os.path.join(helpers.tempdir(self), "wt")
        git(self.repo, "worktree", "add", "-q", "-b", "feat/K-3", wt)
        j = journal.Journal(os.path.join(helpers.tempdir(self), "j.sqlite"))
        self.addCleanup(j.close)
        j.add("K-3")
        j.set("K-3", state="closed", worktree=wt, branch="feat/K-3")
        plan = j.resume(reconcile=True, prs=[])
        self.assertTrue(any("worktree" in d for item in plan for d in item["drift"]), plan)


class SlotClaimTest(unittest.TestCase):
    """Two slot processes started together both took slot 1 in the end-to-end run."""

    def test_parallel_claims_never_share_a_slot(self):
        d = helpers.tempdir(self)
        db = os.path.join(d, "j.sqlite")
        j = journal.Journal(db)
        keys = ["Q-%d" % n for n in range(1, 7)]
        for k in keys:
            j.add(k)
        j.close()
        script = os.path.join(helpers.TICKET, "scripts", "journal.py")
        procs = [subprocess.Popen(["python3", script, "--db", db, "claim", k, "--slots", "2"],
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for k in keys]
        results = [(p.wait(), p.stdout.read().strip()) for p in procs]
        won = sorted(out for code, out in results if code == 0)
        self.assertEqual(won, ["1", "2"], results)
        j = journal.Journal(db)
        self.addCleanup(j.close)
        busy = [t for t in j.list() if t["state"] in journal.ACTIVE]
        self.assertEqual(sorted(t["slot"] for t in busy), [1, 2])


class WorkflowDocsTest(unittest.TestCase):
    def test_dispatch_claims_and_the_pr_rechecks_the_ticket(self):
        with open(os.path.join(helpers.TICKET, "references", "workflow.md"), encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn("J claim KEY", text)
        self.assertIn("check-ticket", text)
        self.assertIn('{"error"', text)
        self.assertIn("prune --key KEY", text)


class LedgerNamesTest(unittest.TestCase):
    def ledger_for(self, branch):
        repo = helpers.git_repo(self)
        helpers.commit(repo, {"a": "1\n"})
        git(repo, "checkout", "-q", "-b", branch)
        old = os.getcwd()
        os.chdir(repo)
        try:
            return os.path.basename(tally.default_ledger_path())
        finally:
            os.chdir(old)

    def test_branches_that_sanitize_alike_get_their_own_ledger(self):
        names = {self.ledger_for(b) for b in ("feat/x", "feat_x", "fix/ñandú", "fix/ñandu")}
        self.assertEqual(len(names), 4, names)
        self.assertEqual(self.ledger_for("feat_x"), "feat_x.json")  # a plain name keeps its plain ledger


if __name__ == "__main__":
    unittest.main()
