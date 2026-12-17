"""Panel v1 (Steve's decision): duplicates merged before voting, cited votes, pre-existing -> purple, class sweep.

Uses the round-5 seeded branch: same lines and titles the hunters reported there.
"""

import io
import json
import os
import unittest
from contextlib import redirect_stderr, redirect_stdout

import helpers
import tally

FILES = ["api/orders.py", "api/pricing.py", "api/sync.py", "api/reports.py", "web/src/Checkout.tsx",
         "web/src/date.ts", "web/src/format.ts"]


def yes(cite):
    return {"vote": "yes", "cite": cite}


def cand(file, line, title, cls, sev="yellow", votes=None, hunter="bugs", **kw):
    c = {"sev": sev, "hunter": hunter, "file": file, "line": line, "title": title, "class": cls,
         "votes": votes if votes is not None else [yes("%s:%d" % (file, line))] * 3}
    c.update(kw)
    return c


class MergeBeforePanelTest(unittest.TestCase):
    def test_round5_duplicates_merge_and_distinct_neighbours_do_not(self):
        raw = [
            cand("api/orders.py", 18, "Customer name is interpolated into SQL", "sql-injection", "red"),
            cand("api/orders.py", 13, "Logs the whole user object", "pii-in-logs", hunter="compliance"),
            cand("api/orders.py", 15, "Non-numeric page breaks pagination", "input-validation"),
            cand("web/src/Checkout.tsx", 14, "Total request failures are ignored", "unchecked-fetch",
                 hunter="silent-failures"),
            cand("api/orders.py", 18, "SQL injection in list_orders", "sql-injection", "red", hunter="security-review"),
            cand("web/src/Checkout.tsx", 13, "fetch Response consumed without status check", "unchecked-fetch",
                 hunter="react-doctor"),
            cand("api/sync.py", 16, "Feed errors are swallowed", "swallowed-error", hunter="silent-failures"),
        ]
        merged = tally.merge_duplicates(raw)
        titles = [m["title"] for m in merged]
        self.assertEqual(len(merged), 5, titles)  # 2 pairs merged
        sqli = next(m for m in merged if m["class"] == "sql-injection")
        self.assertEqual([x["hunter"] for x in sqli["merged"]], ["security-review"])
        self.assertNotIn("merged", next(m for m in merged if m["class"] == "input-validation"))

    def test_without_a_class_nothing_merges(self):
        raw = [cand("a.py", 3, "one", None), cand("a.py", 4, "two", None)]
        self.assertEqual(len(tally.merge_duplicates(raw)), 2)


class CitedVotesTest(unittest.TestCase):
    def setUp(self):
        self.led = tally.Ledger(os.path.join(helpers.tempdir(self), "l.json"))
        self.led.start_round("b", "h", files=FILES, lines={f: [[1, 60]] for f in FILES})

    def test_a_vote_without_citation_counts_as_no(self):
        two = cand("api/orders.py", 15, "page", "input-validation",
                   votes=[yes("api/orders.py:15"), yes("api/orders.py:16"), {"vote": "yes"}])
        one = cand("api/sync.py", 27, "floats", "money-float",
                   votes=[yes("api/sync.py:27"), {"vote": "yes", "cite": "looks wrong"}, {"vote": "yes"}])
        a, b = self.led.apply_caps([two, one])
        self.assertEqual((a["status"], a["votes"]), ("open", 2))
        self.assertEqual((b["status"], b["votes"]), ("rejected-by-panel", 1))

    def test_round5_false_positive_is_rejected(self):
        fp = cand("api/reports.py", 8, "SQL built with an f-string", "sql-injection", "red",
                  votes=[{"vote": "no", "cite": "api/reports.py:3"}] * 3)
        self.assertEqual(self.led.apply_caps([fp])[0]["status"], "rejected-by-panel")

    def test_pre_existing_goes_purple_and_outside_the_diff_stays_out(self):
        pre = cand("api/orders.py", 40, "summarize loops by hand", "simplify", "yellow",
                   votes=[{"vote": "predates", "cite": "api/orders.py:40"}] * 2 + [{"vote": "no"}])
        out = cand("api/legacy.py", 6, "average divides by zero", "div-zero", "yellow",
                   votes=[{"vote": "predates", "cite": "api/legacy.py:6"}] * 3)
        a, b = self.led.apply_caps([pre, out])
        self.assertEqual((a["status"], a["sev"], a.get("predates")), ("open", "purple", True))
        self.assertEqual(b["status"], "out-of-scope")


class ClassSweepTest(unittest.TestCase):
    def test_round5_pii_class_is_one_finding_with_all_instances(self):
        led = tally.Ledger(os.path.join(helpers.tempdir(self), "l.json"))
        led.start_round("b", "h", files=FILES, lines={f: [[1, 60]] for f in FILES})
        added = led.apply_caps([
            cand("api/orders.py", 15, "Non-numeric page breaks pagination", "input-validation"),
            cand("api/orders.py", 13, "Logs the whole user object", "pii-in-logs", hunter="compliance",
                 instances=[{"file": "api/orders.py", "line": 26}, {"file": "api/legacy.py", "line": 9}]),
            cand("api/sync.py", 12, "Logs the whole user object", "pii-in-logs", hunter="compliance"),
            cand("web/src/Checkout.tsx", 12, "console.log prints the user", "pii-in-logs", hunter="compliance"),
        ])
        pii = [f for f in added if f.get("class") == "pii-in-logs"]
        primary = [f for f in pii if f["status"] == "open"]
        self.assertEqual(len(primary), 1)
        where = sorted("%s:%s" % (i["file"], i["line"]) for i in primary[0]["instances"])
        self.assertEqual(where, ["api/orders.py:26", "api/sync.py:12", "web/src/Checkout.tsx:12"])
        self.assertEqual(primary[0]["instances_dropped"], ["api/legacy.py:9"])  # not in the diff
        self.assertEqual(sorted(f["status"] for f in pii if f is not primary[0]), ["merged", "merged"])
        self.assertEqual(len([f for f in added if f["status"] == "open"]), 2)  # one cap slot for the whole class
        led.data["config"]["gates"] = {}
        md = tally.render_markdown(led, led.summary())
        self.assertIn("also at api/orders.py:26, api/sync.py:12, web/src/Checkout.tsx:12", md)


class SweepAndHuntersAgreeTest(unittest.TestCase):
    def test_an_instance_found_twice_is_listed_once(self):
        led = tally.Ledger(os.path.join(helpers.tempdir(self), "l.json"))
        led.start_round("b", "h", files=FILES, lines={f: [[1, 60]] for f in FILES})
        added = led.apply_caps([
            cand("api/orders.py", 13, "Logs the whole user object", "pii-in-logs",
                 instances=[{"file": "api/sync.py", "line": 12}, {"file": "api/orders.py", "line": 13}]),
            cand("api/sync.py", 12, "sync logs the user", "pii-in-logs"),
        ])
        self.assertEqual([(i["file"], i["line"]) for i in added[0]["instances"]], [("api/sync.py", 12)])


class SweepKeepsSeverityTest(unittest.TestCase):
    def test_a_red_of_the_class_never_hides_under_an_open_yellow(self):
        # a second caps call in the same round (gate findings, or `caps []` first): the red stays a red
        led = tally.Ledger(os.path.join(helpers.tempdir(self), "l.json"))
        led.start_round("b", "h", files=FILES, lines={f: [[1, 60]] for f in FILES})
        led.apply_caps([cand("api/orders.py", 13, "Logs the whole user object", "pii-in-logs")])
        red = led.apply_caps([cand("api/sync.py", 12, "Logs the card number", "pii-in-logs", "red")])[0]
        self.assertEqual((red["sev"], red["status"]), ("red", "open"))
        self.assertEqual(led.summary()["counts"]["red"]["open"], 1)
        later = led.apply_caps([cand("api/reports.py", 20, "Logs the card holder", "pii-in-logs", "red")])[0]
        self.assertEqual((later["status"], later["merged_into"]), ("merged", red["id"]))
        yellow = led.apply_caps([cand("api/pricing.py", 30, "Logs the user id", "pii-in-logs")])[0]
        self.assertEqual(yellow["status"], "merged")  # a lighter instance still joins the class


class CliRequiresCitedVotesTest(unittest.TestCase):
    def test_a_bare_vote_count_is_refused(self):
        d = helpers.tempdir(self)
        ledger = os.path.join(d, "l.json")
        led = tally.Ledger(ledger)
        led.start_round("b", "h", files=["a.py"], lines={"a.py": [[1, 9]]})
        led.save()
        path = os.path.join(d, "c.json")
        with open(path, "w") as fh:
            json.dump([{"sev": "red", "file": "a.py", "line": 3, "title": "x", "votes": 3}], fh)
        err = io.StringIO()
        with redirect_stdout(io.StringIO()), redirect_stderr(err):
            code = tally.main(["--ledger", ledger, "caps", "--in", path])
        self.assertEqual(code, tally.EXIT_USAGE)
        self.assertIn("citation", err.getvalue())

    def test_merge_command_writes_the_panel_input(self):
        d = helpers.tempdir(self)
        raw, out = os.path.join(d, "raw.json"), os.path.join(d, "candidates.json")
        with open(raw, "w") as fh:
            json.dump([cand("a.py", 3, "one", "c1", votes=[]), cand("a.py", 5, "dup", "c1", votes=[])], fh)
        with redirect_stdout(io.StringIO()):
            self.assertEqual(tally.main(["--ledger", os.path.join(d, "l.json"), "merge", "--in", raw,
                                         "--out", out]), 0)
        with open(out) as fh:
            self.assertEqual(len(json.load(fh)), 1)


if __name__ == "__main__":
    unittest.main()
