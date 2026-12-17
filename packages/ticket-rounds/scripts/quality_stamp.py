#!/usr/bin/env python3
"""quality_stamp: proof that a commit passed review and checks.

A stamp is <main checkout>/.ticket-rounds/stamps/<sha>.json (shared by all
worktrees). It is written only from
evidence: the pr-review tally summary for that head and commands this
script runs itself. A pull request opens only when `verify` passes for the
commit being pushed.

Commands
  stamp  [--sha REV] --review-summary FILE [--key KEY] [--run NAME=CMD ...]
         FILE is `tally.py summary --json` output. Each --run executes CMD
         with sh in the repo and records its exit code. With --key, the
         ticket's tier is the higher of the journal's and the one risk_tier
         gives the real diff (merge-base with the base branch..REV); when
         settings say that tier needs an OpenSpec change, the review must
         name one and the commit must contain it.
  verify [--sha REV] [--require NAME ...] [--allow-same-tree] [--allow-dirty]
         exit 0 when a passing stamp exists for REV (default HEAD), the
         review converged on exactly that commit, the required runs passed
         and the working tree is clean.
  show   [--sha REV]
  prune  --key KEY
         delete the stamps made for KEY (after its merge or when it is abandoned)
"""

import argparse
import datetime as _dt
import glob
import json
import os
import subprocess
import sys

sys.dont_write_bytecode = True  # no __pycache__ inside the installed skill
UTF8 = {"encoding": "utf-8", "errors": "replace"}  # child output, the same on every OS and locale
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from journal import UnsafePath, shared_root, state_path  # noqa: E402


class StampError(Exception):
    pass


def git(args, cwd):
    out = subprocess.run(["git"] + args, cwd=cwd, capture_output=True, **UTF8)
    if out.returncode != 0:
        raise StampError("git %s: %s" % (" ".join(args), out.stderr.strip()))
    return out.stdout.strip()


def resolve(rev, repo):
    """Commit sha of a revision; a value that git would read as an option is refused."""
    if not isinstance(rev, str) or not rev or rev.startswith("-"):
        raise StampError("'%s' is not a revision" % rev)
    return git(["rev-parse", "--verify", "--quiet", rev + "^{commit}"], repo)


def stamps_dir(repo):
    """Stamps are shared by every worktree, like the journal."""
    return state_path(shared_root(repo), ".ticket-rounds", "stamps")


def run_check(name, cmd, cwd):
    t0 = time.time()
    try:
        proc = subprocess.run(["sh", "-c", cmd], cwd=cwd, capture_output=True, **UTF8)
    except OSError as exc:  # no POSIX shell (plain Windows): a failed run, not a crash
        return {"name": name, "cmd": cmd, "exit": 127, "seconds": round(time.time() - t0, 1),
                "tail": ["cannot run sh: %s" % exc]}
    tail = (proc.stdout + proc.stderr).strip().splitlines()[-5:]
    return {"name": name, "cmd": cmd, "exit": proc.returncode, "seconds": round(time.time() - t0, 1),
            "tail": tail}


def risk_check(repo, sha, key, review_summary, db=None):
    """(risk dict, reasons): tier from the journal and the real diff, and the OpenSpec change it needs."""
    import journal as journal_mod
    import risk_tier
    import settings as settings_mod
    cfg = settings_mod.load(repo)
    j = journal_mod.Journal(db or journal_mod.default_path(repo))
    try:
        ticket = j.get(key)
    finally:
        j.close()
    if not ticket:
        return None, ["%s is not in the journal" % key]
    base = cfg["repo"]["base_branch"]
    merge_base = None
    for ref in ("origin/" + base, base):
        out = subprocess.run(["git", "merge-base", ref, sha], cwd=repo, capture_output=True, **UTF8)
        if out.returncode == 0:
            merge_base = out.stdout.strip()
            break
    if merge_base is None:
        return None, ["cannot find the merge-base with %s" % base]
    ext = os.path.join(repo, cfg["extensions_dir"])
    try:
        paths = risk_tier.changed_paths(merge_base, repo, sha)
        cls = risk_tier.classify(risk_tier._load(os.path.join(ext, "risk-tiers.json"), {}),
                                 risk_tier._load(os.path.join(ext, "blocked.json"), {}), [], paths)
    except ValueError as exc:
        return None, ["risk check failed: %s" % exc]
    tiers = [t for t in (ticket.get("tier"), cls["tier"]) if t in risk_tier.ORDER]
    tier = max(tiers, key=risk_tier.ORDER.get) if tiers else "medium"
    lane = ticket.get("lane") or cls["lane"] or ""
    needs = settings_mod.requires_change(cfg, tier, lane)
    change = review_summary.get("change") or ticket.get("change")
    reasons = []
    if cls["blocked"]:
        reasons.append("the diff touches blocked paths: %s" % ", ".join(cls["blocked"]))
    if needs and not change:
        reasons.append("tier %s needs an OpenSpec change and the review named none (pr-review `rounds start "
                       "--change <name>`)" % tier)
    elif needs:
        present = subprocess.run(["git", "cat-file", "-e", "%s:openspec/changes/%s" % (sha, change)], cwd=repo,
                                 capture_output=True).returncode == 0
        if not present:
            reasons.append("OpenSpec change %s is not in commit %s" % (change, sha[:12]))
    risk = {"key": key, "tier": tier, "journal_tier": ticket.get("tier"), "diff_tier": cls["tier"],
            "lane": lane, "change_required": needs, "change": change, "paths": len(paths)}
    return risk, reasons


def stamp(repo, rev, review_summary, runs, key=None, db=None):
    sha = resolve(rev, repo)
    tree = git(["rev-parse", sha + "^{tree}"], repo)
    reasons = []
    if not review_summary.get("head"):
        reasons.append("review summary has no head commit")
    elif resolve(review_summary["head"], repo) != sha:
        reasons.append("review summary is for %s, not %s" % (review_summary["head"][:12], sha[:12]))
    if not review_summary.get("converged"):
        reasons.append("review did not converge")
    tracked = git(["status", "--porcelain", "--untracked-files=no"], repo)
    untracked = git(["status", "--porcelain", "--untracked-files=all", "--", ".",
                     ":(exclude).ticket-rounds", ":(exclude).pr-review"], repo)  # queue state is not code
    if tracked or untracked:
        # the runs below would test files the pushed commit does not have
        reasons.append("working tree has changes that are not committed (tracked or untracked); keep "
                       "review files under .ticket-rounds/ or .pr-review/")
    risk = None
    if key:
        risk, risk_reasons = risk_check(repo, sha, key, review_summary, db)
        reasons += risk_reasons
    results = [run_check(name, cmd, repo) for name, cmd in runs]
    reasons += ["%s exited %d" % (r["name"], r["exit"]) for r in results if r["exit"] != 0]
    data = {
        "sha": sha,
        "tree": tree,
        "at": _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat(),
        "review": {k: review_summary.get(k) for k in ("range", "head", "rounds", "converged", "gates", "counts",
                                                      "change")},
        "risk": risk,
        "runs": results,
        "ok": not reasons,
        "reasons": reasons,
    }
    os.makedirs(stamps_dir(repo), exist_ok=True)
    with open(state_path(stamps_dir(repo), sha + ".json"), "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    return data


def _load(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def find_stamp(repo, sha, allow_same_tree=False):
    path = os.path.join(stamps_dir(repo), sha + ".json")
    if os.path.isfile(path):
        return _load(path)
    if allow_same_tree:
        tree = git(["rev-parse", sha + "^{tree}"], repo)
        for other in sorted(glob.glob(os.path.join(stamps_dir(repo), "*.json"))):
            data = _load(other)
            if data.get("tree") == tree and data.get("ok"):
                return data
    return None


def verify(repo, rev="HEAD", require=(), allow_same_tree=False, allow_dirty=False):
    sha = resolve(rev, repo)
    data = find_stamp(repo, sha, allow_same_tree)
    reasons = []
    if data is None:
        reasons.append("no stamp for %s" % sha[:12])
    else:
        if not data.get("ok"):
            reasons += data.get("reasons") or ["stamp is not passing"]
        names = {r["name"]: r for r in data.get("runs", [])}
        for name in require:
            if name not in names:
                reasons.append("stamp has no '%s' run" % name)
            elif names[name]["exit"] != 0:
                reasons.append("'%s' failed in the stamp" % name)
    if not allow_dirty and git(["status", "--porcelain", "--untracked-files=no"], repo):
        reasons.append("working tree has uncommitted changes")
    return {"sha": sha, "ok": not reasons, "reasons": reasons, "stamp": data}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--repo", default=None)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("stamp")
    p.add_argument("--sha", default="HEAD")
    p.add_argument("--review-summary", required=True)
    p.add_argument("--key", help="ticket key: check its tier against the real diff and the OpenSpec change it needs")
    p.add_argument("--run", action="append", default=[], metavar="NAME=CMD")
    p = sub.add_parser("verify")
    p.add_argument("--sha", default="HEAD")
    p.add_argument("--require", action="append", default=[])
    p.add_argument("--allow-same-tree", action="store_true")
    p.add_argument("--allow-dirty", action="store_true")
    p = sub.add_parser("show")
    p.add_argument("--sha", default="HEAD")
    p = sub.add_parser("prune")
    p.add_argument("--key", required=True)
    args = ap.parse_args(argv)
    try:
        repo = args.repo or git(["rev-parse", "--show-toplevel"], os.getcwd())
        if args.cmd == "stamp":
            runs = []
            for item in args.run:
                if "=" not in item:
                    raise StampError("--run expects NAME=CMD, got '%s'" % item)
                runs.append(tuple(item.split("=", 1)))
            data = stamp(repo, args.sha, _load(args.review_summary), runs, key=args.key)
            print("stamp %s: %s" % (data["sha"][:12], "ok" if data["ok"] else "NOT ok — " + "; ".join(data["reasons"])))
            return 0 if data["ok"] else 1
        if args.cmd == "verify":
            res = verify(repo, args.sha, args.require, args.allow_same_tree, args.allow_dirty)
            print("verify %s: %s" % (res["sha"][:12], "ok" if res["ok"] else "FAIL — " + "; ".join(res["reasons"])))
            return 0 if res["ok"] else 1
        if args.cmd == "prune":
            removed = 0
            for path in glob.glob(os.path.join(stamps_dir(repo), "*.json")):
                try:
                    data = _load(path)
                except (OSError, ValueError):
                    continue
                if (data.get("risk") or {}).get("key") == args.key:
                    os.remove(path)
                    removed += 1
            print("pruned %d stamp(s) of %s" % (removed, args.key))
            return 0
        if args.cmd == "show":
            sha = resolve(args.sha, repo)
            data = find_stamp(repo, sha)
            print(json.dumps(data, indent=2) if data else "no stamp for %s" % sha[:12])
            return 0 if data else 1
    except (StampError, UnsafePath) as exc:
        print("quality_stamp: %s" % exc, file=sys.stderr)
        return 2
    return 2


if __name__ == "__main__":
    for _stream in (sys.stdout, sys.stderr):  # UTF-8 on every OS, locale and pipe (Windows pipes are cp1252)
        _stream.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
