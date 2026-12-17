#!/usr/bin/env python3
"""tally: the ledger of a local pr-review.

One JSON ledger per branch records every round (pinned base..head range and
the lines it touched), the findings that survived the panel, their
responses, the gates and the suppress list.

Commands
  rounds [list]                       show the rounds
  rounds start [--base SHA] [--head SHA] [--change NAME] [--ticket-file FILE]
                                      --ticket-file: the ticket's text (JSON or text), passed by
                                      ticket-rounds; the ticket-spec gate compares the diff with it
                                      when there is no OpenSpec change
                                      open a round pinned to base..head. Round 1
                                      needs --base; later rounds start at the
                                      previous head, so only the new diff is
                                      reviewed. Exit 3 when the round cap is hit.
  replan --note TEXT                  record a rethink; the round cap restarts
  merge --in RAW.json --out CANDIDATES.json
                                      before the panel: candidates of the same class in the
                                      same file within 3 lines are one defect; keep one
  caps --in FINDINGS.json [--panel parallel|sequential]
                                      panel threshold, diff scope, suppress list,
                                      dedupe and per-severity caps on the
                                      current round's findings; --panel records
                                      how the three votes were taken
  raised [--json]                     findings already raised (kept by the panel), for the
                                      hunters of the next round: reuse their titles
  respond --id ID --kind KIND --note TEXT [--sha SHA]
  human-ack --id ID --by WHO --note TEXT
                                      a person accepts shipping a 🔴 answered `deferred`;
                                      only on that person's explicit word, recorded as given
                                      KIND: fixed | wontfix | false-positive | deferred
  suppress (--id ID | --fingerprint FP) --reason TEXT
  gate --name NAME --result pass|fail|skipped [--note TEXT] [--round N]
                                      every round needs its own required gates
  summary [--head REV] [--json] [--markdown]
                                      exit 0 converged, 1 a required gate has
                                      no result, 2 not converged. --head (use
                                      HEAD) fails when commits were added after
                                      the last reviewed head

Common options: --ledger PATH (default .pr-review/<branch>.json at the repo
root) and --config PATH (JSON with a `review` key; defaults ship in
references/defaults.json).
"""

import argparse
import datetime as _dt
import hashlib
import json
import os
import re
import subprocess
import sys

sys.dont_write_bytecode = True  # no __pycache__ inside the installed skill
UTF8 = {"encoding": "utf-8", "errors": "replace"}  # child output, the same on every OS and locale

SEVERITIES = ("red", "yellow", "purple")
EMOJI = {"red": "🔴", "yellow": "🟡", "purple": "🟣"}
RESPONSE_KINDS = ("fixed", "wontfix", "false-positive", "deferred")
GATE_RESULTS = ("pass", "fail", "skipped")
PANEL_MODES = ("parallel", "sequential")
EXIT_OK, EXIT_MISSING_GATE, EXIT_NOT_CONVERGED, EXIT_ROUND_CAP, EXIT_USAGE = 0, 1, 2, 3, 64

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULTS_PATH = os.path.join(os.path.dirname(HERE), "references", "defaults.json")


class TallyError(Exception):
    def __init__(self, msg, code=EXIT_USAGE):
        super().__init__(msg)
        self.code = code


def _now():
    return _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat()


def _git(args, cwd=None):
    try:
        out = subprocess.run(["git"] + args, cwd=cwd, capture_output=True, **UTF8, check=True)
    except (OSError, subprocess.CalledProcessError) as exc:
        raise TallyError("git %s failed: %s" % (" ".join(args), getattr(exc, "stderr", exc)))
    return out.stdout


def resolve(rev, cwd=None):
    """Commit sha of a revision; a value that git would read as an option is refused."""
    if not isinstance(rev, str) or not rev or rev.startswith("-"):
        raise TallyError("'%s' is not a revision" % rev)
    return _git(["rev-parse", "--verify", "--quiet", rev + "^{commit}"], cwd=cwd).strip()


_UNSEEN = re.compile("[\u0000-\u001f\u007f-\u009f\u00ad\u061c\u180e\u200b-\u200f\u2028-\u202e"
                     "\u2060-\u206f\ufeff\ufff9-\ufffb]")


def cell(value):
    """One markdown table cell: no line breaks, no column breaks, and invisible or bidi characters shown
    as \\uXXXX, so text from code or hunters cannot forge rows or hide what it says."""
    text = re.sub(r"[\r\n\t]+", " ", "" if value is None else str(value))
    text = _UNSEEN.sub(lambda m: "\\u%04x" % ord(m.group(0)), text)
    return text.replace("|", "\\|")


def deep_merge(base, over):
    out = dict(base)
    for k, v in (over or {}).items():
        out[k] = deep_merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def load_config(path=None):
    with open(DEFAULTS_PATH, encoding="utf-8") as fh:
        cfg = json.load(fh)["review"]
    if path:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        cfg = deep_merge(cfg, data.get("review", data))
    return cfg


WINDOWS_DEVICE = re.compile(r"^(con|prn|aux|nul|com[0-9]|lpt[0-9])(\.|$)", re.I)


def default_ledger_path():
    root = _git(["rev-parse", "--show-toplevel"]).strip()
    branch = _git(["rev-parse", "--abbrev-ref", "HEAD"]).strip()
    name = re.sub(r"[^A-Za-z0-9._-]+", "_", branch)
    if name != branch or WINDOWS_DEVICE.match(name):  # feat/x and feat_x, or two unicode names, must not share
        # a ledger; con.json or nul.json would be a device on Windows, not a file
        name += "-" + hashlib.sha1(branch.encode("utf-8")).hexdigest()[:8]
    return os.path.join(root, ".pr-review", name + ".json")


def fingerprint(f):
    key = "%s|%s" % (f.get("file", ""), re.sub(r"\s+", " ", str(f.get("title", "")).strip().lower()))
    return hashlib.sha1(key.encode("utf-8")).hexdigest()[:12]


def diff_scope(base, head, cwd=None):
    """Files and added/modified line ranges (in head) of base..head."""
    text = _git(["-c", "core.quotepath=false", "diff", "--unified=0", "--no-color", "--no-renames",
                 "%s..%s" % (base, head)], cwd=cwd)
    return parse_unified_zero(text)


_C_ESCAPES = {"a": 7, "b": 8, "t": 9, "n": 10, "v": 11, "f": 12, "r": 13, '"': 34, "\\": 92}


def unquote_path(path):
    """git quotes unusual paths C-style ("b/caf\\303\\251.py"); return the plain path."""
    if len(path) < 2 or not (path.startswith('"') and path.endswith('"')):
        return path
    body, out, i = path[1:-1], bytearray(), 0
    while i < len(body):
        ch = body[i]
        if ch == "\\" and i + 1 < len(body):
            nxt = body[i + 1]
            if nxt in "01234567" and re.match(r"[0-7]{3}", body[i + 1:i + 4]):
                out.append(int(body[i + 1:i + 4], 8))
                i += 4
                continue
            out.append(_C_ESCAPES.get(nxt, ord(nxt)))
            i += 2
            continue
        out += ch.encode("utf-8")
        i += 1
    return out.decode("utf-8", "replace")


def norm_path(path):
    """Repo-relative, forward slashes, no leading ./ (how hunters may write a diff path)."""
    if not isinstance(path, str):
        return path
    path = path.replace("\\", "/")
    while path.startswith("./"):
        path = path[2:]
    return path


def parse_unified_zero(text):
    files, lines, current, in_header = [], {}, None, False
    for raw in text.splitlines():
        if raw.startswith("diff --git "):
            in_header, current = True, None
        elif in_header and raw.startswith("+++ "):
            path = unquote_path(raw[4:].rstrip("\t\r\n"))
            current = None if path == "/dev/null" else re.sub(r"^b/", "", path)
            if current is not None and current not in files:
                files.append(current)
                lines.setdefault(current, [])
        elif in_header and raw.startswith("--- "):
            old = unquote_path(raw[4:].rstrip("\t\r\n"))
            if old != "/dev/null":
                old = re.sub(r"^a/", "", old)
                if old not in files:
                    files.append(old)
                    lines.setdefault(old, [])
        elif raw.startswith("@@"):
            in_header = False
            if current is None:
                continue
            m = re.match(r"@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@", raw)
            if m:
                start, count = int(m.group(1)), int(m.group(2) if m.group(2) is not None else 1)
                if count > 0:
                    lines[current].append([start, start + count - 1])
    return files, lines


def _is_ancestor(a, b, cwd=None):
    proc = subprocess.run(["git", "merge-base", "--is-ancestor", a, b], cwd=cwd, capture_output=True, **UTF8)
    if proc.returncode not in (0, 1):
        raise TallyError("git merge-base --is-ancestor failed: %s" % proc.stderr.strip())
    return proc.returncode == 0


def _as_int(value):
    if isinstance(value, bool):
        raise ValueError(value)
    return int(value)


VOTE_KINDS = ("yes", "no", "predates")
_CITE = re.compile(r"^\S+:\d+(?:-\d+)?$")
NEAR_LINES = 3


def _cited(vote, kind):
    return (isinstance(vote, dict) and vote.get("vote") == kind
            and bool(_CITE.match(str(vote.get("cite") or "").strip())))


def count_votes(raw):
    """(yes, predates) from the voters' answers; a vote without a file:line citation counts as no.

    An integer is accepted from callers of the Ledger API (tests); the CLI requires the answers."""
    votes = raw.get("votes", 0)
    if isinstance(votes, list):
        return sum(_cited(v, "yes") for v in votes), sum(_cited(v, "predates") for v in votes)
    return _as_int(votes), 0


def _class(raw):
    value = raw.get("class")
    return value.strip().lower() if isinstance(value, str) and value.strip() else None


def _add_instances(f, spots):
    """Instances of f's class, once each, never f's own place."""
    have = {(f["file"], f.get("line"))} | {(i["file"], i.get("line")) for i in f.get("instances", [])}
    for spot in spots:
        where = (spot["file"], spot.get("line"))
        if where not in have:
            f.setdefault("instances", []).append(spot)
            have.add(where)


def merge_duplicates(candidates):
    """Same class, same file, lines within NEAR_LINES: one defect seen by several hunters. Keep the first."""
    out = []
    for c in candidates:
        cls, line = _class(c), c.get("line")
        match = None
        if cls and line is not None:
            for o in out:
                if (_class(o) == cls and norm_path(o.get("file")) == norm_path(c.get("file"))
                        and o.get("line") is not None and abs(_as_int(o["line"]) - _as_int(line)) <= NEAR_LINES):
                    match = o
                    break
        if match is None:
            out.append(dict(c))
        else:
            match.setdefault("merged", []).append({"hunter": c.get("hunter"), "line": line, "title": c.get("title")})
    return out


def validate_candidates(findings):
    """Every problem in the hunters' output, by index; an empty list when all candidates are usable."""
    problems = []
    for i, f in enumerate(findings):
        if not isinstance(f, dict):
            problems.append("[%d] is not an object" % i)
            continue
        if f.get("sev") not in SEVERITIES:
            problems.append("[%d] sev must be red, yellow or purple, got %r" % (i, f.get("sev")))
        for key in ("file", "title"):
            if not isinstance(f.get(key), str) or not f[key].strip():
                problems.append("[%d] %s is required" % (i, key))
        votes = f.get("votes")
        if not isinstance(votes, list) or not all(isinstance(v, dict) and v.get("vote") in VOTE_KINDS
                                                  for v in votes):
            problems.append("[%d] votes must list each voter's answer, {\"vote\": yes|no|predates, "
                            "\"cite\": \"file:line\"}; a vote without a citation counts as no (got %r)"
                            % (i, votes))
        if f.get("class") is not None and not isinstance(f.get("class"), str):
            problems.append("[%d] class must be a short name" % i)
        for inst in f.get("instances") or []:
            if not isinstance(inst, dict) or not isinstance(inst.get("file"), str):
                problems.append("[%d] instances must be {\"file\", \"line\"} objects" % i)
                break
        if f.get("line") is not None:
            try:
                if _as_int(f["line"]) < 1:
                    raise ValueError
            except (TypeError, ValueError, OverflowError):
                problems.append("[%d] line must be one line number, got %.40r" % (i, f.get("line")))
    return problems


def _check_ledger_place(path):
    """The ledger is this machine's record of the review: never a file or a folder that came with the code."""
    folder = os.path.dirname(os.path.abspath(path))
    for p in (folder, path, path + ".tmp"):
        if os.path.islink(p):
            raise TallyError("%s is a symlink; the ledger is written only inside the repo (remove it)" % p)
    if os.path.isfile(path):
        proc = subprocess.run(["git", "ls-files", "--error-unmatch", "--", os.path.basename(path)], cwd=folder,
                              capture_output=True, **UTF8)
        if proc.returncode == 0:
            raise TallyError("%s is tracked by git: it came with the branch, not from this review. Remove it "
                             "from the branch (git rm --cached) and keep .pr-review/ ignored" % path)


class Ledger:
    def __init__(self, path, config_path=None):
        self.path = path
        _check_ledger_place(path)
        if os.path.isfile(path):
            with open(path, encoding="utf-8") as fh:
                self.data = json.load(fh)
            if config_path:
                self.data["config"] = load_config(config_path)
        else:
            self.data = {"version": 1, "config": load_config(config_path), "rounds": [],
                         "replans": [], "suppress": []}

    @property
    def cfg(self):
        return self.data["config"]

    @property
    def rounds(self):
        return self.data["rounds"]

    def current(self):
        if not self.rounds:
            raise TallyError("no round started; run `tally.py rounds start --base <sha>`")
        return self.rounds[-1]

    def save(self):
        _check_ledger_place(self.path)
        folder = os.path.dirname(os.path.abspath(self.path))
        os.makedirs(folder, exist_ok=True)
        keep_out = os.path.join(folder, ".gitignore")
        if os.path.basename(folder) == ".pr-review" and not os.path.lexists(keep_out):
            with open(keep_out, "w", encoding="utf-8") as fh:  # review files are never committed
                fh.write("*\n")
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(self.data, fh, indent=2, ensure_ascii=False)
            fh.write("\n")
        os.replace(tmp, self.path)

    def rounds_since_replan(self):
        last = max([r["after_round"] for r in self.data["replans"]] or [0])
        return len([r for r in self.rounds if r["n"] > last])

    # -- commands -----------------------------------------------------
    def start_round(self, base=None, head=None, change=None, files=None, lines=None, cwd=None, ticket_file=None):
        cap = self.cfg.get("round_cap")
        if cap and self.rounds_since_replan() >= cap:
            raise TallyError("round cap (%s) reached: stop patching and rethink the approach, then record it "
                             "with `tally.py replan --note ...`" % cap, EXIT_ROUND_CAP)
        pinned_to_previous = base is None
        if base is None:
            if not self.rounds:
                raise TallyError("round 1 needs --base (merge-base with the base branch)")
            base = self.rounds[-1]["head"]
        if files is None:
            base = resolve(base, cwd)
            head = resolve(head or "HEAD", cwd)
            if pinned_to_previous and base != head and not _is_ancestor(base, head, cwd):
                raise TallyError(
                    "the last reviewed head %s is not an ancestor of %s: history was rewritten (rebase or "
                    "amend). Start this round with --base <merge-base with the target branch>; findings "
                    "already answered still count as repeats" % (base[:12], head[:12]))
        elif head is None:
            raise TallyError("--head is required when the scope is injected")
        if base == head:
            raise TallyError("nothing new to review: %s is already the last reviewed head" % head[:12])
        ticket = self.rounds[-1].get("ticket") if self.rounds else None
        if ticket_file:
            try:
                with open(ticket_file, "rb") as fh:  # read as data: hashed, never interpreted
                    digest = hashlib.sha256(fh.read()).hexdigest()[:16]
            except OSError as exc:
                raise TallyError("cannot read the ticket file: %s" % exc)
            ticket = {"path": ticket_file, "sha": digest}
        if files is None:
            files, lines = diff_scope(base, head, cwd=cwd)
        prev_change = self.rounds[-1].get("change") if self.rounds else None
        rnd = {"n": len(self.rounds) + 1, "base": base, "head": head, "started": _now(),
               "change": change or prev_change, "files": files, "lines": lines or {},
               "ticket": ticket, "gates": {}, "findings": []}
        self.rounds.append(rnd)
        return rnd

    def replan(self, note):
        self.data["replans"].append({"after_round": len(self.rounds), "note": note, "at": _now()})

    def _in_scope(self, rnd, f):
        path = norm_path(f.get("file"))
        if path not in rnd["files"]:
            return False
        line = f.get("line")
        ranges = rnd["lines"].get(path)
        if line is None or not ranges:
            return True
        return any(a <= int(line) <= b for a, b in ranges)

    def apply_caps(self, findings, panel=None):
        rnd = self.current()
        if panel is not None:
            if panel not in PANEL_MODES:
                raise TallyError("panel must be one of %s" % ", ".join(PANEL_MODES))
            rnd["panel"] = panel
        panel = self.cfg.get("panel", {})
        min_votes = int(panel.get("min_votes", 2))
        suppressed = {s["fingerprint"] for s in self.data["suppress"]}
        answered_before = {f["fingerprint"]: f for r in self.rounds[:-1] for f in r["findings"]
                           if f.get("response")}
        seen = {f["fingerprint"] for f in rnd["findings"]}
        caps = self.cfg.get("caps", {})
        kept_by_sev = {s: len([f for r in self.rounds for f in r["findings"] if f["status"] == "open"
                               and f["sev"] == s and (r is rnd or f.get("promoted_in") == rnd["n"])])
                       for s in SEVERITIES}
        # Findings over the cap in earlier rounds never vanish: oldest first, they take this round's free slots.
        waiting = [f for r in self.rounds[:-1] for f in r["findings"]
                   if f["status"] == "over-cap" and not f.get("response")]
        for f in sorted(waiting, key=lambda w: SEVERITIES.index(w["sev"])):
            seen.add(f["fingerprint"])
            cap = caps.get(f["sev"])
            if cap is None or kept_by_sev[f["sev"]] < cap:
                f["status"], f["promoted_in"] = "open", rnd["n"]
                kept_by_sev[f["sev"]] += 1
        ordered = sorted(enumerate(findings), key=lambda p: (SEVERITIES.index(p[1]["sev"])
                                                             if p[1].get("sev") in SEVERITIES else 99,
                                                             -count_votes(p[1])[0], p[0]))
        by_class = {f["class"]: f for f in rnd["findings"]
                    if f.get("class") and f["status"] in ("open", "over-cap") and not f.get("response")}
        added = []
        for _, raw in ordered:
            if raw.get("sev") not in SEVERITIES:
                raise TallyError("finding without a valid sev (red|yellow|purple): %s" % raw.get("title"))
            f = {k: raw.get(k) for k in ("sev", "hunter", "file", "line", "title", "why", "suggestion")}
            f["file"] = norm_path(f["file"])
            f["line"] = _as_int(f["line"]) if f.get("line") is not None else None
            f["votes"], predates = count_votes(raw)
            f["class"] = _class(raw)
            if raw.get("merged"):
                f["merged"] = raw["merged"]
            f["fingerprint"] = raw.get("fingerprint") or fingerprint(f)
            if f["fingerprint"] in seen:
                continue
            seen.add(f["fingerprint"])
            if f["votes"] < min_votes and predates >= min_votes:
                # the panel says the defect is real but older than this diff: debt, reported as purple
                f["sev"], f["predates"], f["predates_votes"] = "purple", True, predates
            if f["votes"] < min_votes and not f.get("predates"):
                f["status"] = "rejected-by-panel"
            elif not (self._in_scope(rnd, f) or (f.get("predates") and f["file"] in rnd["files"])):
                f["status"] = "out-of-scope"
            elif f["fingerprint"] in suppressed:
                f["status"] = "suppressed"
            elif (f["fingerprint"] in answered_before
                  and answered_before[f["fingerprint"]]["response"]["kind"] != "fixed"):
                f["status"] = "repeat"
            else:
                if f["fingerprint"] in answered_before:
                    # answered `fixed`, yet the panel confirms it again on this round's diff: the fix did not hold
                    f["reopens"] = answered_before[f["fingerprint"]]["id"]
                self._sweep(rnd, f, raw.get("instances") or [])
                primary = by_class.get(f["class"]) if f["class"] else None
                if primary is not None and SEVERITIES.index(f["sev"]) < SEVERITIES.index(primary["sev"]):
                    primary = None  # a heavier instance never hides under a lighter finding: it leads the class
                    by_class.pop(f["class"])
                cap = caps.get(f["sev"])
                if primary is not None:
                    # class sweep: one finding per class, every instance listed under it, one cap slot
                    f["status"], f["merged_into"] = "merged", primary["id"]
                    _add_instances(primary, [{"file": f["file"], "line": f.get("line"), "title": f["title"]}]
                                   + f.get("instances", []))
                elif cap is not None and kept_by_sev[f["sev"]] >= cap:
                    f["status"] = "over-cap"
                else:
                    f["status"] = "open"
                    kept_by_sev[f["sev"]] += 1
            f["id"] = "R%d-%d" % (rnd["n"], len(rnd["findings"]) + 1)
            f["response"] = None
            rnd["findings"].append(f)
            added.append(f)
            if f["class"] and f["status"] in ("open", "over-cap") and f["class"] not in by_class:
                by_class[f["class"]] = f
        return added

    def _sweep(self, rnd, f, instances):
        """Instances of the finding's class that the sweep found: keep those on the round's diff."""
        kept, dropped = [], []
        for inst in instances:
            spot = {"file": norm_path(inst.get("file")), "line": inst.get("line")}
            if spot["line"] is not None:
                spot["line"] = _as_int(spot["line"])
            (kept if self._in_scope(rnd, spot) else dropped).append(spot)
        if kept:
            _add_instances(f, kept)
        if dropped:
            f["instances_dropped"] = ["%s:%s" % (d["file"], d["line"]) for d in dropped]

    def raised(self):
        """Findings the panel kept (open), with their answer: what hunters must not raise under a new title."""
        return [{"id": f["id"], "sev": f["sev"], "file": f["file"], "line": f.get("line"), "title": f["title"],
                 "status": f["status"], "response": (f.get("response") or {}).get("kind")}
                for r in self.rounds for f in r["findings"] if f["status"] == "open"]

    def find(self, fid):
        for r in self.rounds:
            for f in r["findings"]:
                if f["id"] == fid:
                    return f
        raise TallyError("no finding %s" % fid)

    def respond(self, fid, kind, note, sha=None):
        if kind not in RESPONSE_KINDS:
            raise TallyError("kind must be one of %s" % ", ".join(RESPONSE_KINDS))
        if not note or not note.strip():
            raise TallyError("a response needs a note")
        if kind == "fixed" and not sha:
            raise TallyError("a fixed response needs --sha")
        f = self.find(fid)
        f["response"] = {"kind": kind, "note": note.strip(), "sha": sha, "at": _now()}
        return f

    def human_ack(self, fid, by, note):
        """A person accepts a deferred red; without it the red blocks convergence like an open one."""
        if not (by or "").strip() or not (note or "").strip():
            raise TallyError("human-ack needs --by (who said it) and --note (what they said)")
        f = self.find(fid)
        if f["sev"] != "red" or (f.get("response") or {}).get("kind") != "deferred":
            raise TallyError("%s is not a 🔴 answered `deferred`; nothing to accept" % fid)
        f["human_ack"] = {"by": by.strip(), "note": note.strip(), "at": _now()}
        return f

    def suppress(self, reason, fid=None, fp=None):
        if not reason or not reason.strip():
            raise TallyError("suppress needs a reason")
        if fid:
            fp = self.find(fid)["fingerprint"]
        if not fp:
            raise TallyError("suppress needs --id or --fingerprint")
        if fp not in {s["fingerprint"] for s in self.data["suppress"]}:
            self.data["suppress"].append({"fingerprint": fp, "reason": reason.strip(), "at": _now()})
        for r in self.rounds:
            for f in r["findings"]:
                if f["fingerprint"] == fp and f["status"] == "open" and not f.get("response"):
                    f["status"] = "suppressed"
        return fp

    def gate(self, name, result, note="", round_n=None):
        if result not in GATE_RESULTS:
            raise TallyError("result must be one of %s" % ", ".join(GATE_RESULTS))
        if round_n is None:
            rnd = self.current()
        elif 1 <= int(round_n) <= len(self.rounds):
            rnd = self.rounds[int(round_n) - 1]
        else:
            raise TallyError("no round %s" % round_n)
        rnd["gates"][name] = {"result": result, "note": note or "", "at": _now()}

    def required_gates(self, rnd=None):
        """Gates a round needs (its own diff decides); without a round, the union over all rounds."""
        rounds = [rnd] if rnd is not None else self.rounds
        has_tsx = any(p.endswith(".tsx") for r in rounds for p in r["files"])
        has_change = any(r.get("change") for r in rounds)
        has_ticket = any(r.get("ticket") and not r.get("change") for r in rounds)
        req = []
        for name, spec in sorted(self.cfg.get("gates", {}).items()):
            when = spec.get("required", "always") if isinstance(spec, dict) else spec
            if when == "always" or (when == "if_tsx" and has_tsx) or (when == "if_change" and has_change) \
                    or (when == "if_ticket" and has_ticket):
                req.append(name)
        return req

    def summary(self, head=None):
        """head: the commit about to be handed over; a head other than the last reviewed one is unreviewed."""
        if not self.rounds:
            raise TallyError("no rounds recorded")
        last = self.rounds[-1]
        head_unreviewed = head if head is not None and head != last["head"] else None
        required = self.required_gates()
        # Each round reviews only its own diff, so every round needs its own gates.
        missing, failed = [], []
        for r in self.rounds:
            for g in self.required_gates(r):
                res = r["gates"].get(g)
                if res is None:
                    missing.append("R%d:%s" % (r["n"], g))
                elif res["result"] != "pass":
                    failed.append("R%d:%s=%s" % (r["n"], g, res["result"]))
        open_findings = [f for r in self.rounds for f in r["findings"] if f["status"] == "open"]
        unanswered = [f["id"] for f in open_findings if not f.get("response")]
        red_wontfix = [f["id"] for f in open_findings
                       if f["sev"] == "red" and (f.get("response") or {}).get("kind") == "wontfix"]
        red_deferred = [f["id"] for f in open_findings if f["sev"] == "red"
                        and (f.get("response") or {}).get("kind") == "deferred" and not f.get("human_ack")]
        counts = {s: {"open": 0, "over-cap": 0} for s in SEVERITIES}
        for r in self.rounds:
            for f in r["findings"]:
                if f["status"] in ("open", "over-cap"):
                    counts[f["sev"]][f["status"]] += 1
        if last.get("change"):
            ticket_check = "covered by the spec gate (OpenSpec change %s)" % last["change"]
        elif last.get("ticket"):
            ticket_check = "required: ticket-spec gate against %s" % last["ticket"]["path"]
        else:
            ticket_check = "skipped: no ticket file (pr-review ran without ticket-rounds)"
        over_cap_pending = [f["id"] for r in self.rounds for f in r["findings"]
                            if f["status"] == "over-cap" and not f.get("response")]
        converged = not (missing or failed or unanswered or red_wontfix or red_deferred or head_unreviewed
                         or over_cap_pending)
        return {
            "rounds": len(self.rounds),
            "range": "%s..%s" % (self.rounds[0]["base"], last["head"]),
            "change": last.get("change"),
            "head": last["head"],
            "rounds_since_replan": self.rounds_since_replan(),
            "round_cap": self.cfg.get("round_cap"),
            "required_gates": required,
            "gates": {"R%d" % r["n"]: r["gates"] for r in self.rounds},
            "missing_gates": missing,
            "failed_gates": failed,
            "counts": counts,
            "unanswered": unanswered,
            "red_wontfix": red_wontfix,
            "red_deferred": red_deferred,
            "head_unreviewed": head_unreviewed,
            "ticket_check": ticket_check,
            "over_cap_pending": over_cap_pending,
            "converged": converged,
            "exit": EXIT_MISSING_GATE if missing else (EXIT_OK if converged else EXIT_NOT_CONVERGED),
        }


def render_markdown(led, s):
    out = ["## pr-review summary", "",
           "Range `%s` · rounds %d · %s" % (s["range"], s["rounds"],
                                           "converged" if s["converged"] else "NOT converged"), ""]
    out.append("| round | gate | result | note |")
    out.append("|---|---|---|---|")
    for r in led.rounds:
        for g in led.required_gates(r):
            res = r["gates"].get(g)
            out.append("| %d | %s | %s | %s |" % (r["n"], cell(g), cell(res["result"]) if res else "MISSING",
                                                 cell((res or {}).get("note", ""))))
    out += ["", "| id | sev | file:line | finding | response |", "|---|---|---|---|---|"]
    for r in led.rounds:
        for f in r["findings"]:
            if f["status"] != "open":
                continue
            resp = f.get("response") or {}
            rtext = "%s%s: %s" % (resp.get("kind", "UNANSWERED"), " " + resp["sha"][:9] if resp.get("sha") else "",
                                  resp.get("note", ""))
            if f.get("human_ack"):
                rtext += " (accepted by %s: %s)" % (f["human_ack"]["by"], f["human_ack"]["note"])
            title = f["title"]
            if f.get("instances"):
                title += " (also at %s)" % ", ".join("%s:%s" % (i["file"], i.get("line") or "")
                                                    for i in f["instances"])
            if f.get("predates"):
                title += " (pre-existing)"
            out.append("| %s | %s | %s:%s | %s | %s |" % (f["id"], EMOJI[f["sev"]], cell(f["file"]),
                                                       cell(f.get("line") or ""), cell(title), cell(rtext)))
    serial = [str(r["n"]) for r in led.rounds if r.get("panel") == "sequential"]
    if serial:
        out += ["", "The panel ran sequentially (one agent voting three times) in round(s) %s." % ", ".join(serial)]
    out += ["", "Ticket check: %s." % cell(s.get("ticket_check"))]
    over = [f for r in led.rounds for f in r["findings"] if f["status"] == "over-cap" and not f.get("response")]
    if over:
        out += ["", "And %d more over the cap, pending: they take the next round's free slots "
                    "(or answer them with `respond`):" % len(over)]
        out += ["- %s %s %s:%s %s" % (f["id"], EMOJI[f["sev"]], cell(f["file"]), cell(f.get("line") or ""),
                                       cell(f["title"])) for f in over]
    if s.get("head_unreviewed"):
        out += ["", "Head `%s` has commits after the last reviewed round." % s["head_unreviewed"][:12]]
    return "\n".join(out)


def build_parser():
    ap = argparse.ArgumentParser(prog="tally.py", description="pr-review ledger")
    ap.add_argument("--ledger")
    ap.add_argument("--config")
    sub = ap.add_subparsers(dest="cmd", required=True)
    rp = sub.add_parser("rounds")
    rp.add_argument("action", nargs="?", default="list", choices=["list", "start"])
    rp.add_argument("--base")
    rp.add_argument("--head")
    rp.add_argument("--change")
    rp.add_argument("--config", dest="round_config", help="same as the global --config, for the first round")
    rp.add_argument("--ticket-file", help="the ticket's text, read as data")
    rp.add_argument("--scope-json", help="inject {files, lines} instead of asking git (tests, non-git sources)")
    p = sub.add_parser("replan")
    p.add_argument("--note", required=True)
    p = sub.add_parser("merge")
    p.add_argument("--in", dest="infile", required=True)
    p.add_argument("--out", required=True)
    p = sub.add_parser("caps")
    p.add_argument("--in", dest="infile", required=True)
    p.add_argument("--panel", choices=PANEL_MODES, help="how the votes were taken (sequential = one agent, three passes)")
    p = sub.add_parser("raised")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("respond")
    p.add_argument("--id", required=True)
    p.add_argument("--kind", required=True)
    p.add_argument("--note", required=True)
    p.add_argument("--sha")
    p = sub.add_parser("human-ack")
    p.add_argument("--id", required=True)
    p.add_argument("--by", required=True, help="the person who accepted it")
    p.add_argument("--note", required=True, help="what they said, as said")
    p = sub.add_parser("suppress")
    p.add_argument("--id")
    p.add_argument("--fingerprint")
    p.add_argument("--reason", required=True)
    p = sub.add_parser("gate")
    p.add_argument("--name", required=True)
    p.add_argument("--result", required=True)
    p.add_argument("--note", default="")
    p.add_argument("--round", type=int, help="round number (default: the current round)")
    p = sub.add_parser("summary")
    p.add_argument("--head", help="commit being handed over (use HEAD); fails if it is not the last reviewed head")
    p.add_argument("--json", action="store_true")
    p.add_argument("--markdown", action="store_true")
    return ap


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        if args.cmd == "merge":
            with open(args.infile, encoding="utf-8") as fh:
                raw = json.load(fh)
            if isinstance(raw, dict):
                raw = raw.get("findings", [])
            merged = merge_duplicates(raw)
            with open(args.out, "w", encoding="utf-8") as fh:
                json.dump(merged, fh, indent=2, ensure_ascii=False)
            print("%d candidates, %d after merging duplicates" % (len(raw), len(merged)))
            return EXIT_OK
        led = Ledger(args.ledger or default_ledger_path(), args.config or getattr(args, "round_config", None))
        if args.cmd == "rounds":
            if args.action == "start":
                files = lines = None
                if args.scope_json:
                    with open(args.scope_json, encoding="utf-8") as fh:
                        scope = json.load(fh)
                    files, lines = scope["files"], scope.get("lines", {})
                rnd = led.start_round(args.base, args.head, args.change, files, lines, ticket_file=args.ticket_file)
                led.save()
                print("round %d: %s..%s (%d files)" % (rnd["n"], rnd["base"][:12], rnd["head"][:12],
                                                       len(rnd["files"])))
            else:
                for r in led.rounds:
                    st = {}
                    for f in r["findings"]:
                        st[f["status"]] = st.get(f["status"], 0) + 1
                    print("round %d %s..%s gates=%s findings=%s" % (
                        r["n"], r["base"][:9], r["head"][:9],
                        ",".join("%s:%s" % (k, v["result"]) for k, v in sorted(r["gates"].items())) or "-",
                        json.dumps(st, sort_keys=True)))
            return EXIT_OK
        if args.cmd == "replan":
            led.replan(args.note)
            led.save()
            return EXIT_OK
        if args.cmd == "caps":
            with open(args.infile, encoding="utf-8") as fh:
                findings = json.load(fh)
            if isinstance(findings, dict):
                if not isinstance(findings.get("findings"), list):
                    raise TallyError("expected a JSON array of candidates or an object with a `findings` array; "
                                     "got an object with %s" % (", ".join(sorted(findings)) or "no keys"))
                findings = findings["findings"]
            if not isinstance(findings, list):
                raise TallyError("expected a JSON array of candidates")
            problems = validate_candidates(findings)
            if problems:
                raise TallyError("nothing recorded; fix these candidates and run caps again:\n  "
                                 + "\n  ".join(problems))
            added = led.apply_caps(findings, args.panel)
            led.save()
            for f in added:
                print("%s %s %-17s %s:%s %s" % (f["id"], EMOJI[f["sev"]], f["status"], f["file"],
                                                f.get("line") or "", f["title"]))
            return EXIT_OK
        if args.cmd == "raised":
            items = led.raised()
            if args.json:
                print(json.dumps(items, indent=2, ensure_ascii=False))
            else:
                for f in items:
                    print("%s %s %s:%s %s [%s]" % (f["id"], EMOJI[f["sev"]], f["file"], f.get("line") or "",
                                                   f["title"], f["response"] or "unanswered"))
            return EXIT_OK
        if args.cmd == "respond":
            led.respond(args.id, args.kind, args.note, args.sha)
            led.save()
            return EXIT_OK
        if args.cmd == "human-ack":
            led.human_ack(args.id, args.by, args.note)
            led.save()
            return EXIT_OK
        if args.cmd == "suppress":
            fp = led.suppress(args.reason, args.id, args.fingerprint)
            led.save()
            print(fp)
            return EXIT_OK
        if args.cmd == "gate":
            led.gate(args.name, args.result, args.note, args.round)
            led.save()
            return EXIT_OK
        if args.cmd == "summary":
            head = resolve(args.head) if args.head else None
            s = led.summary(head)
            if args.json:
                print(json.dumps(s, indent=2, ensure_ascii=False))
            elif args.markdown:
                print(render_markdown(led, s))
            else:
                print("converged" if s["converged"] else "NOT converged")
                for key in ("missing_gates", "failed_gates", "unanswered", "red_wontfix", "red_deferred",
                            "over_cap_pending"):
                    if s[key]:
                        print("  %s: %s" % (key, ", ".join(s[key])))
                for failed in s["failed_gates"]:
                    rnd, rest = failed[1:].split(":", 1)
                    name = rest.split("=", 1)[0]
                    print("    once %s's findings of round %s are answered, record it again: "
                          "`tally.py gate --round %s --name %s --result pass --note ...`" % (name, rnd, rnd, name))
                if s["head_unreviewed"]:
                    print("  head_unreviewed: %s (start another round)" % s["head_unreviewed"][:12])
            return s["exit"]
    except TallyError as exc:
        print("tally: %s" % exc, file=sys.stderr)
        return exc.code
    except (OSError, ValueError) as exc:
        print("tally: cannot read input: %s" % exc, file=sys.stderr)
        return EXIT_USAGE
    return EXIT_USAGE


if __name__ == "__main__":
    for _stream in (sys.stdout, sys.stderr):  # UTF-8 on every OS, locale and pipe (Windows pipes are cp1252)
        _stream.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
