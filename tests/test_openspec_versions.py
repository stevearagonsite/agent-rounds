"""OpenSpec: version detection, the checked binary everywhere, foreign or stale schemas, archive dry run."""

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
import spec_check

FAKE = os.path.join(helpers.FAKE_BIN, "openspec")
PKG_SCHEMA = os.path.join(helpers.SPEC, "openspec", "schemas", "spec-plan")
FAKE_VARS = ("FAKE_OPENSPEC_VERSION", "FAKE_OPENSPEC_VALIDATE_EXIT", "FAKE_OPENSPEC_SCHEMA_EXIT",
             "FAKE_OPENSPEC_ARCHIVE_EXIT", "FAKE_OPENSPEC_LOG", "OPENSPEC_BIN")


def good_repo(test):
    repo = helpers.tempdir(test)
    install_schema.install(repo)
    return repo


class Base(unittest.TestCase):
    def setUp(self):
        saved = {k: os.environ.get(k) for k in FAKE_VARS}
        for k in FAKE_VARS:
            os.environ.pop(k, None)

        def restore():
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
        self.addCleanup(restore)
        self.repo = good_repo(self)

    def checks(self, **kw):
        kw.setdefault("openspec_bin", FAKE)
        rep = spec_check.check(self.repo, **kw)
        return rep, {c["id"]: c for c in rep.checks}


class VersionTest(Base):
    def test_old_cli_says_what_to_install(self):
        os.environ["FAKE_OPENSPEC_VERSION"] = "2.0.0"
        rep, c = self.checks()
        self.assertFalse(c["cli"]["ok"])
        self.assertIn("@fission-ai/openspec", c["cli"]["detail"])

    def test_missing_cli_says_what_to_install(self):
        rep, c = self.checks(openspec_bin=os.path.join(helpers.tempdir(self), "nope"))
        self.assertIn("@fission-ai/openspec", c["cli"]["detail"])

    def test_odd_version_outputs(self):
        for text, ok in (("openspec version 2.1.0", True), ("v2.4.1", True), ("2.1.0-beta.1", False),
                         ("Update available: 2.4.1\\n2.0.0", False), ("2.1", True), ("openspec cli", False),
                         ("(node:12) Warning: v22.3.1 is experimental\\n2.0.0", False)):
            os.environ["FAKE_OPENSPEC_VERSION"] = text
            self.assertEqual(self.checks()[1]["cli"]["ok"], ok, text)

    def test_binary_with_arguments(self):
        # npx route: OPENSPEC_BIN="npx -y @fission-ai/openspec@2.4.1" is a command, not one path
        rep, c = self.checks(openspec_bin="sh %s" % FAKE)
        self.assertTrue(rep.ok, rep.checks)
        spaced = os.path.join(helpers.tempdir(self), "dir with space")
        os.makedirs(spaced)
        shutil.copy(FAKE, os.path.join(spaced, "openspec"))
        self.assertTrue(self.checks(openspec_bin=os.path.join(spaced, "openspec"))[0].ok)


class SameBinaryTest(Base):
    def test_exec_runs_the_checked_binary_not_the_one_in_path(self):
        log = os.path.join(helpers.tempdir(self), "calls.log")
        os.environ["FAKE_OPENSPEC_LOG"] = log
        path_dir = helpers.tempdir(self)
        old = os.path.join(path_dir, "openspec")
        with open(old, "w") as fh:
            fh.write("#!/bin/sh\necho \"PATH-openspec $*\" >> \"%s\"\necho 1.17.0\n" % log)
        os.chmod(old, os.stat(old).st_mode | stat.S_IEXEC)
        with mock.patch.dict(os.environ, {"PATH": path_dir + os.pathsep + os.environ["PATH"], "OPENSPEC_BIN": FAKE}), \
                helpers.quiet():
            code = spec_check.main(["--root", self.repo, "--exec", "validate", "--all", "--strict"])
        self.assertEqual(code, 0)
        with open(log) as fh:
            calls = fh.read()
        self.assertNotIn("PATH-openspec", calls)
        self.assertIn("validate --all --strict", calls)

    def test_exec_refuses_an_old_binary(self):
        os.environ["FAKE_OPENSPEC_VERSION"] = "2.0.0"
        log = os.path.join(helpers.tempdir(self), "calls.log")
        os.environ["FAKE_OPENSPEC_LOG"] = log
        with helpers.quiet():
            code = spec_check.main(["--root", self.repo, "--openspec-bin", FAKE, "--exec", "validate", "--all"])
        self.assertNotEqual(code, 0)
        with open(log) as fh:
            self.assertNotIn("validate", fh.read())


class ForeignConfigTest(Base):
    def write_config(self, text):
        with open(os.path.join(self.repo, "openspec", "config.yaml"), "w") as fh:
            fh.write(text)

    def test_other_schema_is_not_reported_as_missing_cli(self):
        self.write_config("schema: spec-driven\ncontext: |\n  Write specs in English.\n")
        rep, c = self.checks(expect_schema="spec-plan")
        self.assertFalse(c["schema_ref"]["ok"])
        self.assertNotIn("CLI", c["schema_valid"]["detail"])

    def test_validate_failure_names_the_items(self):
        os.environ["FAKE_OPENSPEC_VALIDATE_EXIT"] = "1"
        detail = self.checks()[1]["validate"]["detail"]
        self.assertIn("broken-change", detail)
        self.assertIn("1 failed", detail)

    def test_capability_names_are_flagged(self):
        for cap in ("sesión expira", "session-timeout"):
            os.makedirs(os.path.join(self.repo, "openspec", "specs", cap))
        rep, c = self.checks()
        self.assertTrue(rep.ok)  # a warning, not a failure
        self.assertTrue(any("sesión expira" in w for w in rep.warnings), rep.warnings)
        self.assertFalse(any("session-timeout" in w for w in rep.warnings))


class SchemaUpgradeTest(Base):
    def schema_file(self):
        return os.path.join(self.repo, "openspec", "schemas", "spec-plan", "schema.yaml")

    def test_older_installed_schema_is_reported_with_versions(self):
        with open(self.schema_file()) as fh:
            text = fh.read()
        with open(self.schema_file(), "w") as fh:
            fh.write(text.replace("version: 1", "version: 0"))
        res = install_schema.install(self.repo)
        msg = " ".join(res["actions"])
        self.assertIn("older", msg)
        self.assertIn("version 0", msg)
        with open(self.schema_file()) as fh:
            self.assertIn("version: 0", fh.read())  # never overwritten

    def test_same_version_edited_locally(self):
        with open(self.schema_file(), "a") as fh:
            fh.write("# local note\n")
        self.assertIn("edited in this repo", " ".join(install_schema.install(self.repo)["actions"]))


class ArchiveCheckTest(Base):
    def make_change(self, name):
        os.makedirs(os.path.join(self.repo, "openspec", "changes", name))

    def test_dry_run_reports_a_conflict_and_touches_nothing(self):
        self.make_change("add-empty")
        os.environ["FAKE_OPENSPEC_ARCHIVE_EXIT"] = "1"
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = spec_check.main(["--root", self.repo, "--openspec-bin", FAKE, "--archive-check", "add-empty"])
        self.assertNotEqual(code, 0)
        self.assertIn("Refresh the change spec", out.getvalue())
        self.assertTrue(os.path.isdir(os.path.join(self.repo, "openspec", "changes", "add-empty")))

    def test_dry_run_success_leaves_the_repo_alone(self):
        self.make_change("add-discount")
        with helpers.quiet():
            code = spec_check.main(["--root", self.repo, "--openspec-bin", FAKE, "--archive-check", "add-discount"])
        self.assertEqual(code, 0)
        self.assertTrue(os.path.isdir(os.path.join(self.repo, "openspec", "changes", "add-discount")))
        self.assertEqual(os.listdir(os.path.join(self.repo, "openspec", "changes", "archive")), [])


class StaleChangeTest(unittest.TestCase):
    def test_closed_ticket_with_an_active_change_is_drift(self):
        repo = helpers.git_repo(self)
        os.makedirs(os.path.join(repo, "openspec", "changes", "add-discount"))
        j = journal.Journal(os.path.join(helpers.tempdir(self), "j.sqlite"))
        self.addCleanup(j.close)
        j.add("APP-1")
        j.set("APP-1", state="merged", change="add-discount", last_phase=1, phase=1)
        with mock.patch.object(journal, "shared_root", return_value=repo):
            plan = j.resume(reconcile=True, tracker={"APP-1": {"state": "Done"}}, states_cfg={"done": "Done"},
                            apply=True)
        self.assertEqual(plan[0]["state"], "closed")
        self.assertTrue(any("not archived" in d for d in plan[0]["drift"]), plan[0]["drift"])


if __name__ == "__main__":
    unittest.main()
