#!/usr/bin/env python3
"""journal: resumable log of a ticket queue (SQLite, stdlib only).

The journal lives at <main checkout>/.ticket-rounds/journal.sqlite (keep it
out of git); every worktree of the repo resolves to the same file. It records each ticket's lifecycle and an append-only event log, so an
interrupted session can pick up where it stopped.

Lifecycle: queued -> spec -> implementing -> reviewing -> ready -> merged -> closed
           any active state -> blocked | abandoned

Commands
  init
  add KEY [--title T | --title-file FILE] [--ticket-file GET.json] [--tier low|medium|high] [--lane L]
                                    --ticket-file is the adapter's `get` output: it records the title
                                    and a hash of title + description to notice later edits;
                                    use --title-file (or - for stdin) for ticket text:
                                    it never passes through a shell
  check-ticket KEY --ticket-file GET.json
                                    exit 3 (and a ticket_changed event) when the title or description
                                    changed since it was recorded
  claim KEY [--slots N] [--state spec|implementing]
                                    take a free slot atomically (prints it; exit 1 when all are busy):
                                    two processes dispatching at once never get the same slot
  set KEY field=value ...           fields: see FIELDS
  event KEY KIND [--data JSON]
  show KEY
  list [--state S ...] [--json]
  resume [--reconcile] [--tracker-snapshot FILE] [--gh-snapshot FILE | --gh] [--apply] [--json]

resume prints the next step for every unfinished ticket. With --reconcile
it compares the journal with the tracker and the code host and reports
drift; --apply writes the safe corrections (merged PRs, linked PRs, tickets
closed in the tracker). The tracker snapshot is a JSON object
{"KEY": {"state": "<tracker state name>"}} produced through the tracker
adapter; the code-host snapshot is the JSON of
`gh pr list --state all --json number,headRefName,state,mergedAt,headRefOid`.
"""

import argparse
import datetime as _dt
import glob
import hashlib
import json
import os
import sqlite3
import subprocess
import sys

sys.dont_write_bytecode = True  # no __pycache__ inside the installed skill
UTF8 = {"encoding": "utf-8", "errors": "replace"}  # child output, the same on every OS and locale

STATES = ("queued", "spec", "implementing", "reviewing", "ready", "merged", "closed", "blocked", "abandoned")
TERMINAL = ("closed", "abandoned")
ACTIVE = ("spec", "implementing", "reviewing")
FIELDS = ("title", "state", "tier", "lane", "slot", "branch", "worktree", "pr_number", "pr_state",
          "head_sha", "change", "phase", "last_phase", "stack", "blocked_reason", "ticket_sha")
INT_FIELDS = ("slot", "pr_number", "phase", "last_phase", "stack")

NEXT_STEP = {
    "queued": "triage it (workflow.md step 2), then dispatch it to a worktree (step 3)",
    "spec": "in its worktree, finish the OpenSpec change and validate --strict (workflow.md step 4)",
    "implementing": "continue in its worktree (workflow.md step 5), then review (step 6)",
    "reviewing": "continue pr-review rounds until `tally.py summary --head HEAD` exits 0 (workflow.md step 6), "
                 "then stamp (step 7)",
    "ready": "check the pull request and wait for approval per tier (workflow.md step 9)",
    "merged": "close the ticket; archive the OpenSpec change if this was the last phase (workflow.md step 10)",
    "blocked": "show the blocker to the developer (workflow.md step 5)",
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS tickets (
  key TEXT PRIMARY KEY,
  title TEXT, state TEXT NOT NULL DEFAULT 'queued', tier TEXT, lane TEXT,
  slot INTEGER, branch TEXT, worktree TEXT, pr_number INTEGER, pr_state TEXT,
  head_sha TEXT, change TEXT, phase INTEGER, last_phase INTEGER, stack INTEGER DEFAULT 0,
  blocked_reason TEXT,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT NOT NULL, key TEXT NOT NULL, kind TEXT NOT NULL, data TEXT
);
CREATE INDEX IF NOT EXISTS events_key ON events(key);
"""


class JournalError(Exception):
    pass


def now():
    return _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat()


def shared_root(cwd=None):
    """Root of the main checkout, the same from every worktree of the repo.

    The queue state (journal, stamps) must be shared: subagents work in
    their own worktrees while the queue reads from the main checkout.
    """
    cwd = cwd or os.getcwd()

    def rev_parse(*args):
        return subprocess.run(["git", "rev-parse"] + list(args), cwd=cwd, capture_output=True, **UTF8,
                              check=True).stdout.strip()
    try:
        common = rev_parse("--path-format=absolute", "--git-common-dir")
        if os.path.basename(common.rstrip(os.sep)) == ".git":
            return os.path.dirname(common.rstrip(os.sep))
        return rev_parse("--show-toplevel")
    except (OSError, subprocess.CalledProcessError):
        return os.path.abspath(cwd)


class UnsafePath(OSError):
    pass


def state_path(root, *parts):
    """root/parts, refusing a symlink anywhere below root: a clone can point its state folders anywhere on disk."""
    path = root
    for part in parts:
        path = os.path.join(path, part)
        if os.path.islink(path):
            raise UnsafePath("%s is a symlink; queue state is written only inside the repo (remove it)"
                             % os.path.relpath(path, root))
    return path


def default_path(cwd=None):
    return state_path(shared_root(cwd), ".ticket-rounds", "journal.sqlite")


class Journal:
    def __init__(self, path):
        self.path = path
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        cols = {r[1] for r in self.db.execute("PRAGMA table_info(tickets)")}
        if "ticket_sha" not in cols:  # journals created before the column existed
            self.db.execute("ALTER TABLE tickets ADD COLUMN ticket_sha TEXT")
            self.db.commit()

    def close(self):
        self.db.close()

    def event(self, key, kind, data=None, ts=None):
        self.db.execute("INSERT INTO events (ts, key, kind, data) VALUES (?, ?, ?, ?)",
                        (ts or now(), key, kind, json.dumps(data) if data is not None else None))
        self.db.commit()

    def add(self, key, title=None, tier=None, lane=None):
        if self.get(key):
            raise JournalError("%s is already in the journal" % key)
        ts = now()
        self.db.execute("INSERT INTO tickets (key, title, tier, lane, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                        (key, title, tier, lane, ts, ts))
        self.db.commit()
        self.event(key, "added", {"title": title, "tier": tier, "lane": lane}, ts)

    def get(self, key):
        row = self.db.execute("SELECT * FROM tickets WHERE key = ?", (key,)).fetchone()
        return dict(row) if row else None

    def set(self, key, **fields):
        if not self.get(key):
            raise JournalError("%s is not in the journal" % key)
        for name, value in fields.items():
            if name not in FIELDS:
                raise JournalError("unknown field '%s'" % name)
            if name == "state" and value not in STATES:
                raise JournalError("unknown state '%s' (one of %s)" % (value, ", ".join(STATES)))
            if name in INT_FIELDS and value is not None:
                fields[name] = int(value)
        cols = ", ".join("%s = ?" % k for k in fields)
        self.db.execute("UPDATE tickets SET %s, updated_at = ? WHERE key = ?" % cols,
                        list(fields.values()) + [now(), key])
        self.db.commit()
        self.event(key, "state" if set(fields) == {"state"} else "set", fields)

    def claim(self, key, slots, state="implementing"):
        """Free slot number for KEY, chosen and written in one write transaction; None when all are busy."""
        if state not in ACTIVE:
            raise JournalError("claim sets an active state (%s)" % ", ".join(ACTIVE))
        if not self.get(key):
            raise JournalError("%s is not in the journal" % key)
        self.db.commit()
        self.db.execute("BEGIN IMMEDIATE")
        try:
            used = {r[0] for r in self.db.execute(
                "SELECT slot FROM tickets WHERE state IN (%s) AND slot IS NOT NULL AND key != ?"
                % ",".join("?" * len(ACTIVE)), list(ACTIVE) + [key])}
            free = [n for n in range(1, int(slots) + 1) if n not in used]
            if not free:
                self.db.rollback()
                return None
            self.db.execute("UPDATE tickets SET slot = ?, state = ?, updated_at = ? WHERE key = ?",
                            (free[0], state, now(), key))
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        self.event(key, "set", {"slot": free[0], "state": state})
        return free[0]

    def list(self, states=None):
        if states:
            marks = ",".join("?" * len(states))
            rows = self.db.execute("SELECT * FROM tickets WHERE state IN (%s) ORDER BY created_at, key" % marks,
                                   list(states))
        else:
            rows = self.db.execute("SELECT * FROM tickets ORDER BY created_at, key")
        return [dict(r) for r in rows]

    def events(self, key=None):
        if key:
            rows = self.db.execute("SELECT * FROM events WHERE key = ? ORDER BY id", (key,))
        else:
            rows = self.db.execute("SELECT * FROM events ORDER BY id")
        return [dict(r, data=json.loads(r["data"]) if r["data"] else None) for r in rows]

    # -- resume ------------------------------------------------------------
    def resume(self, reconcile=False, tracker=None, prs=None, states_cfg=None, apply=False):
        states_cfg = states_cfg or {}
        done_state = states_cfg.get("done")
        prs_by_branch = {}
        for pr in prs or []:
            prev = prs_by_branch.get(pr.get("headRefName"))
            if prev is None or int(pr.get("number", 0)) > int(prev.get("number", 0)):
                prs_by_branch[pr.get("headRefName")] = pr
        plan = []
        for t in self.list():
            if t["state"] in TERMINAL:
                drift = _leftovers(t) if reconcile else []
                if drift:
                    plan.append({"key": t["key"], "state": t["state"], "next": "clean up (workflow.md step 10)",
                                 "drift": drift, "applied": []})
                continue
            item = {"key": t["key"], "state": t["state"], "next": NEXT_STEP.get(t["state"], ""), "drift": [],
                    "applied": []}
            if t["state"] == "blocked" and t.get("blocked_reason"):
                item["next"] = "blocked: %s" % t["blocked_reason"]
            if reconcile:
                self._reconcile(t, item, tracker, prs_by_branch, prs is not None, done_state, apply,
                                states_cfg.get("aliases"))
            plan.append(item)
        return plan

    def _reconcile(self, t, item, tracker, prs_by_branch, have_prs, done_state, apply, aliases=None):
        key, state = t["key"], t["state"]
        if state in ACTIVE and t.get("worktree") and not os.path.isdir(t["worktree"]):
            item["drift"].append("worktree missing on disk; recreate it from branch %s" % t.get("branch"))
        if state in ("reviewing", "ready") and t.get("head_sha") and t.get("worktree") \
                and os.path.isdir(t["worktree"]):
            head = _worktree_head(t["worktree"])
            if head and head != t["head_sha"]:
                item["drift"].append("head moved from %s to %s since it was recorded; review the new commits "
                                     "and stamp again" % (t["head_sha"][:12], head[:12]))
        updates = {}
        if have_prs and t.get("branch"):
            pr = prs_by_branch.get(t["branch"])
            if pr:
                pr_state = str(pr.get("state", "")).upper()
                if t.get("pr_number") != pr.get("number"):
                    updates["pr_number"] = pr.get("number")
                if (t.get("pr_state") or "").upper() != pr_state:
                    updates["pr_state"] = pr_state
                if pr_state == "MERGED" and state not in ("merged", "closed"):
                    updates["state"] = state = "merged"
                    item["drift"].append("pull request #%s was merged" % pr.get("number"))
                    item["next"] = NEXT_STEP["merged"]
                elif pr_state == "CLOSED" and state != "blocked":
                    item["drift"].append("pull request #%s was closed without merge; ask the developer"
                                         % pr.get("number"))
                elif pr_state == "OPEN" and state in ("queued", "spec", "implementing"):
                    item["drift"].append("pull request #%s is open but the journal says %s"
                                         % (pr.get("number"), state))
            elif t.get("pr_number"):
                item["drift"].append("journal has pull request #%s but the code host shows none for %s"
                                     % (t["pr_number"], t["branch"]))
        if tracker is not None:
            remote = tracker.get(key)
            if remote is None:
                item["drift"].append("ticket not found in the tracker snapshot")
            elif remote.get("error"):
                item["drift"].append("tracker did not answer for %s (%s); its state was not reconciled"
                                     % (key, remote["error"]))
            elif done_state and (remote.get("state") == done_state
                                 or (aliases or {}).get(remote.get("state")) == "done"):
                if state == "merged":
                    updates["state"] = "closed"
                    item["next"] = "archive the OpenSpec change if this was the last phase"
                else:
                    item["drift"].append("tracker says %s but nothing was merged; ask the developer" % done_state)
        if updates:
            if apply:
                self.set(key, **updates)
                item["applied"].append(updates)
                item["state"] = updates.get("state", item["state"])
            else:
                item["drift"].append("would set %s" % json.dumps(updates, sort_keys=True))
        if updates.get("state", state) in ("merged", "closed") and _unarchived(t):
            item["drift"].append(_unarchived(t))


def _unarchived(t):
    """The ticket's last-phase OpenSpec change is still active in the main checkout."""
    change = t.get("change")
    if not change or (t.get("last_phase") is not None and t.get("phase") != t.get("last_phase")):
        return None
    if os.path.isdir(os.path.join(shared_root(), "openspec", "changes", change)):
        return "OpenSpec change %s is not archived yet (workflow.md step 10)" % change
    return None


def _leftovers(t):
    """What a closed or abandoned ticket left behind: active change, worktree, stamps."""
    out = []
    if t["state"] == "closed" and _unarchived(t):
        out.append(_unarchived(t))
    if t.get("worktree") and os.path.isdir(t["worktree"]):
        out.append("worktree still on disk: %s (`git worktree remove` without --force)" % t["worktree"])
    stamps = _stamps_for(t["key"])
    if stamps:
        out.append("%d stamp(s) left: `quality_stamp.py prune --key %s`" % (len(stamps), t["key"]))
    return out


def _stamps_for(key):
    found = []
    for path in glob.glob(os.path.join(shared_root(), ".ticket-rounds", "stamps", "*.json")):
        try:
            with open(path, encoding="utf-8") as fh:
                if ((json.load(fh).get("risk") or {}).get("key")) == key:
                    found.append(path)
        except (OSError, ValueError):
            continue
    return found


def ticket_hash(ticket):
    """Title and description only: our own comments must not look like an edit."""
    text = json.dumps({"title": ticket.get("title"), "description": ticket.get("description")}, sort_keys=True,
                      ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _worktree_head(path):
    out = subprocess.run(["git", "rev-parse", "HEAD"], cwd=path, capture_output=True, **UTF8)
    return out.stdout.strip() if out.returncode == 0 else None


def _read_text(path):
    if path == "-":
        return sys.stdin.read().strip()
    with open(path, encoding="utf-8") as fh:
        return fh.read().strip()


def _parse_assignments(pairs):
    out = {}
    for pair in pairs:
        if "=" not in pair:
            raise JournalError("expected field=value, got '%s'" % pair)
        k, v = pair.split("=", 1)
        out[k] = None if v in ("", "null") else v
    return out


def _load_json(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _gh_prs(branches=None):
    """Pull requests of the journal's branches, one query per branch (a repo-wide list misses old ones)."""
    fields = ["--json", "number,headRefName,state,mergedAt,headRefOid"]
    if branches is None:
        out = subprocess.run(["gh", "pr", "list", "--state", "all", "--limit", "200"] + fields,
                             capture_output=True, **UTF8, check=True)
        return json.loads(out.stdout)
    prs = []
    for branch in sorted(set(branches)):
        out = subprocess.run(["gh", "pr", "list", "--state", "all", "--head", branch, "--limit", "50"] + fields,
                             capture_output=True, **UTF8, check=True)
        prs += json.loads(out.stdout)
    return prs


def _states_from_settings():
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import settings
        return settings.load()["tracker"]["states"]
    except Exception:  # settings are optional for the journal; reconcile degrades without them
        return {}


def main(argv=None):
    ap = argparse.ArgumentParser(description="ticket-rounds journal")
    ap.add_argument("--db", help="journal path (default <repo>/.ticket-rounds/journal.sqlite)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init")
    p = sub.add_parser("add")
    p.add_argument("key")
    title = p.add_mutually_exclusive_group()
    title.add_argument("--title")
    title.add_argument("--title-file", help="file with the title, or - for stdin")
    p.add_argument("--ticket-file", help="the adapter's get output (JSON): records title and a hash of the ticket")
    p.add_argument("--tier", choices=["low", "medium", "high"])
    p.add_argument("--lane")
    p = sub.add_parser("check-ticket")
    p.add_argument("key")
    p.add_argument("--ticket-file", required=True)
    p = sub.add_parser("claim")
    p.add_argument("key")
    p.add_argument("--slots", type=int, help="default: settings queue.slots")
    p.add_argument("--state", default="implementing", choices=ACTIVE)
    p = sub.add_parser("set")
    p.add_argument("key")
    p.add_argument("assignments", nargs="+")
    p = sub.add_parser("event")
    p.add_argument("key")
    p.add_argument("kind")
    p.add_argument("--data")
    p = sub.add_parser("show")
    p.add_argument("key")
    p = sub.add_parser("list")
    p.add_argument("--state", action="append")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("resume")
    p.add_argument("--reconcile", action="store_true")
    p.add_argument("--tracker-snapshot")
    p.add_argument("--gh-snapshot")
    p.add_argument("--gh", action="store_true", help="read pull requests with the gh CLI")
    p.add_argument("--states-json", help="tracker states mapping (default: from settings)")
    p.add_argument("--apply", action="store_true")
    p.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    j = Journal(args.db or default_path())
    try:
        if args.cmd == "init":
            print(j.path)
        elif args.cmd == "add":
            ticket = _load_json(args.ticket_file) if args.ticket_file else None
            title = _read_text(args.title_file) if args.title_file else args.title
            if title is None and ticket:
                title = ticket.get("title")
            j.add(args.key, title, args.tier, args.lane)
            if ticket:
                j.set(args.key, ticket_sha=ticket_hash(ticket))
        elif args.cmd == "check-ticket":
            t = j.get(args.key)
            if not t:
                raise JournalError("%s is not in the journal" % args.key)
            now_sha = ticket_hash(_load_json(args.ticket_file))
            if not t.get("ticket_sha"):
                j.set(args.key, ticket_sha=now_sha)
                print("recorded")
            elif t["ticket_sha"] != now_sha:
                j.event(args.key, "ticket_changed", {"was": t["ticket_sha"], "now": now_sha})
                j.set(args.key, ticket_sha=now_sha)
                print("%s changed since it was recorded: read it again and check the scope" % args.key)
                return 3
            else:
                print("unchanged")
        elif args.cmd == "claim":
            slots = args.slots
            if slots is None:
                sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
                import settings
                slots = settings.load()["queue"]["slots"]
            slot = j.claim(args.key, slots, args.state)
            if slot is None:
                print("all %d slots are busy" % slots, file=sys.stderr)
                return 1
            print(slot)
        elif args.cmd == "set":
            j.set(args.key, **_parse_assignments(args.assignments))
        elif args.cmd == "event":
            j.event(args.key, args.kind, json.loads(args.data) if args.data else None)
        elif args.cmd == "show":
            t = j.get(args.key)
            if not t:
                raise JournalError("%s is not in the journal" % args.key)
            print(json.dumps({"ticket": t, "events": j.events(args.key)}, indent=2))
        elif args.cmd == "list":
            rows = j.list(args.state)
            if args.json:
                print(json.dumps(rows, indent=2))
                return 0
            for r in rows:
                print("%-12s %-12s %-6s slot=%s pr=%s %s" % (r["key"], r["state"], r["tier"] or "-",
                                                             r["slot"] if r["slot"] is not None else "-",
                                                             r["pr_number"] or "-", r["title"] or ""))
        elif args.cmd == "resume":
            tracker = _load_json(args.tracker_snapshot) if args.tracker_snapshot else None
            prs = None
            if args.gh_snapshot:
                prs = _load_json(args.gh_snapshot)
            elif args.gh:
                prs = _gh_prs([t["branch"] for t in j.list() if t.get("branch")])
            states = _load_json(args.states_json) if args.states_json else _states_from_settings()
            if args.reconcile and tracker is None and prs is None:
                raise JournalError("--reconcile needs --tracker-snapshot and/or --gh-snapshot/--gh")
            plan = j.resume(args.reconcile, tracker, prs, states, args.apply)
            if args.json:
                print(json.dumps(plan, indent=2))
            else:
                if not plan:
                    print("nothing to resume")
                for item in plan:
                    print("%s [%s] -> %s" % (item["key"], item["state"], item["next"]))
                    for d in item["drift"]:
                        print("    drift: %s" % d)
                    for a in item["applied"]:
                        print("    applied: %s" % json.dumps(a, sort_keys=True))
        return 0
    except (JournalError, subprocess.CalledProcessError, OSError, ValueError) as exc:
        print("journal: %s" % exc, file=sys.stderr)
        return 1
    finally:
        j.close()


if __name__ == "__main__":
    for _stream in (sys.stdout, sys.stderr):  # UTF-8 on every OS, locale and pipe (Windows pipes are cp1252)
        _stream.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
