#!/usr/bin/env python3
"""queue_state: can the queue start another ticket right now?

Reads the journal, the settings (queue.slots, queue.max_local_stacks,
queue.min_free_disk_pct) and the free disk space, and answers with the
state of every slot.

Usage: queue_state.py [--need-stack] [--json] [--db PATH] [--repo DIR]
Exit 0 when a new ticket can start, 1 when it cannot.
"""

import argparse
import json
import os
import shutil
import sys

sys.dont_write_bytecode = True  # no __pycache__ inside the installed skill

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import journal as journal_mod  # noqa: E402
import settings as settings_mod  # noqa: E402

BUSY = ("spec", "implementing", "reviewing")


def free_disk_pct(path):
    """Free space of the filesystem holding path, in percent (None when unknown). No shell needed."""
    try:
        usage = shutil.disk_usage(path)
    except OSError:
        return None
    if not usage.total:
        return None
    return round(usage.free * 100.0 / usage.total, 1)


def compute(tickets, queue_cfg, free_pct, need_stack=False):
    slots = int(queue_cfg["slots"])
    busy = [t for t in tickets if t["state"] in BUSY]
    stacks = [t for t in tickets if t.get("stack") and t["state"] not in ("closed", "abandoned", "merged")]
    used = {t["slot"] for t in busy if t.get("slot") is not None}
    free_slots = [n for n in range(1, slots + 1) if n not in used]
    reasons = []
    if len(busy) >= slots or not free_slots:
        reasons.append("all %d slots busy" % slots)
    if need_stack and len(stacks) >= int(queue_cfg["max_local_stacks"]):
        reasons.append("local stacks at the limit (%d)" % int(queue_cfg["max_local_stacks"]))
    min_pct = float(queue_cfg["min_free_disk_pct"])
    if free_pct is None:
        reasons.append("free disk space unknown")
    elif free_pct < min_pct:
        reasons.append("free disk %.1f%% is below %.1f%%" % (free_pct, min_pct))
    return {
        "slots": slots,
        "busy": [{"key": t["key"], "slot": t.get("slot"), "state": t["state"]} for t in busy],
        "free_slots": free_slots,
        "next_slot": free_slots[0] if free_slots and not reasons else None,
        "local_stacks": len(stacks),
        "max_local_stacks": int(queue_cfg["max_local_stacks"]),
        "free_disk_pct": free_pct,
        "min_free_disk_pct": min_pct,
        "queued": [t["key"] for t in tickets if t["state"] == "queued"],
        "ready_for_human": [t["key"] for t in tickets if t["state"] == "ready"],
        "blocked": [t["key"] for t in tickets if t["state"] == "blocked"],
        "can_start": not reasons,
        "reasons": reasons,
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--db")
    ap.add_argument("--repo")
    ap.add_argument("--user-config")
    ap.add_argument("--need-stack", action="store_true", help="the next ticket needs a local stack")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    repo = args.repo or settings_mod.repo_root()
    cfg = settings_mod.load(repo, args.user_config)
    j = journal_mod.Journal(args.db or journal_mod.default_path(repo))
    try:
        state = compute(j.list(), cfg["queue"], free_disk_pct(repo), args.need_stack)
    finally:
        j.close()
    if args.json:
        print(json.dumps(state, indent=2))
    else:
        print("slots %d busy %d free %s | stacks %d/%d | disk %s%% (min %s%%)" % (
            state["slots"], len(state["busy"]), state["free_slots"] or "-", state["local_stacks"],
            state["max_local_stacks"], state["free_disk_pct"], state["min_free_disk_pct"]))
        for b in state["busy"]:
            print("  slot %s: %s (%s)" % (b["slot"], b["key"], b["state"]))
        print("can start: %s%s" % ("yes, slot %s" % state["next_slot"] if state["can_start"] else "no",
                                   "" if state["can_start"] else " — " + "; ".join(state["reasons"])))
    return 0 if state["can_start"] else 1


if __name__ == "__main__":
    for _stream in (sys.stdout, sys.stderr):  # UTF-8 on every OS, locale and pipe (Windows pipes are cp1252)
        _stream.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
