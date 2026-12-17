#!/usr/bin/env python3
"""notify: tell the developer about a queue event, by risk tier.

notify.events_by_tier decides which events reach the developer for each
tier; notify.adapter decides how:

  none     nothing is sent.
  push     prints a JSON line {"deliver": "push", ...}; the agent sends it
           with its harness's push notification if it has one, otherwise
           it shows the message in the session.
  webhook  POSTs JSON to the URL held in the env var named by notify.webhook_env.
  command  runs notify.command with sh; the message goes on stdin and
           TR_EVENT, TR_KEY, TR_TIER in the environment.

Usage: notify.py --event ready_for_human --tier medium --key KEY (--message-file FILE | --message TEXT)
Prefer --message-file (or `--message-file -` for stdin) whenever the text
comes from a ticket or a pull request: it never passes through a shell.
Exit 0 when delivered or intentionally skipped, 1 on delivery failure.
"""

import argparse
import json
import os
import subprocess
import sys

sys.dont_write_bytecode = True  # no __pycache__ inside the installed skill
UTF8 = {"encoding": "utf-8", "errors": "replace"}  # child output, the same on every OS and locale
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)


def should_send(cfg, event, tier):
    return event in (cfg.get("events_by_tier") or {}).get(tier, [])


def send(cfg, event, tier, key, message, env=None, opener=None):
    env = os.environ if env is None else env
    adapter = cfg.get("adapter", "none")
    payload = {"event": event, "tier": tier, "key": key, "message": message}
    if adapter == "none" or not should_send(cfg, event, tier):
        return {"sent": False, "adapter": adapter, "reason": "not configured for this event/tier"}
    if adapter == "push":
        return {"sent": True, "adapter": "push", "deliver": "push", "payload": payload}
    if adapter == "webhook":
        url = env.get(cfg.get("webhook_env") or "")
        if not url:
            return {"sent": False, "adapter": adapter, "error": "env var %s is not set" % cfg.get("webhook_env")}
        req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"),
                                     headers={"Content-Type": "application/json"}, method="POST")
        try:
            with (opener or urllib.request.urlopen)(req, timeout=10) as resp:
                status = getattr(resp, "status", 200)
        except (urllib.error.URLError, OSError) as exc:
            return {"sent": False, "adapter": adapter, "error": str(exc)}
        return {"sent": 200 <= status < 300, "adapter": adapter, "status": status}
    if adapter == "command":
        child_env = dict(env, TR_EVENT=event, TR_KEY=key or "", TR_TIER=tier)
        try:
            proc = subprocess.run(["sh", "-c", cfg["command"]], input=message, **UTF8, capture_output=True,
                                  env=child_env, timeout=30)
        except subprocess.TimeoutExpired:
            return {"sent": False, "adapter": adapter, "error": "command timed out after 30s"}
        except OSError as exc:
            return {"sent": False, "adapter": adapter, "error": "cannot run sh: %s" % exc}
        return {"sent": proc.returncode == 0, "adapter": adapter, "exit": proc.returncode}
    return {"sent": False, "adapter": adapter, "error": "unknown adapter"}


def build_parser():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--event", required=True)
    ap.add_argument("--tier", required=True, choices=["low", "medium", "high"])
    ap.add_argument("--key", default="")
    msg = ap.add_mutually_exclusive_group(required=True)
    msg.add_argument("--message")
    msg.add_argument("--message-file", help="file with the message, or - for stdin")
    ap.add_argument("--repo")
    ap.add_argument("--user-config")
    return ap


def read_message(args):
    if args.message_file is None:
        return args.message
    if args.message_file == "-":
        return sys.stdin.read().strip()
    with open(args.message_file, encoding="utf-8") as fh:
        return fh.read().strip()


def main(argv=None):
    import settings as settings_mod
    args = build_parser().parse_args(argv)
    cfg = settings_mod.load(args.repo, args.user_config)["notify"]
    repo = args.repo or settings_mod.repo_root()
    if cfg.get("adapter") in ("command", "webhook"):
        untrusted = [k for k in ("notify.command", "notify.webhook_env")
                     if settings_mod.from_untrusted_repo(repo, args.user_config, k)]
        if untrusted:
            print(json.dumps({"sent": False, "adapter": cfg.get("adapter"),
                              "error": "%s comes from the repo and is not trusted (settings.py trust --show)"
                                       % ", ".join(untrusted)}))
            return 1
    res = send(cfg, args.event, args.tier, args.key, read_message(args))
    print(json.dumps(res))
    return 0 if res.get("sent") or "reason" in res else 1


if __name__ == "__main__":
    for _stream in (sys.stdout, sys.stderr):  # UTF-8 on every OS, locale and pipe (Windows pipes are cp1252)
        _stream.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
