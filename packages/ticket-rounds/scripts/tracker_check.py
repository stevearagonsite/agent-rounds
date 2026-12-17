#!/usr/bin/env python3
"""tracker_check: which contract operations does a tracker adapter provide?

An adapter is a markdown file with frontmatter:

  ---
  adapter: <name>
  capabilities: [list_mine, get, set_state, comment, add_label, link_pr, attach]
  ---

It is looked up first in the repo's extensions dir (<extensions_dir>/trackers/<name>.md,
so a project can ship its own) and then in this skill's references/trackers/.

Usage:
  tracker_check.py --adapter NAME [--extensions-dir DIR] [--json]
      exit 0 when the adapter exists and declares a valid frontmatter;
      missing operations are listed (they go to the report as manual steps).
  tracker_check.py --adapter NAME --op OPERATION
      exit 0 when the adapter supports OPERATION, 3 when it does not.
"""

import argparse
import json
import os
import re
import sys

sys.dont_write_bytecode = True  # no __pycache__ inside the installed skill

CONTRACT = ("list_mine", "get", "set_state", "comment", "add_label", "link_pr", "attach", "whoami")
OPTIONAL = ("whoami",)  # not reported as a manual step when missing; preflight warns instead
PKG_TRACKERS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "references", "trackers")


class AdapterError(Exception):
    pass


def frontmatter(text):
    m = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    if not m:
        raise AdapterError("no frontmatter")
    out = {}
    for line in m.group(1).splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if ":" not in line:
            raise AdapterError("bad frontmatter line: %s" % line)
        key, value = line.split(":", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        if value.startswith("[") and value.endswith("]"):
            value = [v.strip().strip("'\"") for v in value[1:-1].split(",") if v.strip()]
        out[key.strip()] = value
    return out


def locate(name, extensions_dir=None):
    if not re.fullmatch(r"[a-z0-9][a-z0-9._-]*", name or ""):
        raise AdapterError("invalid adapter name '%s'" % name)
    candidates = []
    if extensions_dir:
        candidates.append(os.path.join(extensions_dir, "trackers", name + ".md"))
    candidates.append(os.path.join(PKG_TRACKERS, name + ".md"))
    for path in candidates:
        if os.path.isfile(path):
            return path
    raise AdapterError("adapter '%s' not found (looked in %s)" % (name, ", ".join(candidates)))


def inspect(name, extensions_dir=None):
    path = locate(name, extensions_dir)
    with open(path, encoding="utf-8") as fh:
        fm = frontmatter(fh.read())
    if fm.get("adapter") != name:
        raise AdapterError("%s declares adapter '%s'" % (path, fm.get("adapter")))
    caps = fm.get("capabilities")
    if not isinstance(caps, list):
        raise AdapterError("%s: capabilities must be a list" % path)
    unknown = [c for c in caps if c not in CONTRACT]
    if unknown:
        raise AdapterError("%s: unknown capabilities %s" % (path, unknown))
    cmd = fm.get("whoami_cmd")
    if cmd is not None and not isinstance(cmd, str):
        raise AdapterError("%s: whoami_cmd must be one shell command" % path)
    return {"adapter": name, "path": path, "capabilities": [c for c in CONTRACT if c in caps],
            "missing": [c for c in CONTRACT if c not in caps and c not in OPTIONAL],
            "whoami_cmd": cmd or None}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--adapter", required=True)
    ap.add_argument("--extensions-dir")
    ap.add_argument("--op")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    try:
        info = inspect(args.adapter, args.extensions_dir)
    except (AdapterError, OSError) as exc:
        print("tracker_check: %s" % exc, file=sys.stderr)
        return 1
    if args.op:
        if args.op not in CONTRACT:
            print("tracker_check: '%s' is not a contract operation" % args.op, file=sys.stderr)
            return 1
        supported = args.op in info["capabilities"]
        print("%s %s: %s" % (args.adapter, args.op, "supported" if supported else "missing; put the step in the report"))
        return 0 if supported else 3
    if args.json:
        print(json.dumps(info, indent=2))
    else:
        print("adapter %s (%s)" % (info["adapter"], info["path"]))
        print("  supports: %s" % ", ".join(info["capabilities"]))
        if info["missing"]:
            print("  missing (manual, goes to the report): %s" % ", ".join(info["missing"]))
    return 0


if __name__ == "__main__":
    for _stream in (sys.stdout, sys.stderr):  # UTF-8 on every OS, locale and pipe (Windows pipes are cp1252)
        _stream.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
