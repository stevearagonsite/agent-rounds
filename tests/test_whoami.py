"""Optional whoami: preflight runs the adapter's command when it has one, warns and goes on when it does not."""

import json
import os
import stat
import unittest
from unittest import mock

import helpers
import preflight
import settings
import tracker_check

ADAPTER = """---
adapter: probe
capabilities: [list_mine, get, set_state, comment, add_label, link_pr%s]
%s---

# Probe tracker
"""


class WhoamiTest(unittest.TestCase):
    def setUp(self):
        self.repo = helpers.git_repo(self)
        helpers.commit(self.repo, {"README": "x\n"})
        os.makedirs(os.path.join(self.repo, ".ticket-rounds", "extensions", "trackers"))
        with open(os.path.join(self.repo, ".ticket-rounds", "config.json"), "w") as fh:
            json.dump({"tracker": {"adapter": "probe"}, "queue": {"min_free_disk_pct": 0}}, fh)
        bindir = helpers.tempdir(self)
        gh = os.path.join(bindir, "gh")
        with open(gh, "w") as fh:
            fh.write("#!/bin/sh\nexit 0\n")
        os.chmod(gh, os.stat(gh).st_mode | stat.S_IEXEC)
        self.path = bindir + os.pathsep + os.environ["PATH"]
        self.xdg = helpers.tempdir(self)  # the repo's own adapter runs only once the developer trusts it

    def adapter(self, caps="", cmd=None):
        with open(os.path.join(self.repo, ".ticket-rounds", "extensions", "trackers", "probe.md"), "w") as fh:
            fh.write(ADAPTER % (caps, "whoami_cmd: %s\n" % cmd if cmd else ""))

    def run_pf(self):
        with mock.patch.dict(os.environ, {"PATH": self.path, "XDG_CONFIG_HOME": self.xdg}):
            settings.trust(self.repo)
            res = preflight.run(self.repo, "/nonexistent", os.path.dirname(helpers.TICKET),
                                os.path.join(helpers.FAKE_BIN, "openspec"))
        return res, {c["id"]: c for c in res["checks"]}

    def test_command_that_answers_passes(self):
        self.adapter(", whoami", "\"echo dev-1\"")
        res, checks = self.run_pf()
        self.assertTrue(checks["tracker-auth"]["ok"], checks["tracker-auth"])
        self.assertIn("dev-1", checks["tracker-auth"]["detail"])

    def test_command_that_fails_blocks_the_queue(self):
        self.adapter(", whoami", "\"echo token expired >&2; exit 3\"")
        res, checks = self.run_pf()
        self.assertFalse(checks["tracker-auth"]["ok"])
        self.assertIn("token expired", checks["tracker-auth"]["detail"])
        self.assertFalse(res["ok"])

    def test_without_whoami_it_warns_and_goes_on(self):
        self.adapter()
        res, checks = self.run_pf()
        self.assertNotIn("tracker-auth", checks)
        self.assertTrue(any("whoami" in w for w in res["warnings"]), res["warnings"])
        self.assertFalse(any("lacks" in w and "whoami" in w for w in res["warnings"]))

    def test_whoami_through_a_tool_is_a_reminder(self):
        self.adapter(", whoami")
        res, checks = self.run_pf()
        self.assertNotIn("tracker-auth", checks)
        self.assertTrue(any("whoami" in w and "before" in w for w in res["warnings"]), res["warnings"])


class AdaptersDeclareWhoamiTest(unittest.TestCase):
    def test_reference_adapters_have_a_whoami_command(self):
        for name in ("linear", "jira", "github-issues", "trello"):
            info = tracker_check.inspect(name)
            self.assertIn("whoami", info["capabilities"], name)
            self.assertTrue(info.get("whoami_cmd"), name)

    def test_contract_documents_whoami(self):
        with open(os.path.join(tracker_check.PKG_TRACKERS, "contract.md"), encoding="utf-8") as fh:
            self.assertIn("whoami", fh.read())


class FutureBarsNoteTest(unittest.TestCase):
    def test_bar_criteria_are_marked_as_future_work(self):
        with open(os.path.join(helpers.TICKET, "references", "config.md"), encoding="utf-8") as fh:
            text = fh.read()
        self.assertRegex(text, r"(?i)future.*(criteria|rubric).*target branch|target branch.*future")


if __name__ == "__main__":
    unittest.main()
