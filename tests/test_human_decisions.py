"""Steve's v1 decisions: a human approves every merge, a deferred red blocks, GitHub only."""

import glob
import json
import os
import re
import unittest

import helpers
import settings
import tally


def cfg_with(test, layer):
    path = os.path.join(helpers.tempdir(test), "user.json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(layer, fh)
    return settings.load(helpers.git_repo(test), path)


class HumanApprovalTest(unittest.TestCase):
    def test_defaults_ask_a_human_for_every_tier(self):
        cfg = cfg_with(self, {"tracker": {"adapter": "github-issues"}})
        self.assertEqual(settings.validate(cfg), [])
        self.assertEqual(cfg["approval"]["low"], "human")

    def test_self_approval_is_not_a_setting(self):
        cfg = cfg_with(self, {"tracker": {"adapter": "github-issues"}, "approval": {"low": "self"}})
        self.assertTrue(any("approval" in p for p in settings.validate(cfg)))

    def test_no_doc_lets_the_agent_merge_or_approve(self):
        bad = re.compile(r"`self`|agent may merge|gh pr merge|gh pr review [^`]*--approve|merge on the "
                         r"developer's behalf unless", re.I)
        for path in glob.glob(os.path.join(helpers.PKGS, "*", "**", "*.md"), recursive=True):
            with open(path, encoding="utf-8") as fh:
                m = bad.search(fh.read())
            self.assertIsNone(m, "%s: %s" % (os.path.relpath(path, helpers.PKGS), m and m.group(0)))


def ledger(test):
    led = tally.Ledger(os.path.join(helpers.tempdir(test), "l.json"))
    led.data["config"]["gates"] = {}
    led.start_round("b", "h1", files=["a.py"], lines={"a.py": [[1, 50]]})
    return led


class DeferredRedTest(unittest.TestCase):
    def test_a_deferred_red_blocks_until_a_human_accepts_it(self):
        led = ledger(self)
        f = led.apply_caps([{"sev": "red", "file": "a.py", "line": 3, "title": "Promo applied twice", "votes": 3}])[0]
        led.respond(f["id"], "deferred", "follow-up APP-99")
        s = led.summary(head="h1")
        self.assertFalse(s["converged"])
        self.assertEqual(s["red_deferred"], [f["id"]])
        with self.assertRaises(tally.TallyError):
            led.human_ack(f["id"], by="", note="ok")
        led.human_ack(f["id"], by="the developer (in this session)", note="ships behind a flag; APP-99 next sprint")
        self.assertTrue(led.summary(head="h1")["converged"])
        self.assertEqual(led.find(f["id"])["human_ack"]["by"], "the developer (in this session)")

    def test_human_ack_only_unlocks_a_deferred_red(self):
        led = ledger(self)
        f = led.apply_caps([{"sev": "yellow", "file": "a.py", "line": 3, "title": "y", "votes": 3}])[0]
        led.respond(f["id"], "deferred", "later")
        with self.assertRaises(tally.TallyError):
            led.human_ack(f["id"], by="dev", note="x")


class GithubOnlyTest(unittest.TestCase):
    def test_code_host_contract_is_marked_as_future_work(self):
        with open(os.path.join(helpers.TICKET, "references", "config.md"), encoding="utf-8") as fh:
            self.assertRegex(fh.read(), r"(?i)code host.*future|future.*code host")


if __name__ == "__main__":
    unittest.main()
