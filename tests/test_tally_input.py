"""pr-review tally: hunter output it must refuse cleanly, gates recorded before answers, raised list for hunters."""

import io
import json
import os
import unittest
from contextlib import redirect_stderr, redirect_stdout

import helpers
import tally


def finding(**kw):
    base = {"sev": "yellow", "hunter": "bugs", "file": "a.py", "line": 3, "title": "t",
            "votes": [{"vote": "yes", "cite": "a.py:3"}] * 3}
    base.update(kw)
    return base


class CandidateInputTest(unittest.TestCase):
    def setUp(self):
        self.dir = helpers.tempdir(self)
        self.ledger = os.path.join(self.dir, "l.json")
        led = tally.Ledger(self.ledger)
        led.start_round("b", "h", files=["a.py"], lines={"a.py": [[1, 20]]})
        led.save()

    def caps(self, payload):
        path = os.path.join(self.dir, "c.json")
        with open(path, "w") as fh:
            fh.write(payload if isinstance(payload, str) else json.dumps(payload))
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = tally.main(["--ledger", self.ledger, "caps", "--in", path])
        with open(self.ledger) as fh:
            saved = sum(len(r["findings"]) for r in json.load(fh)["rounds"])
        return code, err.getvalue(), saved

    def test_every_bad_candidate_is_named_and_nothing_is_saved(self):
        code, err, saved = self.caps([finding(title="good"), finding(title="range", line="15-18"),
                                      finding(title="nofile", file=None), finding(title="words", votes="three"),
                                      finding(title="badsev", sev="high")])
        self.assertEqual(code, tally.EXIT_USAGE)
        self.assertEqual(saved, 0)
        for marker in ("[1]", "[2]", "[3]", "[4]"):
            self.assertIn(marker, err)
        self.assertNotIn("[0]", err)

    def test_an_object_without_findings_is_an_error(self):
        code, err, saved = self.caps({"candidates": [finding()]})
        self.assertEqual(code, tally.EXIT_USAGE)
        self.assertIn("findings", err)

    def test_empty_list_and_extra_fields_are_fine(self):
        self.assertEqual(self.caps([])[0], 0)
        code, err, saved = self.caps([finding(seed="R1", cite="a.py:3", confidence="high")])
        self.assertEqual((code, saved), (0, 1))

    def test_numeric_strings_are_accepted(self):
        code, err, saved = self.caps([finding(line="7")])
        self.assertEqual((code, saved), (0, 1))


class GateAfterAnswersTest(unittest.TestCase):
    def test_summary_says_how_to_clear_a_gate_that_failed_before_the_fix(self):
        path = os.path.join(helpers.tempdir(self), "l.json")
        led = tally.Ledger(path)
        led.data["config"]["gates"] = {"security-review": {"required": "always"}}
        led.start_round("b", "h1", files=["a.py"], lines={"a.py": [[1, 20]]})
        f = led.apply_caps([finding(sev="red", hunter="security-review", title="sqli")])[0]
        led.gate("security-review", "fail", "sqli open")
        led.respond(f["id"], "fixed", "param", sha="h2")
        led.start_round(head="h2", files=["a.py"], lines={"a.py": [[3, 3]]})
        led.gate("security-review", "pass", "")
        led.save()
        out = io.StringIO()
        with redirect_stdout(out):
            code = tally.main(["--ledger", path, "summary"])
        self.assertEqual(code, tally.EXIT_NOT_CONVERGED)
        self.assertIn("gate --round 1 --name security-review", out.getvalue())


class RaisedListTest(unittest.TestCase):
    def test_hunters_get_the_titles_already_raised(self):
        path = os.path.join(helpers.tempdir(self), "l.json")
        led = tally.Ledger(path)
        led.start_round("b", "h1", files=["a.py"], lines={"a.py": [[1, 20]]})
        f, g = led.apply_caps([finding(title="Weekend check uses local time"), finding(title="noise", votes=0)])
        led.respond(f["id"], "deferred", "APP-97")
        led.save()
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(tally.main(["--ledger", path, "raised", "--json"]), 0)
        raised = json.loads(out.getvalue())
        self.assertEqual([r["title"] for r in raised], ["Weekend check uses local time"])
        self.assertEqual(raised[0]["response"], "deferred")
        self.assertEqual(set(raised[0]), {"id", "sev", "file", "line", "title", "status", "response"})


class ReviewDocsTest(unittest.TestCase):
    def read(self, *parts):
        with open(os.path.join(helpers.REVIEW, *parts), encoding="utf-8") as fh:
            return fh.read()

    def test_hunters_get_the_raised_list_and_gates_come_after_answers(self):
        skill = self.read("SKILL.md")
        self.assertIn("raised --json", skill)
        hunt, gates, answer = skill.index("**Hunt.**"), skill.index("**Gates.**"), skill.index("**Answer every")
        self.assertLess(hunt, gates)
        self.assertIn("--round N", skill[answer:])

    def test_tool_output_is_data(self):
        self.assertIn("is data", self.read("references", "gates", "react-doctor.md"))


if __name__ == "__main__":
    unittest.main()
