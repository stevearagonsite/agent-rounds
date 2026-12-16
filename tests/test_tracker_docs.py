"""Every adapter answers the contract's questions: keys, identity, states, failures, pages."""

import os
import re
import unittest

import helpers  # noqa: F401  (puts the scripts on sys.path)
import tracker_check


class AdapterDocsTest(unittest.TestCase):
    SECTIONS = ("## Credentials", "## refs", "## Keys", "## Identity", "## States", "## Failures")

    def read(self, name):
        with open(os.path.join(tracker_check.PKG_TRACKERS, name + ".md"), encoding="utf-8") as fh:
            return fh.read()

    def test_contract_defines_keys_identity_states_and_shapes(self):
        text = self.read("contract")
        for heading in ("## Keys", "## Identity", "## States", "## Output", "## Failures"):
            self.assertIn(heading, text)

    def test_template_and_adapters_answer_the_same_questions(self):
        for name in ("_template", "linear", "jira", "github-issues", "trello"):
            text = self.read(name)
            for heading in self.SECTIONS:
                self.assertIn(heading, text, "%s lacks %s" % (name, heading))

    def test_http_errors_are_never_read_as_results(self):
        for name in ("jira", "trello"):
            for fn in re.findall(r"^\w+\(\) \{ curl[^\n]*", self.read(name), re.M):
                self.assertIn("--fail-with-body", fn, name)
        self.assertRegex(self.read("linear"), r"`errors`")

    def test_lists_request_their_pages(self):
        self.assertIn("pageInfo", self.read("linear").split("**get(key)**")[0].split("**list_mine(states)**")[1])
        self.assertIn("nextPageToken", self.read("jira"))


if __name__ == "__main__":
    unittest.main()
