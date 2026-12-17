"""Tracker states and identity: forward-only moves, custom workflows, no "blocked" state, several assignees."""

import contextlib
import io
import json
import os
import unittest

import helpers
import journal
import settings
from fake_tracker import FakeTracker

CUSTOM = {"tracker": {"adapter": "linear", "states": {
    "ready": ["Todo", "Backlog"], "in_progress": "Doing", "in_review": "En revisión", "done": "Done",
    "blocked": "Bloqueado", "aliases": {"En revisión QA": "in_review", "Released": "done"}}}}


def cfg_with(test, layer):
    path = os.path.join(helpers.tempdir(test), "user.json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(layer, fh)
    return settings.load(helpers.git_repo(test), path)


class ForwardOnlyTest(unittest.TestCase):
    def setUp(self):
        self.cfg = cfg_with(self, CUSTOM)

    def move(self, current, target):
        return settings.move_decision(self.cfg, current, target)

    def test_custom_workflow_is_valid(self):
        self.assertEqual(settings.validate(self.cfg), [])

    def test_forward_moves(self):
        self.assertEqual(self.move("Backlog", "in_progress"), ("move", "Doing"))
        self.assertEqual(self.move("En revisión QA", "done"), ("move", "Done"))
        self.assertEqual(self.move("Bloqueado", "in_progress"), ("move", "Doing"))
        self.assertEqual(self.move("Doing", "blocked"), ("move", "Bloqueado"))

    def test_never_backwards_or_sideways(self):
        for current, target in (("En revisión QA", "in_progress"), ("Released", "done"), ("Done", "in_review"),
                                ("Done", "blocked"), ("Doing", "in_progress"), ("Doing", "ready")):
            self.assertEqual(self.move(current, target)[0], "skip", (current, target))

    def test_unknown_tracker_state_is_an_error(self):
        self.assertEqual(self.move("QA externo", "done")[0], "unknown")

    def test_cli_exit_codes(self):
        repo = helpers.git_repo(self)
        user = os.path.join(helpers.tempdir(self), "user.json")
        with open(user, "w", encoding="utf-8") as fh:
            json.dump(CUSTOM, fh)
        for argv, code in ((["--from", "Todo", "--to", "in_progress"], 0),
                           (["--from", "En revisión QA", "--to", "in_progress"], 3),
                           (["--from", "QA externo", "--to", "done"], 1)):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(settings.main(["--repo", repo, "--user-config", user, "move"] + argv), code, argv)
            self.assertIn("action", json.loads(out.getvalue()))

    def test_aliases_must_name_a_stage(self):
        bad = json.loads(json.dumps(CUSTOM))
        bad["tracker"]["states"]["aliases"] = {"QA": "testing"}
        self.assertTrue(settings.validate(cfg_with(self, bad)))


class NoBlockedStateTest(unittest.TestCase):
    def test_tracker_without_blocked_uses_a_label(self):
        layer = json.loads(json.dumps(CUSTOM))
        layer["tracker"]["states"]["blocked"] = None
        cfg = cfg_with(self, layer)
        self.assertEqual(settings.validate(cfg), [])
        self.assertEqual(settings.move_decision(cfg, "Doing", "blocked"), ("label", "blocked"))

    def test_the_label_follows_the_same_rules_as_a_move(self):
        # a done ticket is left alone and an unknown state is reported, with or without a blocked state
        layer = json.loads(json.dumps(CUSTOM))
        layer["tracker"]["states"]["blocked"] = None
        cfg = cfg_with(self, layer)
        self.assertEqual(settings.move_decision(cfg, "Released", "blocked")[0], "skip")
        self.assertEqual(settings.move_decision(cfg, "Done", "blocked")[0], "skip")
        self.assertEqual(settings.move_decision(cfg, "Someday", "blocked")[0], "unknown")


class FakeTrackerWalkTest(unittest.TestCase):
    """The core's moves, applied to a tracker with its own workflow, never go back."""

    def test_queue_moves_on_a_custom_workflow(self):
        cfg = cfg_with(self, CUSTOM)
        t = FakeTracker(states=("Backlog", "Todo", "Doing", "En revisión", "En revisión QA", "Done", "Released",
                                "Bloqueado"))
        t.seed("APP-1", "normal path", state="Backlog")
        t.seed("APP-2", "QA moved it ahead", state="Todo")
        t.seed("APP-3", "released by automation", state="Todo")
        moves = []

        def step(key, target):
            action, value = settings.move_decision(cfg, t.get(key)["state"], target)
            if action == "move":
                t.set_state(key, value)
            moves.append((key, target, action))

        for key in ("APP-1", "APP-2", "APP-3"):
            step(key, "in_progress")
        t.set_state("APP-2", "En revisión QA")  # a person moved it
        t.set_state("APP-3", "Released")        # an automation moved it
        for key in ("APP-1", "APP-2", "APP-3"):
            step(key, "in_review")
        self.assertEqual(t.get("APP-1")["state"], "En revisión")
        self.assertEqual(t.get("APP-2")["state"], "En revisión QA")
        self.assertEqual(t.get("APP-3")["state"], "Released")
        self.assertIn(("APP-3", "in_review", "skip"), moves)


class ReconcileAliasTest(unittest.TestCase):
    def test_a_later_done_state_closes_a_merged_ticket(self):
        j = journal.Journal(os.path.join(helpers.tempdir(self), "j.sqlite"))
        self.addCleanup(j.close)
        j.add("APP-1")
        j.set("APP-1", state="merged")
        plan = j.resume(reconcile=True, tracker={"APP-1": {"state": "Released"}},
                        states_cfg=CUSTOM["tracker"]["states"], apply=True)
        self.assertEqual(plan[0]["state"], "closed")


class SeveralAssigneesTest(unittest.TestCase):
    def test_the_first_to_move_it_takes_it(self):
        a, b = FakeTracker(me="ana"), FakeTracker(me="beto")
        b.tickets = a.tickets  # same tracker, two developers
        a.seed("APP-5", "shared", assignees=["ana", "beto"])
        self.assertEqual([x["key"] for x in b.list_mine(["Todo"])], ["APP-5"])
        a.set_state("APP-5", "In Progress")
        self.assertEqual(b.list_mine(["Todo"]), [])
        self.assertEqual(b.get("APP-5")["state"], "In Progress")


if __name__ == "__main__":
    unittest.main()
