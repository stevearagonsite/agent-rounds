"""Round 9: the same scripts on a machine that is not this Mac (Windows, a non-UTF-8 locale, CRLF checkouts)."""

import ast
import os
import subprocess
import sys
import unittest

import helpers
import install_schema

SCRIPT_DIRS = [os.path.join(helpers.PKGS, p, "scripts") for p in ("ticket-rounds", "pr-review", "spec-plan")]
MIN_PYTHON = (3, 9)


def scripts():
    for folder in SCRIPT_DIRS:
        for name in sorted(os.listdir(folder)):
            if name.endswith(".py"):
                yield os.path.join(folder, name)


class NonUtf8LocaleTest(unittest.TestCase):
    """Windows decodes pipes with the ANSI code page (cp1252); LANG=C with UTF-8 mode off is the same here."""

    def test_unicode_paths_and_output_survive_an_ascii_locale(self):
        env = dict(os.environ, LC_ALL="C", LANG="C", PYTHONUTF8="0", PYTHONCOERCECLOCALE="0",
                   PYTHONIOENCODING="")
        env.pop("PYTHONIOENCODING")
        modules = ["test_tally_edges", "test_spec_check", "test_openspec_versions", "test_queue_truth",
                   "test_security.TallyHostileInputTest"]
        proc = subprocess.run([sys.executable, "-B", "-m", "unittest"] + modules, cwd=os.path.dirname(__file__),
                              env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
        self.assertEqual(proc.returncode, 0, proc.stderr[-3000:])


class CrlfCheckoutTest(unittest.TestCase):
    def test_schema_checked_out_with_crlf_is_not_reported_as_edited(self):
        """Git for Windows checks text out with CRLF (core.autocrlf=true) by default."""
        repo = helpers.git_repo(self)
        install_schema.install(repo)
        folder = os.path.join(repo, "openspec", "schemas", "spec-plan")
        for root, _, files in os.walk(folder):
            for name in files:
                path = os.path.join(root, name)
                with open(path, "rb") as fh:
                    data = fh.read()
                with open(path, "wb") as fh:
                    fh.write(data.replace(b"\n", b"\r\n"))
        res = install_schema.install(repo)
        self.assertFalse(any("edited" in a or "differ" in a for a in res["actions"]), res)


class WindowsNamesTest(unittest.TestCase):
    def test_a_branch_named_like_a_device_gets_a_ledger_file_windows_can_write(self):
        import tally
        repo = helpers.git_repo(self)
        helpers.commit(repo, {"README": "x\n"})
        for branch in ("con", "aux", "nul", "com1", "lpt9", "prn"):
            subprocess.run(["git", "checkout", "-q", "-b", branch], cwd=repo, check=True)
            old = os.getcwd()
            os.chdir(repo)
            try:
                stem = os.path.basename(tally.default_ledger_path()).split(".")[0]
            finally:
                os.chdir(old)
            self.assertNotIn(stem.lower(), ("con", "aux", "nul", "com1", "lpt9", "prn"), branch)

    def test_capability_named_like_a_device_is_warned(self):
        import spec_check
        repo = helpers.tempdir(self)
        os.makedirs(os.path.join(repo, "openspec", "specs", "aux"))
        warnings = spec_check.capability_warnings(repo)
        self.assertTrue(any("aux" in w and "Windows" in w for w in warnings), warnings)


class WindowsPathsInSettingsTest(unittest.TestCase):
    def test_parent_folder_with_backslashes_is_refused(self):
        import json
        import settings
        with open(os.path.join(helpers.TICKET, "references", "defaults.json"), encoding="utf-8") as fh:
            cfg = json.load(fh)
        for value in ("..\\..\\etc", "ext\\..\\..\\x", "..", "a/../b"):
            self.assertTrue(settings.structural(dict(cfg, extensions_dir=value)), value)
        self.assertEqual(settings.structural(dict(cfg, extensions_dir="tools\\ext")), [])


class MinimumPythonTest(unittest.TestCase):
    def test_scripts_parse_with_the_minimum_python_grammar(self):
        for path in scripts():
            with open(path, encoding="utf-8") as fh:
                source = fh.read()
            ast.parse(source, path, feature_version=MIN_PYTHON)

    def test_minimum_python_is_declared_where_a_user_reads_it(self):
        want = "Python %d.%d" % MIN_PYTHON
        with open(os.path.join(helpers.ROOT, "README.md"), encoding="utf-8") as fh:
            self.assertIn(want, fh.read())
        for pkg in ("ticket-rounds", "pr-review", "spec-plan"):
            with open(os.path.join(helpers.PKGS, pkg, "SKILL.md"), encoding="utf-8") as fh:
                self.assertIn(want, fh.read(), pkg)


if __name__ == "__main__":
    unittest.main()
