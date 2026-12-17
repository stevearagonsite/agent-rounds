#!/usr/bin/env python3
"""risk_tier: tier and lane for a ticket from the project's own rules.

Reads <extensions_dir>/risk-tiers.json:
  {"default": "medium",
   "rules": [{"tier": "high", "lane": "infra", "paths": ["infra/**"], "labels": ["security"]}]}
A rule matches when any of its path globs matches any given path, or any of
its labels is on the ticket. The highest matching tier wins; its lane is
used (first rule with that tier). No match -> default (medium if absent).

And <extensions_dir>/blocked.json:
  {"paths": ["migrations/legacy/**"], "reason": "frozen until the cutover"}

Usage: risk_tier.py [--labels a,b] [--paths p1 p2 ...] [--diff BASE] [--extensions-dir DIR] [--json]
  --paths  the paths the ticket is expected to touch (triage)
  --diff   add the paths the branch really changed (git diff BASE...HEAD); run
           it again before the stamp: the tier can only go up, and blocked
           paths are caught even if triage missed them
  --extensions-dir defaults to settings `extensions_dir`, relative to the repo root
Exit 0 normally, 3 when a path is blocked, 1 on bad input.
"""

import argparse
import fnmatch
import json
import os
import subprocess
import sys

sys.dont_write_bytecode = True  # no __pycache__ inside the installed skill

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

ORDER = {"low": 0, "medium": 1, "high": 2}


def _load(path, default):
    if not os.path.isfile(path):
        return default
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _norm(path):
    path = path.replace("\\", "/")
    while path.startswith("./"):
        path = path[2:]
    return path


def _match(path, pattern):
    path = _norm(path)
    if pattern.endswith("/**"):
        prefix = pattern[:-3]
        return path == prefix or path.startswith(prefix + "/")
    return fnmatch.fnmatchcase(path, pattern)


def classify(rules_doc, blocked_doc, labels, paths):
    default = rules_doc.get("default", "medium")
    best = None
    matched = []
    for i, rule in enumerate(rules_doc.get("rules", [])):
        if rule.get("tier") not in ORDER:
            raise ValueError("risk-tiers.json rule %d: tier must be low, medium or high" % i)
        hit_paths = [p for p in paths for pat in rule.get("paths", []) if _match(p, pat)]
        hit_labels = [lb for lb in labels if lb in rule.get("labels", [])]
        if hit_paths or hit_labels:
            matched.append({"rule": i, "tier": rule["tier"], "paths": sorted(set(hit_paths)), "labels": hit_labels})
            if best is None or ORDER[rule["tier"]] > ORDER[best["tier"]]:
                best = rule
    blocked = sorted({p for p in paths for pat in blocked_doc.get("paths", []) if _match(p, pat)})
    return {
        "tier": best["tier"] if best else default,
        "lane": (best or {}).get("lane") or rules_doc.get("default_lane"),
        "matched": matched,
        "blocked": blocked,
        "blocked_reason": blocked_doc.get("reason") if blocked else None,
    }


def default_extensions_dir(repo):
    import settings as settings_mod
    try:
        rel = settings_mod.load(repo).get("extensions_dir") or ".ticket-rounds/extensions"
    except (settings_mod.SettingsError, OSError):
        rel = ".ticket-rounds/extensions"
    return os.path.join(repo, rel)


def changed_paths(base, repo, head="HEAD"):
    if not base or base.startswith("-"):
        raise ValueError("--diff needs a commit, got '%s'" % base)
    out = subprocess.run(["git", "diff", "--name-only", "-z", "--no-renames", "%s...%s" % (base, head)], cwd=repo,
                         capture_output=True)
    if out.returncode != 0:
        raise ValueError("git diff %s...%s failed: %s" % (base, head, out.stderr.decode("utf-8", "replace").strip()))
    return [p for p in out.stdout.decode("utf-8", "replace").split("\0") if p]


def main(argv=None):
    import settings as settings_mod
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--labels", default="")
    ap.add_argument("--paths", nargs="*", default=[])
    ap.add_argument("--diff", metavar="BASE", help="also classify the paths changed in BASE...HEAD")
    ap.add_argument("--extensions-dir")
    ap.add_argument("--repo")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    repo = os.path.abspath(args.repo or settings_mod.repo_root())
    ext = args.extensions_dir or default_extensions_dir(repo)
    labels = [x.strip() for x in args.labels.split(",") if x.strip()]
    try:
        paths = list(args.paths) + (changed_paths(args.diff, repo) if args.diff else [])
        res = classify(_load(os.path.join(ext, "risk-tiers.json"), {}),
                       _load(os.path.join(ext, "blocked.json"), {}), labels, paths)
    except ValueError as exc:
        print("risk_tier: %s" % exc, file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(res, indent=2))
    else:
        print("tier=%s lane=%s" % (res["tier"], res["lane"] or "-"))
        if res["blocked"]:
            print("blocked: %s (%s)" % (", ".join(res["blocked"]), res["blocked_reason"] or "no reason given"))
    return 3 if res["blocked"] else 0


if __name__ == "__main__":
    for _stream in (sys.stdout, sys.stderr):  # UTF-8 on every OS, locale and pipe (Windows pipes are cp1252)
        _stream.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
