import glob
import os
import unittest

import helpers
import tracker_check
from fake_tracker import CONTRACT, FakeTracker, Unsupported


class FakeTrackerContractTest(unittest.TestCase):
    """The contract every adapter promises, exercised on the in-memory tracker."""

    def setUp(self):
        self.t = FakeTracker(me="dev")
        self.t.seed("APP-1", "Greet by name", labels=["feature"], description="Show Hello, <name>")
        self.t.seed("APP-2", "Someone else's", assignee="other")
        self.t.seed("APP-3", "Already moving", state="In Progress")

    def test_contract_matches_the_checker(self):
        self.assertEqual(CONTRACT, tracker_check.CONTRACT)

    def test_list_mine_filters_by_assignee_and_state(self):
        self.assertEqual([t["key"] for t in self.t.list_mine(["Todo"])], ["APP-1"])
        self.assertEqual({t["key"] for t in self.t.list_mine(["Todo", "In Progress"])}, {"APP-1", "APP-3"})
        self.assertEqual(set(self.t.list_mine(["Todo"])[0]), {"key", "title", "state", "labels", "url"})

    def test_get_includes_comments_and_attachments(self):
        self.t.comment("APP-1", "Plan: one phase")
        path = os.path.join(helpers.tempdir(self), "evidence.png")
        with open(path, "wb") as fh:
            fh.write(b"\x89PNG")
        self.t.attach("APP-1", path, "QA evidence")
        got = self.t.get("APP-1")
        self.assertEqual(got["comments"][0]["body"], "Plan: one phase")
        self.assertEqual(got["attachments"][0]["name"], "QA evidence")
        got["comments"].clear()
        self.assertEqual(len(self.t.get("APP-1")["comments"]), 1, "get returns copies")

    def test_writes(self):
        self.t.set_state("APP-1", "In Progress")
        self.t.add_label("APP-1", "spec")
        self.t.add_label("APP-1", "spec")
        self.t.link_pr("APP-1", "https://code.example/pr/7")
        got = self.t.get("APP-1")
        self.assertEqual(got["state"], "In Progress")
        self.assertEqual(got["labels"], ["feature", "spec"])
        self.assertIn({"name": "Pull request", "url": "https://code.example/pr/7"}, got["attachments"])
        with self.assertRaises(ValueError):
            self.t.set_state("APP-1", "Somewhere")
        with self.assertRaises(KeyError):
            self.t.get("APP-404")

    def test_missing_capability_is_explicit(self):
        limited = FakeTracker(capabilities=[c for c in CONTRACT if c != "attach"])
        limited.seed("APP-9", "x")
        with self.assertRaises(Unsupported):
            limited.attach("APP-9", __file__, "file")

    def test_snapshot_shape_for_reconcile(self):
        self.assertEqual(self.t.snapshot(["APP-3"]), {"APP-3": {"state": "In Progress"}})


class AdapterFilesTest(unittest.TestCase):
    ADAPTERS = ("linear", "jira", "github-issues", "trello")

    def test_reference_adapters_are_valid(self):
        for name in self.ADAPTERS:
            info = tracker_check.inspect(name)
            self.assertEqual(info["adapter"], name)
            with open(info["path"], encoding="utf-8") as fh:
                text = fh.read()
            for op in info["capabilities"]:
                self.assertIn("**%s" % op, text, "%s documents %s" % (name, op))
            for op in info["missing"]:
                self.assertIn("**%s**" % op, text, "%s explains missing %s" % (name, op))

    def test_every_adapter_file_is_checked(self):
        files = {os.path.basename(p)[:-3] for p in glob.glob(os.path.join(tracker_check.PKG_TRACKERS, "*.md"))}
        self.assertEqual(files - {"contract", "_template"}, set(self.ADAPTERS))

    def test_github_issues_lacks_attach(self):
        self.assertEqual(tracker_check.inspect("github-issues")["missing"], ["attach"])
        with helpers.quiet():
            self.assertEqual(tracker_check.main(["--adapter", "github-issues", "--op", "attach"]), 3)
            self.assertEqual(tracker_check.main(["--adapter", "github-issues", "--op", "comment"]), 0)

    def test_project_adapter_wins(self):
        ext = helpers.tempdir(self)
        os.makedirs(os.path.join(ext, "trackers"))
        with open(os.path.join(ext, "trackers", "linear.md"), "w") as fh:
            fh.write("---\nadapter: linear\ncapabilities: [get, comment]\n---\n# project copy\n")
        info = tracker_check.inspect("linear", ext)
        self.assertEqual(info["capabilities"], ["get", "comment"])
        self.assertTrue(info["path"].startswith(ext))

    def test_bad_adapters(self):
        ext = helpers.tempdir(self)
        os.makedirs(os.path.join(ext, "trackers"))
        with open(os.path.join(ext, "trackers", "weird.md"), "w") as fh:
            fh.write("---\nadapter: weird\ncapabilities: [get, teleport]\n---\n")
        for name, kw in (("weird", {"extensions_dir": ext}), ("nope", {}), ("../etc", {})):
            with self.assertRaises(tracker_check.AdapterError):
                tracker_check.inspect(name, **kw)


if __name__ == "__main__":
    unittest.main()
