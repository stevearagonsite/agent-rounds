#!/usr/bin/env python3
"""settings: layered ticket-rounds configuration.

Layers, least to most specific (the most specific wins, dicts deep-merge,
lists and scalars are replaced):

  1. package defaults      references/defaults.json (next to this skill)
  2. repo                  <repo>/.ticket-rounds/config.json
  3. developer             $XDG_CONFIG_HOME/ticket-rounds/config.json
                           (default ~/.config/ticket-rounds/config.json)

`system1` and `notify` belong to the developer layer only: they run
commands and pick where data goes, so a clone never sets them. The merge
ignores them in the repo layer, and `validate` and preflight reject them there.

The merged result is validated against references/config.schema.json and
linted: no secrets, hosts or absolute paths anywhere (secrets are referenced
by environment variable name only).

Usage:
  settings.py show [--layers]          merged settings as JSON
  settings.py validate                 exit 0 valid, 1 invalid
  settings.py get tracker.adapter      one value (JSON)
  settings.py review --target main     review settings for the pull request's target
                                       branch (its bar applied), ready for pr-review's
                                       tally.py --config
  settings.py needs-change --tier T --lane L
                                       exit 0 when the ticket needs an OpenSpec change, 1 when not
  settings.py move --from "<tracker state>" --to in_progress|in_review|done|blocked
                                       may the core move a ticket now? exit 0 move (prints the
                                       tracker state to set), 3 skip (already there or past it),
                                       4 add a label instead (no blocked state), 1 unknown state
  settings.py branch --key K [--lane L] (--title-file F | --title T)
                                       branch name from tracker.branch_pattern; the key must match
                                       tracker.key_pattern, the slug is [a-z0-9-] only
  settings.py trust [--show]           commands, environment variable names and tracker adapters
                                       the repo brings; without --show the developer, at a terminal,
                                       trusts them (an agent never does). Until then preflight fails
                                       and the scripts do not run them
Options: --repo DIR (default: git top level or cwd), --user-config PATH
"""

import argparse
import json
import os
import re
import subprocess
import sys

sys.dont_write_bytecode = True  # no __pycache__ inside the installed skill
UTF8 = {"encoding": "utf-8", "errors": "replace"}  # child output, the same on every OS and locale

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import jsonschema_lite  # noqa: E402

PKG_REFS = os.path.join(os.path.dirname(HERE), "references")
DEFAULTS_PATH = os.path.join(PKG_REFS, "defaults.json")
SCHEMA_PATH = os.path.join(PKG_REFS, "config.schema.json")
REPO_CONFIG = os.path.join(".ticket-rounds", "config.json")
DEVELOPER_ONLY = ("system1", "notify")  # never taken from the repo layer


class SettingsError(Exception):
    pass


def deep_merge(base, over):
    if not isinstance(base, dict) or not isinstance(over, dict):
        return over
    out = dict(base)
    for key, value in over.items():
        out[key] = deep_merge(out[key], value) if isinstance(out.get(key), dict) and isinstance(value, dict) else value
    return out


def repo_root(start=None):
    try:
        out = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=start or os.getcwd(),
                             capture_output=True, **UTF8, check=True)
        return out.stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return os.path.abspath(start or os.getcwd())


def user_config_path():
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, "ticket-rounds", "config.json")


def _read_json(path):
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except json.JSONDecodeError as exc:
        raise SettingsError("%s is not valid JSON: %s" % (path, exc))
    if not isinstance(data, dict):
        raise SettingsError("%s must hold a JSON object" % path)
    return data


def layers(repo=None, user_config=None):
    """[(name, path, data)] in merge order; missing files are skipped."""
    repo = repo or repo_root()
    out = [("defaults", DEFAULTS_PATH, _read_json(DEFAULTS_PATH))]
    for name, path in (("repo", os.path.join(repo, REPO_CONFIG)), ("user", user_config or user_config_path())):
        if os.path.isfile(path):
            out.append((name, path, _read_json(path)))
    return out


def _without_developer_only(data):
    return {key: value for key, value in data.items() if key not in DEVELOPER_ONLY}


def load(repo=None, user_config=None):
    """Merged settings; the repo layer never contributes `system1` or `notify`."""
    merged = {}
    for name, _, data in layers(repo, user_config):
        merged = deep_merge(merged, _without_developer_only(data) if name == "repo" else data)
    return merged


def layer_problems(repo=None, user_config=None):
    """Keys a layer may not set: `system1` and `notify` in the repo layer."""
    return ["$.%s: only allowed in the developer layer; remove it from %s" % (key, REPO_CONFIG.replace(os.sep, "/"))
            for name, _, data in layers(repo, user_config) if name == "repo"
            for key in DEVELOPER_ONLY if key in data]


# -- lint: no secrets, hosts or absolute paths -------------------------------

_SECRET_KEY = re.compile(r"(secret|password|passwd|token|api[_-]?key|private[_-]?key|credential)", re.I)
_SECRET_VALUE = re.compile(
    r"(sk-[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|xox[abposr]-[A-Za-z0-9-]{10,}"
    r"|AKIA[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{30,}|-----BEGIN [A-Z ]*PRIVATE KEY-----|eyJ[A-Za-z0-9_-]{20,}\.)")
_URL = re.compile(r"[a-z][a-z0-9+.-]*://", re.I)
_HOSTLIKE = re.compile(r"^(?:[a-z0-9-]+\.)+(?:com|net|org|io|dev|app|cloud|ai|co|internal|local|lan)(?::\d+)?(?:/|$)",
                       re.I)
_IP = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b")
_ABS_PATH = re.compile(r"^(?:/|~|[A-Za-z]:[\\/]|\\\\)")
_ENV_NAME = re.compile(r"^[A-Z_][A-Z0-9_]*$")


def lint(value, path="$"):
    problems = []
    if isinstance(value, dict):
        for key, item in value.items():
            sub = "%s.%s" % (path, key)
            if _SECRET_KEY.search(key) and not key.endswith("_env") and item not in (None, "", {}, []):
                problems.append("%s: looks like a secret; store the variable name in '%s_env' instead" % (sub, key))
            if key.endswith("_env") and item is not None and not (isinstance(item, str) and _ENV_NAME.match(item)):
                problems.append("%s: must be an environment variable name" % sub)
            problems += lint(item, sub)
    elif isinstance(value, list):
        for i, item in enumerate(value):
            problems += lint(item, "%s[%d]" % (path, i))
    elif isinstance(value, str):
        if _SECRET_VALUE.search(value):
            problems.append("%s: contains what looks like a credential" % path)
        if _URL.search(value):
            problems.append("%s: contains a URL; hosts belong in environment variables" % path)
        elif _HOSTLIKE.match(value.strip()) or _IP.search(value):
            problems.append("%s: contains a host name or IP address" % path)
        if _ABS_PATH.match(value.strip()):
            problems.append("%s: absolute or home path; use a path relative to the repo" % path)
    return problems


def semantic(cfg):
    problems = []
    tracker = cfg.get("tracker", {})
    if not tracker.get("adapter"):
        problems.append("$.tracker.adapter: not set; pick one of references/trackers/*.md")
    try:
        re.compile(tracker.get("key_pattern") or "")
    except re.error as exc:
        problems.append("$.tracker.key_pattern: invalid regex (%s)" % exc)
    review = cfg.get("review", {})
    bars = review.get("bars", {})
    for branch, spec in (cfg.get("repo", {}).get("branches") or {}).items():
        if isinstance(spec, dict) and spec.get("bar") not in bars:
            problems.append("$.repo.branches.%s.bar: '%s' is not defined in review.bars" % (branch, spec.get("bar")))
    panel = review.get("panel", {})
    if panel.get("min_votes", 0) > panel.get("voters", 3):
        problems.append("$.review.panel: min_votes is greater than voters")
    s1 = cfg.get("system1", {})
    active = [d for d, mode in (s1.get("decisions") or {}).items() if mode != "off"]
    if active:
        if not s1.get("provider"):
            problems.append("$.system1.provider: required because %s is not off" % ", ".join(active))
        elif s1["provider"] == "command":
            if not s1.get("command"):
                problems.append("$.system1.command: required for provider 'command'")
        elif not s1.get("model"):
            problems.append("$.system1.model: required because %s is not off" % ", ".join(active))
    notify = cfg.get("notify", {})
    if notify.get("adapter") == "webhook" and not notify.get("webhook_env"):
        problems.append("$.notify.webhook_env: required for the webhook adapter")
    if notify.get("adapter") == "command" and not notify.get("command"):
        problems.append("$.notify.command: required for the command adapter")
    spec = cfg.get("spec", {})
    if spec.get("require_change_for") == "tiers" and not spec.get("change_tiers"):
        problems.append("$.spec.change_tiers: required when require_change_for is 'tiers'")
    if spec.get("require_change_for") == "lanes" and not spec.get("change_lanes"):
        problems.append("$.spec.change_lanes: required when require_change_for is 'lanes'")
    return problems


def structural(cfg):
    """Schema and lint problems; when there are any, nothing else can trust the settings' shape."""
    with open(SCHEMA_PATH, encoding="utf-8") as fh:
        schema = json.load(fh)
    return jsonschema_lite.validate(cfg, schema) + lint(cfg)


def validate(cfg):
    problems = structural(cfg)
    if problems:
        return problems  # semantic checks assume the schema's types
    return semantic(cfg)


def get(cfg, dotted):
    node = cfg
    for part in dotted.split("."):
        if not isinstance(node, dict) or part not in node:
            raise SettingsError("no setting '%s'" % dotted)
        node = node[part]
    return node


def review_for_branch(cfg, branch):
    """Review settings with the branch's bar applied (unknown branch -> base branch's bar)."""
    review = dict(cfg["review"])
    bars = review.pop("bars", {}) or {}
    branches = cfg["repo"]["branches"]
    entry = branches.get(branch) or branches.get(cfg["repo"]["base_branch"]) or {}
    bar = entry.get("bar")
    merged = deep_merge(review, bars.get(bar, {})) if bar else review
    return {"review": merged, "bar": bar, "environment": entry.get("environment")}


def requires_change(cfg, tier, lane):
    spec = cfg["spec"]
    mode = spec["require_change_for"]
    if mode == "all":
        return True
    if mode == "tiers":
        return tier in spec.get("change_tiers", [])
    return lane in spec.get("change_lanes", [])


STAGES = ("ready", "in_progress", "in_review", "done")
RANK = {name: i for i, name in enumerate(STAGES)}


def stage_of(cfg, name):
    """Logical stage of a tracker state name (tracker.states, then tracker.states.aliases), or None."""
    states = cfg["tracker"]["states"]
    if name in (states.get("ready") or []):
        return "ready"
    for logical in ("in_progress", "in_review", "done", "blocked"):
        if states.get(logical) and states[logical] == name:
            return logical
    return (states.get("aliases") or {}).get(name)


def move_decision(cfg, current, target):
    """(action, value): ("move", state) | ("skip", reason) | ("label", label) | ("unknown", reason).

    Forward means ready < in_progress < in_review < done. `blocked` is reachable from any stage but done,
    and a blocked ticket may go on to any later stage. Nothing ever goes back to ready."""
    if target not in STAGES + ("blocked",):
        raise SettingsError("unknown target '%s'" % target)
    states = cfg["tracker"]["states"]
    cur = stage_of(cfg, current)
    if cur is None:
        return "unknown", ("tracker state '%s' is not in tracker.states nor tracker.states.aliases; add it to "
                           "aliases with the stage it belongs to" % current)
    if target == "ready" or cur == target:
        return "skip", "already %s (%s)" % (cur, current)
    if cur == "done":
        return "skip", "already done (%s)" % current
    if target == "blocked" and not states.get("blocked"):
        return "label", cfg["tracker"].get("labels", {}).get("blocked", "blocked")
    if target == "blocked" or cur == "blocked":
        return "move", states[target]
    if RANK[cur] > RANK[target]:
        return "skip", "already past %s (%s)" % (target, current)
    return "move", states[target]


def slug(title, limit=40):
    import unicodedata
    text = unicodedata.normalize("NFKD", title or "").encode("ascii", "ignore").decode("ascii").lower()
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")[:limit].strip("-")


def branch_name(cfg, key, lane, title):
    tracker = cfg["tracker"]
    if not re.fullmatch(tracker["key_pattern"], key or ""):
        raise SettingsError("key '%s' does not match tracker.key_pattern" % key)
    safe_key = re.sub(r"[^A-Za-z0-9._-]+", "-", key).strip("-")
    safe_lane = re.sub(r"[^a-z0-9-]+", "-", (lane or "").lower()).strip("-")
    try:
        name = tracker["branch_pattern"].format(key=safe_key, lane=safe_lane, slug=slug(title))
    except (KeyError, IndexError, ValueError) as exc:
        raise SettingsError("tracker.branch_pattern: only {key}, {lane} and {slug} are known (%s)" % exc)
    name = re.sub(r"/{2,}", "/", re.sub(r"-{2,}", "-", name)).strip("/-")
    proc = subprocess.run(["git", "check-ref-format", "--branch", name], capture_output=True, **UTF8)
    if proc.returncode != 0:
        raise SettingsError("'%s' is not a valid branch name" % name)
    return name


# -- trust: what a repo can make this machine run ---------------------------
#
# The repo layer and the repo's extensions come with a clone. Commands they
# define (and the environment variable names they pick, which decide what
# secret goes where) run only after the developer has read them and run
# `settings.py trust` at a terminal. A pull that changes any of them needs
# trust again (the digest no longer matches). `system1` and `notify` are not
# listed: load() never takes them from the repo layer, so they cannot run.

def _guarded_key(key):
    return key in ("command", "cmd") or key.endswith("_cmd") or key.endswith("_env")


def _guarded(value, path=""):
    if isinstance(value, dict):
        for key, item in value.items():
            sub = "%s.%s" % (path, key) if path else key
            if _guarded_key(key) and item not in (None, ""):
                yield sub, item
            else:
                yield from _guarded(item, sub)
    elif isinstance(value, list):
        for i, item in enumerate(value):
            yield from _guarded(item, "%s[%d]" % (path, i))


def trust_file():
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, "ticket-rounds", "trusted-repos.json")


def _trust_root(repo):
    from journal import shared_root  # one trust for the main checkout and all its worktrees
    return os.path.realpath(shared_root(repo))


def repo_items(repo=None):
    """Commands, environment variable names and tracker adapters the repo brings, sorted."""
    import hashlib
    repo = repo or repo_root()
    items = []
    path = os.path.join(repo, REPO_CONFIG)
    data = _read_json(path) if os.path.isfile(path) else {}
    for key, value in _guarded(_without_developer_only(data)):
        items.append({"source": REPO_CONFIG, "key": key, "value": value})
    ext = data.get("extensions_dir") or _read_json(DEFAULTS_PATH)["extensions_dir"]
    trackers = os.path.join(repo, ext, "trackers")
    if isinstance(ext, str) and os.path.isdir(trackers):
        for name in sorted(os.listdir(trackers)):
            full = os.path.join(trackers, name)
            if name.endswith(".md") and os.path.isfile(full):
                with open(full, "rb") as fh:
                    body = fh.read()
                cmd = re.search(r"^whoami_cmd:[ \t]*(.*)$", body.decode("utf-8", "replace"), re.M)
                items.append({"source": "%s/trackers/%s" % (ext.rstrip("/"), name),
                              "key": "extensions/trackers/%s" % name,
                              "value": "adapter: read the whole file, the agent follows its commands; whoami_cmd: "
                                       "%s; sha256 %s" % (cmd.group(1).strip() if cmd else "none",
                                                          hashlib.sha256(body).hexdigest()[:16])})
    return sorted(items, key=lambda i: (i["source"], i["key"]))


def _digest(items):
    import hashlib
    return hashlib.sha256(json.dumps(items, sort_keys=True).encode("utf-8")).hexdigest()


def _read_trust():
    try:
        with open(trust_file(), encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def trust_state(repo=None):
    """("none" | "trusted" | "untrusted", items, digest)."""
    repo = repo or repo_root()
    items = repo_items(repo)
    if not items:
        return "none", items, None
    digest = _digest(items)
    return ("trusted" if _read_trust().get(_trust_root(repo)) == digest else "untrusted"), items, digest


def trust(repo=None):
    """Record the repo's current commands as reviewed by the developer."""
    repo = repo or repo_root()
    state, items, digest = trust_state(repo)
    if state == "none":
        return state
    data = _read_trust()
    data[_trust_root(repo)] = digest
    path = trust_file()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, sort_keys=True)
    os.replace(tmp, path)
    return "trusted"


def trust_cli(repo, show):
    state, items, _ = trust_state(repo)
    for item in items:
        print("%s  %s = %s" % (item["source"], item["key"], json.dumps(item["value"], ensure_ascii=False)))
    if state == "none":
        print("trust: this repo brings no commands")
        return 0
    if show:
        print("trust: %s" % state)
        return 0 if state == "trusted" else 1
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        print("settings: trust needs the developer at a terminal; an agent never runs it", file=sys.stderr)
        return 1
    name = os.path.basename(_trust_root(repo))
    answer = input("These commands will run on this machine. Type the repo folder name (%s) to trust them: "
                   % name)
    if answer.strip() != name:
        print("settings: not trusted", file=sys.stderr)
        return 1
    trust(repo)
    print("trust: trusted")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="ticket-rounds layered settings")
    ap.add_argument("--repo")
    ap.add_argument("--user-config")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("show")
    p.add_argument("--layers", action="store_true")
    sub.add_parser("validate")
    p = sub.add_parser("get")
    p.add_argument("key")
    p = sub.add_parser("review")
    p.add_argument("--target", required=True, help="branch the pull request merges into")
    p = sub.add_parser("needs-change")
    p.add_argument("--tier", required=True, choices=["low", "medium", "high"])
    p.add_argument("--lane", default="")
    p = sub.add_parser("move")
    p.add_argument("--from", dest="current", required=True, help="the ticket's state in the tracker now")
    p.add_argument("--to", dest="target", required=True, choices=STAGES[1:] + ("blocked",))
    p = sub.add_parser("branch")
    p.add_argument("--key", required=True)
    p.add_argument("--lane", default="")
    title = p.add_mutually_exclusive_group(required=True)
    title.add_argument("--title")
    title.add_argument("--title-file", help="file with the ticket title, or - for stdin")
    p = sub.add_parser("trust", help="the developer, at a terminal, accepts the commands this repo brings")
    p.add_argument("--show", action="store_true", help="list them and say whether they are trusted")
    args = ap.parse_args(argv)
    try:
        if args.cmd == "trust":
            return trust_cli(args.repo or repo_root(), args.show)
        if args.cmd == "show" and args.layers:
            for name, path, _ in layers(args.repo, args.user_config):
                print("%-8s %s" % (name, os.path.relpath(path) if name == "repo" else path))
            return 0
        cfg = load(args.repo, args.user_config)
        if args.cmd == "show":
            print(json.dumps(cfg, indent=2))
        elif args.cmd == "validate":
            problems = layer_problems(args.repo, args.user_config) + validate(cfg)
            for p in problems:
                print("invalid: %s" % p)
            print("settings: %s" % ("ok" if not problems else "%d problem(s)" % len(problems)))
            return 1 if problems else 0
        elif args.cmd == "get":
            print(json.dumps(get(cfg, args.key)))
        elif args.cmd == "review":
            print(json.dumps(review_for_branch(cfg, args.target), indent=2))
        elif args.cmd == "needs-change":
            needed = requires_change(cfg, args.tier, args.lane)
            print("true" if needed else "false")
            return 0 if needed else 1
        elif args.cmd == "move":
            action, value = move_decision(cfg, args.current, args.target)
            key = {"move": "state", "label": "label"}.get(action, "reason")
            print(json.dumps({"action": action, key: value}, ensure_ascii=False))
            return {"move": 0, "skip": 3, "label": 4}.get(action, 1)
        elif args.cmd == "branch":
            if args.title_file:
                with (sys.stdin if args.title_file == "-" else open(args.title_file, encoding="utf-8")) as fh:
                    title = fh.read().strip()
            else:
                title = args.title
            print(branch_name(cfg, args.key, args.lane, title))
        return 0
    except SettingsError as exc:
        print("settings: %s" % exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    for _stream in (sys.stdout, sys.stderr):  # UTF-8 on every OS, locale and pipe (Windows pipes are cp1252)
        _stream.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
