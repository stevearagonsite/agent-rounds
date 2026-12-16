"""ticket-rounds: edge cases found in the critical review (each one failed before its fix)."""

import contextlib
import http.client
import io
import json
import os
import re
import subprocess
import unittest
from unittest import mock

import helpers
import journal
import notify
import preflight
import quality_stamp as qs
import queue_state
import risk_tier
import settings
import system1
import tracker_check


def git(repo, *args):
    return subprocess.run(["git"] + list(args), cwd=repo, check=True, capture_output=True, text=True).stdout.strip()


@contextlib.contextmanager
def chdir(path):
    old = os.getcwd()
    os.chdir(path)
    try:
        yield
    finally:
        os.chdir(old)


def write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh)


class NoShellTest(unittest.TestCase):
    """Windows without a POSIX shell: report a clear failure, never a traceback."""

    def setUp(self):
        self.empty = helpers.tempdir(self)

    def test_disk_check_does_not_need_sh_or_df(self):
        with mock.patch.dict(os.environ, {"PATH": self.empty}):
            pct = queue_state.free_disk_pct(helpers.tempdir(self))
        self.assertIsInstance(pct, float)
        self.assertTrue(0 <= pct <= 100)

    def test_stamp_run_without_sh_is_a_failed_run(self):
        with mock.patch.dict(os.environ, {"PATH": self.empty}):
            res = qs.run_check("tests", "true", helpers.tempdir(self))
        self.assertNotEqual(res["exit"], 0)
        self.assertIn("sh", " ".join(res["tail"]))

    def test_notify_command_without_sh_is_a_delivery_failure(self):
        cfg = {"adapter": "command", "command": "cat", "events_by_tier": {"low": ["blocked"]}}
        res = notify.send(cfg, "blocked", "low", "K-1", "msg", env={"PATH": self.empty})
        self.assertFalse(res["sent"])
        self.assertIn("error", res)

    def test_system1_command_without_sh_falls_back_to_core(self):
        cfg = {"provider": "command", "command": "cat", "decisions": {"prioritize": "primary"}}
        with mock.patch.dict(os.environ, {"PATH": self.empty}):
            res = system1.decide(cfg, "prioritize", ["A-1", "A-2"], "A-1", "q")
        self.assertEqual((res["choice"], res["source"]), ("A-1", "core"))
        self.assertTrue(res["error"])


class System1Test(unittest.TestCase):
    def test_nan_or_out_of_range_confidence_never_wins(self):
        cfg = {"provider": "openai", "model": "m", "min_confidence": 0.7, "decisions": {"prioritize": "primary"}}
        for raw in ('{"choice": "A-2", "confidence": NaN}', '{"choice": "A-2", "confidence": 95}',
                    '{"choice": "A-2", "confidence": "high"}'):
            ans = system1.parse_answer(raw)

            class P:
                def decide(self, *a, **k):
                    return ans
            res = system1.decide(cfg, "prioritize", ["A-1", "A-2"], "A-1", "q", provider=P())
            self.assertEqual(res["choice"], "A-1", raw)

    def test_truncated_http_response_falls_back(self):
        def opener(req, timeout=None):
            class R:
                def __enter__(self):
                    return self

                def __exit__(self, *a):
                    return False

                def read(self):
                    raise http.client.IncompleteRead(b"{")
            return R()
        prov = system1.HttpProvider("openai", {"model": "m"}, env={"OPENAI_API_KEY": "k"}, opener=opener)
        cfg = {"provider": "openai", "model": "m", "decisions": {"prioritize": "primary"}}
        res = system1.decide(cfg, "prioritize", ["A-1", "A-2"], "A-1", "q", provider=prov)
        self.assertEqual(res["source"], "core")
        self.assertTrue(res["error"])

    def test_log_is_shared_by_worktrees(self):
        repo = helpers.git_repo(self)
        helpers.commit(repo, {"a": "1\n"})
        wt = os.path.join(helpers.tempdir(self), "wt with space")
        git(repo, "worktree", "add", "-q", "-b", "feat", wt)
        system1._file_logger(wt)({"decision": "prioritize"})
        self.assertTrue(os.path.isfile(os.path.join(repo, ".ticket-rounds", "system1.jsonl")))
        self.assertFalse(os.path.exists(os.path.join(wt, ".ticket-rounds")))


class StampDirtyTest(unittest.TestCase):
    def test_stamp_refuses_uncommitted_or_untracked_files(self):
        repo = helpers.git_repo(self)
        with open(os.path.join(repo, ".gitignore"), "w") as fh:
            fh.write(".ticket-rounds/\n")
        sha = helpers.commit(repo, {"app.py": "x = 1\n"})
        with open(os.path.join(repo, "needed_by_tests.py"), "w") as fh:
            fh.write("y = 2\n")
        summary = {"head": sha, "converged": True}
        data = qs.stamp(repo, "HEAD", summary, [("tests", "test -f needed_by_tests.py")])
        self.assertFalse(data["ok"])
        self.assertTrue(any("not committed" in r for r in data["reasons"]), data["reasons"])


class StampStateDirTest(unittest.TestCase):
    def test_queue_state_dirs_do_not_count_as_dirty(self):
        # the journal and stamps live in <main checkout>/.ticket-rounds/ even when .gitignore lacks it
        repo = helpers.git_repo(self)
        sha = helpers.commit(repo, {"app.py": "x = 1\n"})
        for d in (".ticket-rounds", ".pr-review"):
            os.makedirs(os.path.join(repo, d))
            with open(os.path.join(repo, d, "state.json"), "w") as fh:
                fh.write("{}")
        data = qs.stamp(repo, "HEAD", {"head": sha, "converged": True}, [("tests", "true")])
        self.assertTrue(data["ok"], data["reasons"])

    def test_tracked_repo_layer_edits_still_count(self):
        repo = helpers.git_repo(self)
        write_json(os.path.join(repo, ".ticket-rounds", "config.json"), {"qa": {"smoke_cmd": "make smoke"}})
        sha = helpers.commit(repo, {"app.py": "x = 1\n"})
        write_json(os.path.join(repo, ".ticket-rounds", "config.json"), {"qa": {"smoke_cmd": "true"}})
        data = qs.stamp(repo, "HEAD", {"head": sha, "converged": True}, [])
        self.assertFalse(data["ok"])


class RiskTierTest(unittest.TestCase):
    def setUp(self):
        self.repo = helpers.git_repo(self)
        write_json(os.path.join(self.repo, ".ticket-rounds", "config.json"), {"extensions_dir": "rules"})
        write_json(os.path.join(self.repo, "rules", "blocked.json"), {"paths": ["vendor/**"], "reason": "upstream"})
        self.base = helpers.commit(self.repo, {"src/app.py": "a\n"})

    def run_main(self, cwd, *argv):
        with chdir(cwd), helpers.quiet():
            return risk_tier.main(list(argv))

    def test_uses_configured_extensions_dir_from_any_cwd(self):
        self.assertEqual(self.run_main(self.repo, "--paths", "vendor/lib.py"), 3)
        self.assertEqual(self.run_main(os.path.join(self.repo, "src"), "--paths", "vendor/lib.py"), 3)

    def test_diff_base_is_never_an_option(self):
        out = os.path.join(self.repo, "written-by-git")
        self.assertEqual(self.run_main(self.repo, "--diff=--output=" + out), 1)
        self.assertFalse(os.path.exists(out))

    def test_checks_the_real_diff(self):
        helpers.commit(self.repo, {"vendor/lib.py": "patched\n"})
        self.assertEqual(self.run_main(self.repo, "--diff", self.base), 3)


class TrackerCheckTest(unittest.TestCase):
    def test_crlf_adapter(self):
        ext = helpers.tempdir(self)
        os.makedirs(os.path.join(ext, "trackers"))
        with open(os.path.join(ext, "trackers", "mine.md"), "w", newline="") as fh:
            fh.write("---\r\nadapter: mine\r\ncapabilities: [get, comment]\r\n---\r\n\r\n# Mine\r\n")
        self.assertEqual(tracker_check.inspect("mine", ext)["capabilities"], ["get", "comment"])


class SettingsTypesTest(unittest.TestCase):
    def test_wrong_types_are_reported_not_raised(self):
        repo = helpers.git_repo(self)
        user = os.path.join(helpers.tempdir(self), "user.json")
        write_json(user, {"extensions_dir": None, "review": {"panel": {"voters": "3", "min_votes": 2}},
                          "tracker": {"adapter": "linear"}})
        problems = settings.validate(settings.load(repo, user))
        self.assertTrue(any("panel" in p for p in problems), problems)
        res = preflight.run(repo, user)
        self.assertFalse(res["ok"])
        self.assertFalse(res["checks"][0]["ok"])


class ResumeHeadTest(unittest.TestCase):
    def test_head_moved_after_the_stamp_is_drift(self):
        repo = helpers.git_repo(self)
        old = helpers.commit(repo, {"a": "1\n"})
        helpers.commit(repo, {"a": "2\n"}, "pushed after the stamp")
        j = journal.Journal(os.path.join(helpers.tempdir(self), "j.sqlite"))
        self.addCleanup(j.close)
        j.add("K-1")
        j.set("K-1", state="ready", worktree=repo, branch="main", head_sha=old)
        plan = j.resume(reconcile=True, prs=[])
        self.assertTrue(any("head moved" in d for d in plan[0]["drift"]), plan[0]["drift"])


class ShellSafetyTest(unittest.TestCase):
    """Ticket text must never be pasted inside a shell string the agent types."""

    def test_docs_pass_ticket_text_through_files(self):
        docs = [os.path.join(helpers.TICKET, "SKILL.md"), os.path.join(helpers.TICKET, "references", "workflow.md")]
        docs += [os.path.join(helpers.TICKET, "references", "trackers", n)
                 for n in os.listdir(os.path.join(helpers.TICKET, "references", "trackers"))]
        bad = re.compile(r'--(title|message|body|note) "\.\.\."|"text=<body>"|"text":"\.\.\."|\$b:String')
        for path in docs:
            with open(path, encoding="utf-8") as fh:
                m = bad.search(fh.read())
            self.assertIsNone(m, "%s: %s" % (os.path.basename(path), m and m.group(0)))

    def test_review_work_files_live_in_ignored_folders(self):
        # the stamp refuses untracked files, so review artifacts must not land in the worktree root
        with open(os.path.join(helpers.REVIEW, "SKILL.md"), encoding="utf-8") as fh:
            self.assertNotRegex(fh.read(), r"--in candidates\.json")

    def test_contract_defines_failures(self):
        for name in ("contract.md", "_template.md"):
            with open(os.path.join(helpers.TICKET, "references", "trackers", name), encoding="utf-8") as fh:
                self.assertIn("## Failures", fh.read(), name)

    def test_title_and_message_files(self):
        hostile = 'Fix "$(rm -rf ~)" `id` ñandú'
        path = os.path.join(helpers.tempdir(self), "title.txt")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(hostile + "\n")
        db = os.path.join(helpers.tempdir(self), "j.sqlite")
        with helpers.quiet():
            self.assertEqual(journal.main(["--db", db, "add", "K-1", "--title-file", path]), 0)
        j = journal.Journal(db)
        self.addCleanup(j.close)
        self.assertEqual(j.get("K-1")["title"], hostile)
        args = notify.build_parser().parse_args(["--event", "blocked", "--tier", "low", "--message-file", path])
        self.assertEqual(notify.read_message(args), hostile)

    def test_branch_name_from_a_hostile_title(self):
        cfg = settings.load(helpers.git_repo(self), "/nonexistent")
        name = settings.branch_name(cfg, "ABC-12", "Feature", 'Fix "$(rm -rf ~)" `id` \u00f1and\u00fa;|&')
        self.assertEqual(name, "feature/ABC-12-fix-rm-rf-id-nandu")
        with self.assertRaises(settings.SettingsError):
            settings.branch_name(cfg, "abc-12; rm -rf ~", "feature", "x")
        cfg["tracker"]["branch_pattern"] = "feat/{key}-{type}"
        with self.assertRaises(settings.SettingsError):
            settings.branch_name(cfg, "ABC-12", "feature", "x")


if __name__ == "__main__":
    unittest.main()
