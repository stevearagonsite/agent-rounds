"""Findings over the cap never vanish: they wait, move into the next round's free slots, and block convergence."""

import os
import unittest

import helpers
import tally


def finding(file, line, title, sev="yellow", votes=3, hunter="bugs"):
    return {"sev": sev, "hunter": hunter, "file": file, "line": line, "title": title, "votes": votes}


R1_FILES = ["api/orders.py", "api/sync.py", "web/src/Checkout.tsx", "web/src/date.ts"]


class OverCapCarryTest(unittest.TestCase):
    """The round-5 simulation: two PII logs fell over the yellow cap in round 1."""

    def setUp(self):
        self.led = tally.Ledger(os.path.join(helpers.tempdir(self), "l.json"))
        self.led.data["config"]["gates"] = {}
        self.led.start_round("b", "h1", files=R1_FILES, lines={f: [[1, 60]] for f in R1_FILES})
        added = self.led.apply_caps([
            finding("api/orders.py", 15, "Non-numeric page breaks pagination"),
            finding("web/src/date.ts", 3, "Business day uses local getDay"),
            finding("api/sync.py", 27, "Totals converted through floats"),
            finding("api/orders.py", 13, "Logs the whole user object"),
            finding("api/orders.py", 26, "get_order logs the whole user object"),
            finding("api/sync.py", 12, "Logs the whole user object", hunter="compliance"),
            finding("web/src/Checkout.tsx", 12, "console.log prints the user", hunter="compliance"),
        ])
        self.over = [f["id"] for f in added if f["status"] == "over-cap"]
        self.assertEqual(len(self.over), 2)
        for f in added:
            if f["status"] == "open":
                self.led.respond(f["id"], "fixed" if "user" in f["title"] else "deferred", "x", sha="h2")

    def test_pending_over_cap_blocks_convergence(self):
        s = self.led.summary(head="h1")
        self.assertFalse(s["converged"])
        self.assertEqual(sorted(s["over_cap_pending"]), sorted(self.over))

    def test_they_move_into_the_next_rounds_free_slots(self):
        self.led.start_round(head="h2", files=["api/orders.py"], lines={"api/orders.py": [[13, 13], [26, 26]]})
        self.led.apply_caps([])
        promoted = [self.led.find(fid) for fid in self.over]
        self.assertEqual([f["status"] for f in promoted], ["open", "open"])
        self.assertEqual({f.get("promoted_in") for f in promoted}, {2})
        self.assertFalse(self.led.summary(head="h2")["converged"])  # now they need answers
        for f in promoted:
            self.led.respond(f["id"], "fixed", "id only", sha="h3")
        self.assertEqual(self.led.summary(head="h2")["over_cap_pending"], [])

    def test_promotion_respects_the_cap(self):
        self.led.data["config"]["caps"]["yellow"] = 1
        self.led.start_round(head="h2", files=["api/orders.py"], lines={"api/orders.py": [[1, 60]]})
        added = self.led.apply_caps([finding("api/orders.py", 40, "New yellow in round 2")])
        statuses = sorted(self.led.find(fid)["status"] for fid in self.over)
        self.assertEqual(statuses, ["open", "over-cap"])  # one slot: the oldest waiting finding takes it
        self.assertEqual(added[0]["status"], "over-cap")  # the newcomer waits behind it

    def test_markdown_says_they_are_pending(self):
        md = tally.render_markdown(self.led, self.led.summary(head="h1"))
        self.assertIn("pending", md)
        self.assertNotIn("not answered)", md)


if __name__ == "__main__":
    unittest.main()
