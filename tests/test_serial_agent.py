"""Scripts as a serial agent without memory runs them: any cwd, honest preflight, recorded panel mode."""

import contextlib
import io
import json
import os
import shutil
import stat
import subprocess
import unittest
from unittest import mock

import helpers
import install_schema
import journal
import preflight
import spec_check
import tally


def git(repo, *args):
    return subprocess.run(["git"] + list(args), cwd=repo, check=True, capture_output=True, text=True).stdout.strip()


@contextlib.contextmanager
def chdir(path):
    old = os.getcwd()
    os.chdir(path)
    try:
        yield
    finally:
        os.chdir(old)


class SkillFolderRootTest(unittest.TestCase):
    def setUp(self):
        self.repo = helpers.git_repo(self)
        self.skill = os.path.join(self.repo, ".agents", "skills", "spec-plan")
        shutil.copytree(helpers.SPEC, self.skill, ignore=shutil.ignore_patterns("__pycache__"))

    def test_install_refuses_the_skill_folder(self):
        res = install_schema.install(self.skill)
        self.assertFalse(res["ok"])
        self.assertFalse(os.path.exists(os.path.join(self.skill, "openspec", "config.yaml")))

    def test_a_repo_whose_root_is_a_skill_is_accepted(self):
        repo = helpers.git_repo(self)
        for name in ("SKILL.md", "apm.yml"):
            with open(os.path.join(repo, name), "w") as fh:
                fh.write("x\n")
        os.makedirs(os.path.join(repo, "scripts"))
        self.assertTrue(install_schema.install(repo, dry_run=True)["ok"])

    def test_default_root_is_the_repo_from_any_cwd(self):
        out = io.StringIO()
        with chdir(self.skill), contextlib.redirect_stdout(out):
            install_schema.main(["--dry-run", "--json"])
        self.assertEqual(os.path.realpath(json.loads(out.getvalue())["root"]), os.path.realpath(self.repo))
        out = io.StringIO()
        with chdir(self.skill), contextlib.redirect_stdout(out):
            spec_check.main(["--json", "--openspec-bin", os.path.join(helpers.FAKE_BIN, "openspec")])
        self.assertIn("openspec/config.yaml is missing", out.getvalue())


class PreflightRepoTest(unittest.TestCase):
    def setUp(self):
        self.repo = helpers.git_repo(self)
        helpers.commit(self.repo, {"README": "x\n"})
        os.makedirs(os.path.join(self.repo, ".ticket-rounds"))
        with open(os.path.join(self.repo, ".ticket-rounds", "config.json"), "w") as fh:
            json.dump({"tracker": {"adapter": "github-issues"}, "queue": {"min_free_disk_pct": 0}}, fh)
        self.gh_dir = helpers.tempdir(self)
        gh = os.path.join(self.gh_dir, "gh")
        with open(gh, "w") as fh:
            fh.write("#!/bin/sh\n[ \"$1 $2\" = \"auth status\" ] && exit 0\n"
                     "[ \"$1 $2\" = \"api user\" ] && echo dev && exit 0\nexit 1\n")
        os.chmod(gh, os.stat(gh).st_mode | stat.S_IEXEC)

    def run_pf(self):
        with mock.patch.dict(os.environ, {"PATH": self.gh_dir + os.pathsep + os.environ["PATH"]}):
            return preflight.run(self.repo, "/nonexistent/config.json", os.path.dirname(helpers.TICKET),
                                 os.path.join(helpers.FAKE_BIN, "openspec"))

    def write_ignore(self, text):
        with open(os.path.join(self.repo, ".gitignore"), "w") as fh:
            fh.write(text)

    def test_ignoring_the_whole_folder_hides_the_repo_layer(self):
        self.write_ignore(".ticket-rounds/\n.pr-review/\n")
        warnings = " ".join(self.run_pf()["warnings"])
        self.assertIn("config.json", warnings)

    def test_state_ignored_and_repo_layer_committable_is_quiet(self):
        self.write_ignore(".ticket-rounds/*\n!.ticket-rounds/config.json\n!.ticket-rounds/extensions/\n.pr-review/\n")
        warnings = [w for w in self.run_pf()["warnings"] if ".gitignore" in w]
        self.assertEqual(warnings, [])

    def test_uncommitted_openspec_is_reported(self):
        self.write_ignore(".ticket-rounds/*\n!.ticket-rounds/config.json\n.pr-review/\n")
        res = self.run_pf()  # installs the schema into openspec/, uncommitted
        self.assertTrue(any("openspec/" in w and "commit" in w for w in res["warnings"]), res["warnings"])

    def test_code_host_needs_a_remote_gh_can_serve(self):
        bare = helpers.tempdir(self)
        git(bare, "init", "-q", "--bare")
        git(self.repo, "remote", "add", "origin", bare)
        checks = {c["id"]: c for c in self.run_pf()["checks"]}
        self.assertFalse(checks["code-host"]["ok"])
        git(self.repo, "remote", "set-url", "origin", "git@github.com:example/app.git")
        checks = {c["id"]: c for c in self.run_pf()["checks"]}
        self.assertTrue(checks["code-host"]["ok"], checks["code-host"])


class SerialPanelTest(unittest.TestCase):
    def test_sequential_panel_is_recorded_and_shown(self):
        led = tally.Ledger(os.path.join(helpers.tempdir(self), "l.json"))
        led.start_round("b", "h", files=["a.py"], lines={"a.py": [[1, 9]]})
        led.apply_caps([], panel="sequential")
        self.assertEqual(led.current()["panel"], "sequential")
        self.assertIn("panel ran sequentially", tally.render_markdown(led, led.summary()))
        with self.assertRaises(tally.TallyError):
            led.apply_caps([], panel="maybe")


class ResumeTextTest(unittest.TestCase):
    def test_applied_state_is_shown_and_steps_point_at_the_workflow(self):
        j = journal.Journal(os.path.join(helpers.tempdir(self), "j.sqlite"))
        self.addCleanup(j.close)
        j.add("K-1")
        j.set("K-1", state="ready", branch="feat/K-1")
        j.add("K-2")
        plan = j.resume(reconcile=True, prs=[{"number": 1, "headRefName": "feat/K-1", "state": "MERGED"}], apply=True)
        self.assertEqual(plan[0]["state"], "merged")
        for item in plan:
            self.assertRegex(item["next"], r"workflow\.md step \d+")
        self.assertNotIn("preflight", plan[1]["next"])


if __name__ == "__main__":
    unittest.main()
