"""SKILL.md and references read the same for any agent: full script paths, a cwd, no single-harness tools."""

import glob
import os
import re
import unittest

import helpers

PACKAGES = ("ticket-rounds", "pr-review", "spec-plan")
SCRIPTS = ("tally", "journal", "settings", "preflight", "quality_stamp", "queue_state", "risk_tier", "notify",
           "system1", "metrics", "tracker_check", "spec_check", "install_schema")


def docs():
    for pkg in PACKAGES:
        for path in glob.glob(os.path.join(helpers.PKGS, pkg, "**", "*.md"), recursive=True):
            with open(path, encoding="utf-8") as fh:
                yield "%s/%s" % (pkg, os.path.relpath(path, os.path.join(helpers.PKGS, pkg))), fh.read()


class DocsTest(unittest.TestCase):
    def test_every_skill_says_where_to_run(self):
        for pkg in PACKAGES:
            with open(os.path.join(helpers.PKGS, pkg, "SKILL.md"), encoding="utf-8") as fh:
                text = fh.read()
            self.assertIn("## Where to run", text, pkg)
            self.assertIn("<skills>", text, pkg)

    def test_commands_name_the_full_script_path(self):
        # `python3 scripts/x.py` only works from the skill folder, and there `--root .` is the skill itself
        bare = re.compile(r"python3 scripts/|`(?:%s)\.py [^`]*--" % "|".join(SCRIPTS))
        for name, text in docs():
            m = bare.search(text)
            self.assertIsNone(m, "%s: %s" % (name, m and m.group(0)))
            for call in re.findall(r"python3 (\S+\.py)", text):
                self.assertTrue(call.startswith("<skills>/"), "%s: python3 %s" % (name, call))

    def test_no_single_harness_tools(self):
        pattern = re.compile(r"\b(TodoWrite|AskUserQuestion|ExitPlanMode|PushNotification|SendMessage|"
                             r"subagent_type|general-purpose|Explore agent|Agent tool|Task tool|Skill tool|"
                             r"slash command|CLAUDE_\w+|\.claude/)")
        for name, text in docs():
            if name.endswith("references/upstream.md"):
                continue  # explains why a single-harness review plugin is not used
            m = pattern.search(text)
            self.assertIsNone(m, "%s: %s" % (name, m and m.group(0)))

    def test_parallel_steps_have_a_serial_path(self):
        for name, text in docs():
            for para in re.split(r"\n\s*\n", text):
                if re.search(r"\bsubagents?\b", para, re.I) and not re.search(r"\b(otherwise|if not|without|serial|"
                                                                              r"one after another|sequentially)\b",
                                                                              para, re.I):
                    if name.endswith("SKILL.md") and para.startswith("---"):
                        continue  # frontmatter description
                    self.fail("%s: subagents without a serial path: %s" % (name, para[:120]))


if __name__ == "__main__":
    unittest.main()
