import json
import os
import subprocess
import unittest

import helpers
import quality_stamp as qs


class StampTest(unittest.TestCase):
    def setUp(self):
        self.repo = helpers.git_repo(self)
        with open(os.path.join(self.repo, ".gitignore"), "w") as fh:
            fh.write(".ticket-rounds/\n")
        self.sha = helpers.commit(self.repo, {"app.py": "print('hi')\n"})

    def summary(self, head=None, converged=True):
        return {"head": head or self.sha, "converged": converged, "range": "b..%s" % self.sha, "rounds": 1,
                "gates": {"security-review": {"result": "pass"}}, "counts": {}}

    def test_stamp_and_verify(self):
        data = qs.stamp(self.repo, "HEAD", self.summary(), [("tests", "true")])
        self.assertTrue(data["ok"])
        res = qs.verify(self.repo, require=["tests"])
        self.assertTrue(res["ok"], res["reasons"])

    def test_failing_run_or_unconverged_review(self):
        data = qs.stamp(self.repo, "HEAD", self.summary(converged=False), [("tests", "exit 3")])
        self.assertFalse(data["ok"])
        self.assertIn("review did not converge", data["reasons"])
        self.assertIn("tests exited 3", data["reasons"])
        self.assertFalse(qs.verify(self.repo)["ok"])

    def test_summary_without_head(self):
        summary = self.summary()
        del summary["head"]
        data = qs.stamp(self.repo, "HEAD", summary, [])
        self.assertFalse(data["ok"])
        self.assertIn("review summary has no head commit", data["reasons"])

    def test_stamp_from_worktree_is_seen_from_main_checkout(self):
        wt = os.path.join(helpers.tempdir(self), "wt")
        subprocess.run(["git", "worktree", "add", "-q", "-b", "feature/y", wt], cwd=self.repo, check=True)
        sha = helpers.commit(wt, {"feature.py": "x = 1\n"})
        qs.stamp(wt, "HEAD", self.summary(head=sha), [("tests", "true")])
        self.assertTrue(qs.verify(self.repo, rev=sha, require=["tests"])["ok"])

    def test_summary_for_another_commit(self):
        other = helpers.commit(self.repo, {"app.py": "print('bye')\n"})
        data = qs.stamp(self.repo, other, self.summary(head=self.sha), [])
        self.assertFalse(data["ok"])

    def test_new_commit_invalidates(self):
        qs.stamp(self.repo, "HEAD", self.summary(), [("tests", "true")])
        helpers.commit(self.repo, {"app.py": "print('changed')\n"})
        res = qs.verify(self.repo, require=["tests"])
        self.assertFalse(res["ok"])
        self.assertTrue(any("no stamp" in r for r in res["reasons"]))

    def test_same_tree_after_rewrite(self):
        qs.stamp(self.repo, "HEAD", self.summary(), [("tests", "true")])
        subprocess.run(["git", "commit", "--amend", "-q", "-m", "reworded"], cwd=self.repo, check=True)
        self.assertFalse(qs.verify(self.repo)["ok"])
        self.assertTrue(qs.verify(self.repo, allow_same_tree=True)["ok"])

    def test_missing_required_run_and_dirty_tree(self):
        qs.stamp(self.repo, "HEAD", self.summary(), [])
        with open(os.path.join(self.repo, "app.py"), "a") as fh:
            fh.write("# edit\n")
        res = qs.verify(self.repo, require=["tests"])
        self.assertIn("stamp has no 'tests' run", res["reasons"])
        self.assertIn("working tree has uncommitted changes", res["reasons"])

    def test_cli(self):
        os.makedirs(os.path.join(self.repo, ".ticket-rounds"), exist_ok=True)
        path = os.path.join(self.repo, ".ticket-rounds", "summary.json")
        with open(path, "w") as fh:
            json.dump(self.summary(), fh)
        with helpers.quiet():
            self.assertEqual(qs.main(["--repo", self.repo, "stamp", "--review-summary", path,
                                      "--run", "tests=true"]), 0)
        os.remove(path)
        with helpers.quiet():
            self.assertEqual(qs.main(["--repo", self.repo, "verify", "--require", "tests"]), 0)
            self.assertEqual(qs.main(["--repo", self.repo, "stamp", "--review-summary", "x", "--run", "bad"]), 2)


if __name__ == "__main__":
    unittest.main()
