"""The docs say what the scripts do: statuses, candidate format, file names between steps, commands."""

import os
import re
import unittest

import helpers


def read(*parts):
    with open(os.path.join(*parts), encoding="utf-8") as fh:
        return fh.read()


class PrReviewDocsTest(unittest.TestCase):
    def test_every_status_tally_sets_is_in_the_status_table(self):
        code = read(helpers.REVIEW, "scripts", "tally.py")
        statuses = set(re.findall(r'f\["status"\](?:, f\["\w+"\])? = "([a-z-]+)"', code))
        self.assertIn("merged", statuses)
        table = read(helpers.REVIEW, "references", "findings.md").split("## Statuses", 1)[1].split("\n## ", 1)[0]
        documented = set(re.findall(r"^\| `([a-z-]+)` \|", table, re.M))
        self.assertEqual(statuses - documented, set())

    def test_votes_are_described_as_cited_answers_not_a_number(self):
        text = read(helpers.REVIEW, "references", "findings.md")
        self.assertNotIn("whole number", text)
        self.assertRegex(text, r"`votes` is not a\s+list of cited answers")

    def test_hunters_write_the_file_that_merge_reads(self):
        skill = read(helpers.REVIEW, "SKILL.md")
        merge_in = re.search(r"tally\.py merge --in (\S+)", skill).group(1)
        hunt = skill.split("**Hunt.**", 1)[1].split("**Gates.**", 1)[0]
        self.assertIn("`%s`" % merge_in, hunt)
        self.assertEqual(re.search(r"tally\.py merge --in (\S+)", read(helpers.REVIEW, "references", "panel.md"))
                         .group(1), merge_in)


class TicketRoundsDocsTest(unittest.TestCase):
    def test_triage_records_the_ticket_hash_everywhere(self):
        # without --ticket-file the first check-ticket only records, so an edit since triage goes unseen
        for name in ("SKILL.md", os.path.join("references", "workflow.md")):
            for line in re.findall(r"(?:journal\.py|\bJ) add [^\n`]*", read(helpers.TICKET, name)):
                self.assertIn("--ticket-file", line, "%s: %s" % (name, line))

    def test_journal_usage_keeps_each_note_under_its_command(self):
        doc = read(helpers.TICKET, "scripts", "journal.py").split('"""', 2)[1]
        add = doc.split("  add KEY", 1)[1].split("  check-ticket", 1)[0]
        self.assertIn("--title-file (or - for stdin)", add)


if __name__ == "__main__":
    unittest.main()
