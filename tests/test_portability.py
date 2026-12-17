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


if __name__ == "__main__":
    unittest.main()
