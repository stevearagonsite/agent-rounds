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

Usage: risk_tier.py [--labels a,b] [--paths p1 p2 ...] [--extensions-dir DIR] [--json]
Exit 0 normally, 3 when a path is blocked.
"""

import argparse
import fnmatch
import json
import os
import sys

ORDER = {"low": 0, "medium": 1, "high": 2}


def _load(path, default):
    if not os.path.isfile(path):
        return default
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _match(path, pattern):
    if pattern.endswith("/**"):
        prefix = pattern[:-3]
        return path == prefix or path.startswith(prefix + "/")
    return fnmatch.fnmatchcase(path, pattern)


def classify(rules_doc, blocked_doc, labels, paths):
    default = rules_doc.get("default", "medium")
    best = None
    matched = []
    for i, rule in enumerate(rules_doc.get("rules", [])):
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


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--labels", default="")
    ap.add_argument("--paths", nargs="*", default=[])
    ap.add_argument("--extensions-dir", default=".ticket-rounds/extensions")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    labels = [x.strip() for x in args.labels.split(",") if x.strip()]
    res = classify(_load(os.path.join(args.extensions_dir, "risk-tiers.json"), {}),
                   _load(os.path.join(args.extensions_dir, "blocked.json"), {}), labels, args.paths)
    if args.json:
        print(json.dumps(res, indent=2))
    else:
        print("tier=%s lane=%s" % (res["tier"], res["lane"] or "-"))
        if res["blocked"]:
            print("blocked: %s (%s)" % (", ".join(res["blocked"]), res["blocked_reason"] or "no reason given"))
    return 3 if res["blocked"] else 0


if __name__ == "__main__":
    sys.exit(main())
