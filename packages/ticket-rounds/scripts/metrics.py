#!/usr/bin/env python3
"""metrics: what the journal says about the queue.

Per ticket: lead time (added -> merged), review rounds, findings by
severity, replans, times blocked. Overall: tickets merged, median lead
time, share of tickets that converged in the first review round.

Review data comes from journal events the skill writes after each round:
  journal.py event KEY review_round --data '{"round": 2, "red": 0, "yellow": 1, "purple": 0}'
  journal.py event KEY replan --data '{"note": "..."}'

Usage: metrics.py [--db PATH] [--since YYYY-MM-DD] [--json]
"""

import argparse
import datetime as _dt
import json
import os
import statistics
import sys

sys.dont_write_bytecode = True  # no __pycache__ inside the installed skill

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import journal as journal_mod  # noqa: E402


def _ts(text):
    return _dt.datetime.fromisoformat(text)


def compute(tickets, events, since=None):
    by_key = {}
    for ev in events:
        by_key.setdefault(ev["key"], []).append(ev)
    rows = []
    for t in tickets:
        if since and t["created_at"][:10] < since:
            continue
        evs = by_key.get(t["key"], [])
        added = next((e["ts"] for e in evs if e["kind"] == "added"), t["created_at"])
        merged = next((e["ts"] for e in evs if e["kind"] in ("state", "set")
                       and (e["data"] or {}).get("state") == "merged"), None)
        rounds = [e for e in evs if e["kind"] == "review_round"]
        findings = {s: sum(int((e["data"] or {}).get(s, 0)) for e in rounds) for s in ("red", "yellow", "purple")}
        rows.append({
            "key": t["key"],
            "state": t["state"],
            "tier": t["tier"],
            "lead_time_h": round((_ts(merged) - _ts(added)).total_seconds() / 3600, 2) if merged else None,
            "rounds": len(rounds),
            "findings": findings,
            "replans": len([e for e in evs if e["kind"] == "replan"]),
            "blocked": len([e for e in evs if e["kind"] in ("state", "set")
                            and (e["data"] or {}).get("state") == "blocked"]),
        })
    leads = [r["lead_time_h"] for r in rows if r["lead_time_h"] is not None]
    reviewed = [r for r in rows if r["rounds"]]
    return {
        "tickets": rows,
        "summary": {
            "tickets": len(rows),
            "merged": len(leads),
            "median_lead_time_h": round(statistics.median(leads), 2) if leads else None,
            "first_round_convergence": round(len([r for r in reviewed if r["rounds"] == 1]) / len(reviewed), 2)
            if reviewed else None,
            "replans": sum(r["replans"] for r in rows),
            "findings": {s: sum(r["findings"][s] for r in rows) for s in ("red", "yellow", "purple")},
        },
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--db")
    ap.add_argument("--since")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    j = journal_mod.Journal(args.db or journal_mod.default_path())
    try:
        m = compute(j.list(), j.events(), args.since)
    finally:
        j.close()
    if args.json:
        print(json.dumps(m, indent=2))
        return 0
    s = m["summary"]
    print("tickets %d · merged %d · median lead %sh · first-round convergence %s · replans %d" % (
        s["tickets"], s["merged"], s["median_lead_time_h"], s["first_round_convergence"], s["replans"]))
    print("findings 🔴 %(red)d 🟡 %(yellow)d 🟣 %(purple)d" % s["findings"])
    for r in m["tickets"]:
        print("  %-12s %-10s %-6s lead=%sh rounds=%d replans=%d" % (r["key"], r["state"], r["tier"] or "-",
                                                                    r["lead_time_h"], r["rounds"], r["replans"]))
    return 0


if __name__ == "__main__":
    for _stream in (sys.stdout, sys.stderr):  # UTF-8 on every OS, locale and pipe (Windows pipes are cp1252)
        _stream.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
