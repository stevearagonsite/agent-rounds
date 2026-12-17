import json
import os
import shutil
import subprocess
import unittest

import helpers
import notify
import preflight
import queue_state
import risk_tier

QUEUE = {"slots": 2, "max_local_stacks": 1, "min_free_disk_pct": 10}


def t(key, state, slot=None, stack=0):
    return {"key": key, "state": state, "slot": slot, "stack": stack}


class QueueStateTest(unittest.TestCase):
    def test_free_slot(self):
        s = queue_state.compute([t("A", "implementing", 1), t("B", "queued")], QUEUE, 50.0)
        self.assertTrue(s["can_start"])
        self.assertEqual((s["next_slot"], s["queued"]), (2, ["B"]))

    def test_slots_full(self):
        s = queue_state.compute([t("A", "implementing", 1), t("B", "reviewing", 2), t("C", "ready", None)],
                                QUEUE, 50.0)
        self.assertFalse(s["can_start"])
        self.assertEqual(s["ready_for_human"], ["C"])

    def test_stack_and_disk_limits(self):
        s = queue_state.compute([t("A", "ready", None, stack=1)], QUEUE, 50.0, need_stack=True)
        self.assertIn("local stacks at the limit (1)", s["reasons"])
        s = queue_state.compute([], QUEUE, 5.0)
        self.assertIn("free disk 5.0% is below 10.0%", s["reasons"])
        self.assertFalse(queue_state.compute([], QUEUE, None)["can_start"])


class DiskFreeTest(unittest.TestCase):
    SCRIPT = os.path.join(helpers.TICKET, "scripts", "disk_free.sh")

    def test_thresholds(self):
        ok = subprocess.run(["sh", self.SCRIPT, ".", "0"], capture_output=True, text=True)
        self.assertEqual(ok.returncode, 0)
        self.assertGreater(float(ok.stdout), 0)
        self.assertEqual(subprocess.run(["sh", self.SCRIPT, ".", "101"], capture_output=True).returncode, 1)
        self.assertEqual(subprocess.run(["sh", self.SCRIPT, "/no/such/path"], capture_output=True).returncode, 2)


class RiskTierTest(unittest.TestCase):
    RULES = {"default": "medium", "default_lane": "feature", "rules": [
        {"tier": "low", "lane": "docs", "paths": ["docs/**", "*.md"]},
        {"tier": "high", "lane": "infra", "paths": ["infra/**"]},
        {"tier": "high", "labels": ["security"]},
    ]}

    def test_highest_tier_wins(self):
        r = risk_tier.classify(self.RULES, {}, [], ["docs/a.md", "infra/main.tf"])
        self.assertEqual((r["tier"], r["lane"]), ("high", "infra"))
        r = risk_tier.classify(self.RULES, {}, ["security"], ["docs/a.md"])
        self.assertEqual(r["tier"], "high")
        self.assertEqual(risk_tier.classify(self.RULES, {}, [], ["docs/x.md"])["tier"], "low")

    def test_default_and_blocked(self):
        r = risk_tier.classify(self.RULES, {"paths": ["vendor/**"], "reason": "upstream"}, [], ["src/a.py",
                                                                                                "vendor/lib.js"])
        self.assertEqual((r["tier"], r["lane"], r["blocked"]), ("medium", "feature", ["vendor/lib.js"]))
        self.assertFalse(risk_tier._match("infrastructure/x", "infra/**"))

    def test_cli_exit_code_for_blocked(self):
        ext = helpers.tempdir(self)
        with open(os.path.join(ext, "blocked.json"), "w") as fh:
            json.dump({"paths": ["legacy/**"]}, fh)
        with helpers.quiet():
            self.assertEqual(risk_tier.main(["--extensions-dir", ext, "--paths", "legacy/a.py"]), 3)
            self.assertEqual(risk_tier.main(["--extensions-dir", ext, "--paths", "src/a.py"]), 0)


class NotifyTest(unittest.TestCase):
    CFG = {"adapter": "none", "events_by_tier": {"low": ["blocked"], "high": ["blocked", "merged"]}}

    def test_tier_filter_and_none(self):
        self.assertFalse(notify.send(dict(self.CFG, adapter="push"), "merged", "low", "K", "m")["sent"])
        self.assertTrue(notify.send(dict(self.CFG, adapter="push"), "merged", "high", "K", "m")["sent"])
        self.assertFalse(notify.send(self.CFG, "blocked", "high", "K", "m")["sent"])

    def test_webhook_reads_url_from_env(self):
        seen = {}

        class Resp:
            status = 204

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        def opener(req, timeout):
            seen["url"], seen["body"] = req.full_url, json.loads(req.data)
            return Resp()

        cfg = dict(self.CFG, adapter="webhook", webhook_env="TR_HOOK")
        res = notify.send(cfg, "blocked", "low", "K-1", "stuck", env={"TR_HOOK": "https://hook.example/x"},
                          opener=opener)
        self.assertTrue(res["sent"])
        self.assertEqual(seen["body"]["key"], "K-1")
        self.assertIn("TR_HOOK", notify.send(cfg, "blocked", "low", "K", "m", env={})["error"])

    def test_command(self):
        out = os.path.join(helpers.tempdir(self), "out.txt")
        cfg = dict(self.CFG, adapter="command", command='cat > "%s"; echo "$TR_EVENT $TR_KEY" >> "%s"' % (out, out))
        self.assertTrue(notify.send(cfg, "blocked", "low", "K-2", "hello", env=dict(os.environ))["sent"])
        with open(out) as fh:
            self.assertEqual(fh.read(), "helloblocked K-2\n")


class PreflightTest(unittest.TestCase):
    def setUp(self):
        self.repo = helpers.git_repo(self)
        skills = helpers.tempdir(self)
        for name, src in (("ticket-rounds", helpers.TICKET), ("pr-review", helpers.REVIEW),
                          ("spec-plan", helpers.SPEC)):
            shutil.copytree(src, os.path.join(skills, name), ignore=shutil.ignore_patterns("__pycache__"))
        self.skills = skills
        self.fake = os.path.join(helpers.FAKE_BIN, "openspec")
        bindir = helpers.tempdir(self)  # never reach GitHub from a test: `gh api user` is the adapter's whoami
        with open(os.path.join(bindir, "gh"), "w") as fh:
            fh.write("#!/bin/sh\n[ \"$1 $2\" = \"api user\" ] && echo dev && exit 0\nexit 1\n")
        os.chmod(os.path.join(bindir, "gh"), 0o755)
        self.path = bindir + os.pathsep + os.environ["PATH"]

    def run_pf(self):
        from unittest import mock
        with mock.patch.dict(os.environ, {"PATH": self.path}):
            return preflight.run(self.repo, "/nonexistent/config.json", self.skills, self.fake)

    def test_blocks_without_adapter_then_passes(self):
        res = self.run_pf()
        self.assertFalse(res["ok"])
        self.assertFalse({c["id"]: c for c in res["checks"]}["tracker"]["ok"])
        os.makedirs(os.path.join(self.repo, ".ticket-rounds"))
        with open(os.path.join(self.repo, ".ticket-rounds", "config.json"), "w") as fh:
            json.dump({"tracker": {"adapter": "github-issues"}, "queue": {"min_free_disk_pct": 0}}, fh)
        res = self.run_pf()
        checks = {c["id"]: c for c in res["checks"]}
        self.assertTrue(checks["spec-check"]["ok"], checks["spec-check"])
        self.assertTrue(os.path.isfile(os.path.join(self.repo, "openspec", "schemas", "spec-plan", "schema.yaml")))
        self.assertTrue(any("lacks attach" in w for w in res["warnings"]))
        # the local state is kept out of commits through .git/info/exclude, not a warning about .gitignore
        self.assertFalse(any(".pr-review/" in w for w in res["warnings"]), res["warnings"])
        self.assertEqual(subprocess.run(["git", "check-ignore", "-q", ".pr-review/x.json"], cwd=self.repo).returncode, 0)
        # the test repo has no `origin`, so pull requests cannot be opened
        self.assertEqual({c["id"] for c in res["checks"] if not c["ok"]}, {"code-host"})

    def test_missing_sibling_skill(self):
        shutil.rmtree(os.path.join(self.skills, "pr-review"))
        checks = {c["id"]: c for c in self.run_pf()["checks"]}
        self.assertFalse(checks["pr-review"]["ok"])


if __name__ == "__main__":
    unittest.main()
