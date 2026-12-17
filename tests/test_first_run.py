"""Round 9: what a developer who never saw the repo had to guess, each turned into a check."""

import json
import os
import re
import stat
import subprocess
import sys
import unittest
from unittest import mock

import helpers
import preflight
import settings


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


class PreflightSaysWhatToDoTest(unittest.TestCase):
    def setUp(self):
        self.repo = helpers.git_repo(self)
        helpers.commit(self.repo, {"README": "x\n"})
        self.xdg = helpers.tempdir(self)
        bindir = helpers.tempdir(self)
        gh = os.path.join(bindir, "gh")
        write(gh, "#!/bin/sh\nexit 0\n")
        os.chmod(gh, os.stat(gh).st_mode | stat.S_IEXEC)
        patcher = mock.patch.dict(os.environ, {"PATH": bindir + os.pathsep + os.environ["PATH"],
                                               "XDG_CONFIG_HOME": self.xdg})
        patcher.start()
        self.addCleanup(patcher.stop)

    def adapter(self):
        write(os.path.join(self.repo, ".ticket-rounds", "extensions", "trackers", "tk.md"),
              "---\nadapter: tk\ncapabilities: [list_mine, get, set_state, comment, add_label, link_pr, whoami]\n"
              "whoami_cmd: tk whoami\n---\n")

    def run_pf(self, cfg):
        write(os.path.join(self.repo, ".ticket-rounds", "config.json"), json.dumps(cfg))
        res = preflight.run(self.repo, os.path.join(self.xdg, "none.json"), os.path.dirname(helpers.TICKET),
                            os.path.join(helpers.FAKE_BIN, "openspec"))
        return res, {c["id"]: c for c in res["checks"]}

    def test_untrusted_repo_names_the_full_command(self):
        self.adapter()
        _, checks = self.run_pf({"tracker": {"adapter": "tk"}})
        script = os.path.join(helpers.TICKET, "scripts", "settings.py")
        self.assertIn("python3 %s trust --show" % script, checks["repo-trust"]["detail"])

    def test_disk_failure_names_the_setting(self):
        _, checks = self.run_pf({"tracker": {"adapter": "github-issues"}, "queue": {"min_free_disk_pct": 100}})
        self.assertFalse(checks["disk"]["ok"])
        self.assertIn("queue.min_free_disk_pct", checks["disk"]["detail"])

    def test_repo_layer_not_committed_is_reported(self):
        """Worktrees start from origin/<base>: without the repo layer there they see no adapter at all."""
        self.adapter()
        res, _ = self.run_pf({"tracker": {"adapter": "tk"}})
        self.assertTrue(any(".ticket-rounds/config.json" in w and "commit" in w for w in res["warnings"]),
                        res["warnings"])
        subprocess.run(["git", "add", "-A", ".ticket-rounds"], cwd=self.repo, check=True)
        subprocess.run(["git", "commit", "-qm", "layer"], cwd=self.repo, check=True)
        res, _ = self.run_pf({"tracker": {"adapter": "tk"}})
        self.assertFalse(any(".ticket-rounds/config.json" in w for w in res["warnings"]), res["warnings"])


class TrustShowsWhatRunsTest(unittest.TestCase):
    def test_an_adapter_shows_its_command_and_where_to_read_it(self):
        repo = helpers.git_repo(self)
        write(os.path.join(repo, ".ticket-rounds", "extensions", "trackers", "tk.md"),
              "---\nadapter: tk\ncapabilities: [get, whoami]\nwhoami_cmd: tk whoami --verbose\n---\n")
        items = settings.repo_items(repo)
        self.assertEqual(len(items), 1)
        self.assertIn("tk whoami --verbose", json.dumps(items[0]["value"]))
        self.assertIn("read", items[0]["value"])


class TallyConfigWhereTheDocsPutItTest(unittest.TestCase):
    def test_config_is_accepted_on_rounds_start(self):
        repo = helpers.git_repo(self)
        helpers.commit(repo, {"README": "x\n"})
        subprocess.run(["git", "checkout", "-q", "-b", "feat/x"], cwd=repo, check=True)
        helpers.commit(repo, {"README": "y\n"})
        cfg = os.path.join(helpers.tempdir(self), "review.json")
        write(cfg, json.dumps({"review": {"round_cap": 7}}))
        tally = os.path.join(helpers.REVIEW, "scripts", "tally.py")
        proc = subprocess.run([sys.executable, tally, "rounds", "start", "--base", "main", "--config", cfg],
                              cwd=repo, capture_output=True, encoding="utf-8")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        ledger = [n for n in os.listdir(os.path.join(repo, ".pr-review")) if n.endswith(".json")][0]
        with open(os.path.join(repo, ".pr-review", ledger), encoding="utf-8") as fh:
            self.assertEqual(json.load(fh)["config"]["round_cap"], 7)


class DocsTest(unittest.TestCase):
    def test_spec_plan_runs_every_openspec_command_through_the_check(self):
        with open(os.path.join(helpers.SPEC, "SKILL.md"), encoding="utf-8") as fh:
            text = fh.read()
        section = text.split("## Writing a change", 1)[1].split("\n## ", 1)[0]
        self.assertIsNone(re.search(r"`openspec (list|new|instructions|validate|archive)\b", section), section)

    def test_readme_has_a_first_run_path(self):
        with open(os.path.join(helpers.ROOT, "README.md"), encoding="utf-8") as fh:
            text = fh.read()
        section = text.split("## Primer uso", 1)[1].split("\n## ", 1)[0]
        for must in ("preflight.py", "settings.py trust", "extensions/trackers", "commit", "OPENSPEC_BIN",
                     "journal.py resume"):
            self.assertIn(must, section)


if __name__ == "__main__":
    unittest.main()
