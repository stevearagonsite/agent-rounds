"""Package-level rules: manifests, skill frontmatter, neutrality of the core."""

import glob
import os
import re
import shutil
import subprocess
import unittest

import helpers
import yaml_lite

PACKAGES = ("ticket-rounds", "pr-review", "spec-plan")
VERSION = "0.2.1"
STABLE_TARGETS = {"claude", "copilot", "codex", "cursor", "gemini", "opencode", "windsurf", "kiro", "antigravity",
                  "grok-build", "grok-bot", "hermes", "pi", "agent-skills"}
ADAPTER_FILES = re.compile(r"references/(trackers/(linear|jira|github-issues|trello)|system1/[a-z-]+)\.md$")


def text_files(pkg):
    root = os.path.join(helpers.PKGS, pkg)
    for path in glob.glob(os.path.join(root, "**", "*"), recursive=True):
        if os.path.isfile(path) and "__pycache__" not in path:
            yield os.path.relpath(path, root), path


def read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


class ManifestTest(unittest.TestCase):
    def test_apm_yml(self):
        for pkg in PACKAGES:
            root = os.path.join(helpers.PKGS, pkg)
            m = yaml_lite.load_file(os.path.join(root, "apm.yml"))
            self.assertEqual(m["name"], pkg)
            self.assertEqual(m["version"], VERSION)
            for key in ("description", "license"):
                self.assertTrue(m.get(key), "%s: %s" % (pkg, key))
            self.assertEqual(set(m["targets"]), STABLE_TARGETS, pkg)
            self.assertIsInstance(m["includes"], list)
            for inc in m["includes"]:
                self.assertTrue(os.path.exists(os.path.join(root, inc)), "%s includes missing %s" % (pkg, inc))
            top = {p for p in os.listdir(root) if p not in ("apm.yml", "__pycache__")}
            self.assertEqual(top, {i.rstrip("/") for i in m["includes"]}, "%s: includes must be exhaustive" % pkg)

    def test_ticket_rounds_brings_its_siblings(self):
        """Relative paths: from a checkout they resolve on disk; from git APM takes them at the same commit."""
        m = yaml_lite.load_file(os.path.join(helpers.TICKET, "apm.yml"))
        deps = (m.get("dependencies") or {}).get("apm") or []
        self.assertEqual(deps, [{"path": "../pr-review"}, {"path": "../spec-plan"}])
        for dep in deps:
            self.assertTrue(os.path.isfile(os.path.join(helpers.TICKET, dep["path"], "apm.yml")), dep)
        for pkg in ("pr-review", "spec-plan"):
            self.assertNotIn("dependencies", yaml_lite.load_file(os.path.join(helpers.PKGS, pkg, "apm.yml")), pkg)

    @unittest.skipUnless(os.environ.get("AGENT_ROUNDS_APM") and shutil.which("apm"),
                         "set AGENT_ROUNDS_APM=1 with the apm CLI to install for real")
    def test_installing_ticket_rounds_from_a_checkout_installs_all_three(self):
        consumer = helpers.tempdir(self)
        subprocess.run(["git", "init", "-q"], cwd=consumer, check=True)
        proc = subprocess.run(["apm", "install", helpers.TICKET, "--target", "claude"], cwd=consumer,
                              capture_output=True, encoding="utf-8", errors="replace", timeout=300)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(sorted(os.listdir(os.path.join(consumer, ".claude", "skills"))),
                         ["pr-review", "spec-plan", "ticket-rounds"])

    def test_release_notes_and_tag_format(self):
        changelog = read(os.path.join(helpers.ROOT, "CHANGELOG.md"))
        readme = read(os.path.join(helpers.ROOT, "README.md"))
        for pkg in PACKAGES:
            self.assertIn("## %s %s" % (pkg, VERSION), changelog)
            self.assertIn("%s_v%s" % (pkg, VERSION), readme)
        self.assertIn("<package>_v<version>", readme)

    def test_skill_frontmatter(self):
        for pkg in PACKAGES:
            text = read(os.path.join(helpers.PKGS, pkg, "SKILL.md"))
            fm = re.match(r"^---\n(.*?)\n---\n", text, re.S)
            self.assertTrue(fm, pkg)
            meta = yaml_lite.loads(fm.group(1))
            self.assertEqual(meta["name"], pkg)
            self.assertEqual(meta["name"], meta["name"].lower())
            self.assertTrue(20 < len(meta["description"]) <= 1024, pkg)

    def test_scripts_are_stdlib_or_posix(self):
        allowed_local = {"yaml_lite", "jsonschema_lite", "settings", "journal", "tracker_check", "queue_state", "risk_tier"}
        for pkg in PACKAGES:
            for rel, path in text_files(pkg):
                if rel.endswith(".py"):
                    for mod in re.findall(r"^\s*(?:import|from)\s+([a-zA-Z_][\w]*)", read(path), re.M):
                        self.assertTrue(mod in allowed_local or mod in STDLIB, "%s imports %s" % (rel, mod))
                elif rel.endswith(".sh"):
                    self.assertTrue(read(path).startswith("#!/bin/sh"), rel)


STDLIB = {"argparse", "contextlib", "datetime", "filecmp", "fnmatch", "glob", "hashlib", "http", "io", "itertools",
          "json", "math", "os", "re", "shlex", "shutil", "sqlite3", "statistics", "subprocess", "sys", "tempfile", "time", "unicodedata", "urllib"}


class NeutralityTest(unittest.TestCase):
    def test_core_never_names_a_tracker(self):
        pattern = re.compile(r"\b(linear|jira|trello|github[- ]issues)\b", re.I)
        for pkg in PACKAGES:
            for rel, path in text_files(pkg):
                if ADAPTER_FILES.search(rel.replace(os.sep, "/")):
                    continue
                m = pattern.search(read(path))
                self.assertIsNone(m, "%s/%s names a tracker: %s" % (pkg, rel, m and m.group(0)))

    def test_skill_text_avoids_harness_tool_names(self):
        pattern = re.compile(r"\b(TodoWrite|Task tool|AskUserQuestion|mcp__\w+|Bash\(|allowed-tools|"
                             r"run_in_background|SlashCommand)\b")
        for pkg in PACKAGES:
            for rel, path in text_files(pkg):
                if rel.endswith(".md"):
                    m = pattern.search(read(path))
                    self.assertIsNone(m, "%s/%s uses a harness tool name: %s" % (pkg, rel, m and m.group(0)))

    def test_no_notes_from_the_review_that_built_it(self):
        # who decided what and which review round found it belongs in git history, not in the files
        pattern = re.compile("|".join([r"\bSteve" + "'s\\b", r"\bround-\d+ (?:simulation|seeded)", r"\bronda \d",
                                       r"\btest_round\d", r"(?-i:\bTODO\b|\bFIXME\b)"]), re.I)
        roots = [os.path.join(helpers.ROOT, "README.md"), os.path.join(helpers.ROOT, "CHANGELOG.md")]
        roots += glob.glob(os.path.join(helpers.ROOT, "tests", "*.py"))
        roots += [p for pkg in PACKAGES for _, p in text_files(pkg)]
        for path in roots:
            m = pattern.search(read(path))
            self.assertIsNone(m, "%s: %s" % (os.path.relpath(path, helpers.ROOT), m and m.group(0)))

    def test_no_private_material(self):
        pattern = re.compile(r"(/Users/|/home/|C:\\Users|s3://|gs://|\b\d{1,3}(\.\d{1,3}){3}\b)")
        for pkg in PACKAGES:
            for rel, path in text_files(pkg):
                m = pattern.search(read(path))
                self.assertIsNone(m, "%s/%s: %s" % (pkg, rel, m and m.group(0)))


class DeployedScriptsTest(unittest.TestCase):
    def test_every_shipped_script_is_used(self):
        # a script that no doc names and no script imports is dead weight in every installed skill
        corpus = {}
        for pkg in PACKAGES:
            for rel, path in text_files(pkg):
                corpus[path] = read(path)
        for pkg in PACKAGES:
            for script in glob.glob(os.path.join(helpers.PKGS, pkg, "scripts", "*")):
                name = os.path.basename(script)
                stem = os.path.splitext(name)[0]
                used = [p for p, text in corpus.items() if p != script and
                        (name in text or re.search(r"^\s*(?:import|from)\s+%s\b" % re.escape(stem), text, re.M))]
                self.assertTrue(used, "%s/scripts/%s: nothing in the packages uses it" % (pkg, name))

    def test_running_a_script_leaves_no_bytecode_in_the_skill(self):
        # skills are often committed in the consumer repo; a __pycache__ there is untracked work
        # (and quality_stamp refuses a worktree with untracked files)
        import shutil
        import subprocess
        import sys
        dest = helpers.tempdir(self)
        for pkg in PACKAGES:
            shutil.copytree(os.path.join(helpers.PKGS, pkg), os.path.join(dest, pkg),
                            ignore=shutil.ignore_patterns("__pycache__"))
        env = {k: v for k, v in os.environ.items() if k != "PYTHONDONTWRITEBYTECODE"}
        for pkg in PACKAGES:
            for script in glob.glob(os.path.join(dest, pkg, "scripts", "*.py")):
                subprocess.run([sys.executable, script, "--help"], cwd=dest, env=env, capture_output=True)
        left = glob.glob(os.path.join(dest, "**", "__pycache__"), recursive=True)
        self.assertEqual(left, [])


if __name__ == "__main__":
    unittest.main()
