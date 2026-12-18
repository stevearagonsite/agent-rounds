#!/usr/bin/env python3
"""preflight: everything that must hold before the queue takes a ticket.

Blocking checks (any failure exits 1 and the queue does not start):
  settings     merged settings pass the JSON Schema, the lint and the semantic checks;
               the repo layer sets no `system1` or `notify` (developer layer only)
  repo-trust   commands the repo brings (repo layer, its tracker adapters) were trusted
               by the developer with `settings.py trust`; nothing of theirs runs before
  tracker      the configured adapter exists and has a valid frontmatter
  tracker-auth the adapter's `whoami_cmd` answers (only when the adapter has one)
  spec-plan    the sibling spec-plan skill is installed; its schema is installed
               into the repo when missing (never overwritten)
  spec-check   spec-plan's spec_check.py passes with spec.min_cli_version
  pr-review    the sibling pr-review skill is installed
  disk         free disk >= queue.min_free_disk_pct
  code-host    the gh CLI is available, `origin` is a remote on a host gh is
               logged in to (pull requests are opened with gh)
Warnings (reported, not blocking):
  tracker operations the adapter lacks (they become manual steps in the report)
  .gitignore: local state ignored, the repo layer (.ticket-rounds/config.json,
  extensions) still committable
  openspec/ files not committed (worktrees start from the base branch)
Preflight also lists the state folders in .git/info/exclude (local, shared
by every worktree), so `git add -A` never picks up the journal, logs,
stamps, ledgers or ticket text.

Usage: preflight.py [--repo DIR] [--user-config PATH] [--skills-dir DIR] [--json]
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys

sys.dont_write_bytecode = True  # no __pycache__ inside the installed skill
UTF8 = {"encoding": "utf-8", "errors": "replace"}  # child output, the same on every OS and locale

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import settings as settings_mod  # noqa: E402
import tracker_check  # noqa: E402
import queue_state  # noqa: E402

SKILL_DIR = os.path.dirname(HERE)


def _run(cmd, cwd):
    proc = subprocess.run(cmd, cwd=cwd, capture_output=True, **UTF8)
    return proc.returncode, (proc.stdout + proc.stderr).strip()


def _remote_host(url):
    """Host of a git remote URL, or None for a local path."""
    url = (url or "").strip()
    m = re.match(r"^[a-z][a-z0-9+.-]*://(?:[^@/]+@)?([^/:]+)", url, re.I)
    if m:
        return None if url.lower().startswith("file://") else m.group(1)
    m = re.match(r"^(?:[^@/\\]+@)?([^/:\\]+):(?!\\)", url)
    if m and len(m.group(1)) > 1:  # not a Windows drive letter
        return m.group(1)
    return None


def code_host(repo):
    if not shutil.which("gh"):
        return False, "gh CLI missing; pull requests are opened with gh"
    code, url = _run(["git", "remote", "get-url", "origin"], repo)
    if code != 0:
        return False, "no `origin` remote; pull requests need one"
    host = _remote_host(url)
    if host is None:
        return False, "origin is a local path; gh cannot open pull requests there; the queue needs a remote on a host gh serves"
    try:
        proc = subprocess.run(["gh", "auth", "status", "--hostname", host], cwd=repo, capture_output=True,
                              **UTF8, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, "gh auth status failed: %s" % exc
    if proc.returncode != 0:
        return False, "gh is not logged in to %s (`gh auth login --hostname %s`)" % (host, host)
    return True, "gh logged in to %s" % host


def whoami(repo, info, add, warnings, trusted):
    """Run the adapter's whoami_cmd; without one, warn and go on. A repo's own adapter runs only once trusted."""
    packaged = os.path.dirname(os.path.realpath(info["path"])) == os.path.realpath(tracker_check.PKG_TRACKERS)
    if info.get("whoami_cmd") and not (packaged or trusted):
        add("tracker-auth", False, "not run: the repo's adapter is not trusted yet (see repo-trust)")
    elif info.get("whoami_cmd"):
        try:
            proc = subprocess.run(["sh", "-c", info["whoami_cmd"]], cwd=repo, capture_output=True, **UTF8,
                                  timeout=30)
        except (OSError, subprocess.TimeoutExpired) as exc:
            add("tracker-auth", False, "whoami could not run: %s" % exc)
            return
        lines = (proc.stdout.strip() or proc.stderr.strip()).splitlines()
        if proc.returncode == 0:
            add("tracker-auth", True, "whoami: %s" % (lines[0][:120] if lines else "ok"))
        else:
            tail = (proc.stderr.strip() or proc.stdout.strip()).splitlines()[-2:]
            add("tracker-auth", False, "whoami exited %d: %s; check the adapter's credentials"
                % (proc.returncode, " | ".join(tail) or "no output"))
    elif "whoami" in info["capabilities"]:
        warnings.append("run the adapter's whoami before the queue starts (it has no shell command to run here)")
    else:
        warnings.append("tracker adapter has no whoami: credentials are only checked when the first call fails")


def exclude_state(repo, ext_rel):
    """Keep the queue's local state out of every commit, in every worktree, without touching .gitignore:
    .git/info/exclude is local and shared by all worktrees. Returns the lines it added."""
    code, out = _run(["git", "rev-parse", "--path-format=absolute", "--git-path", "info/exclude"], repo)
    if code != 0 or not out:
        return []
    path = out.splitlines()[-1]
    want = ["/.pr-review/", "/.ticket-rounds/*", "!/.ticket-rounds/config.json", "!/.ticket-rounds/extensions/"]
    parts = ext_rel.strip("/").split("/")
    if len(parts) > 1 and parts[0] == ".ticket-rounds" and parts[1] != "extensions":
        want.append("!/.ticket-rounds/%s/" % parts[1])
    try:
        with open(path, encoding="utf-8") as fh:
            have = fh.read()
    except OSError:
        have = ""
    missing = [ln for ln in want if ln not in have.splitlines()]
    if missing:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(("" if not have or have.endswith("\n") else "\n")
                     + "# ticket-rounds and pr-review: local state (journal, logs, ticket text), never committed\n"
                     + "".join(ln + "\n" for ln in missing))
    return missing


def ignore_warnings(repo, ext_rel):
    def ignored(path):
        proc = subprocess.run(["git", "check-ignore", "-q", "--no-index", path], cwd=repo, capture_output=True)
        return proc.returncode  # 0 ignored, 1 not ignored, 128 not a repo
    out = []
    for path in (".ticket-rounds/journal.sqlite", ".pr-review/ledger.json"):
        if ignored(path) == 1:
            out.append("add '%s/' to .gitignore (local state)" % path.split("/")[0])
    for path in (".ticket-rounds/config.json", ext_rel.rstrip("/") + "/risk-tiers.json"):
        if ignored(path) == 0:
            out.append("%s is git-ignored, so the repo layer cannot be committed; ignore only the state: "
                       "`.ticket-rounds/*`, `!.ticket-rounds/config.json`, `!.ticket-rounds/extensions/`" % path)
    return out


def run(repo, user_config=None, skills_dir=None, openspec_bin=None):
    skills_dir = skills_dir or os.path.dirname(SKILL_DIR)
    checks, warnings = [], []

    def add(cid, ok, detail):
        checks.append({"id": cid, "ok": bool(ok), "detail": detail})
        return ok

    try:
        cfg = settings_mod.load(repo, user_config)
        broken = settings_mod.structural(cfg)
        problems = settings_mod.layer_problems(repo, user_config) + (broken or settings_mod.semantic(cfg))
    except settings_mod.SettingsError as exc:
        cfg, broken = None, [str(exc)]
        problems = broken
    add("settings", not problems, "ok" if not problems else "; ".join(problems))
    try:
        trust, items, _ = settings_mod.trust_state(repo)
    except (settings_mod.SettingsError, OSError) as exc:
        trust, items = "untrusted", [{"source": "?", "key": str(exc)}]
    add("repo-trust", trust != "untrusted",
        {"none": "the repo brings no commands", "trusted": "%d repo command(s) trusted" % len(items)}.get(
            trust, "the repo brings %d command(s) or adapter(s) not trusted yet (%s): the developer reads them "
                   "with `python3 %s trust --show` and trusts them at a terminal with the same command without "
                   "--show; an agent never does" % (len(items), ", ".join(i["key"] for i in items),
                                                    os.path.join(HERE, "settings.py"))))
    if broken:  # wrong shapes or types: the other checks read these settings, fix them first
        return {"ok": False, "checks": checks, "warnings": warnings}

    ext_dir = os.path.join(repo, cfg["extensions_dir"])
    if cfg["tracker"].get("adapter"):
        try:
            info = tracker_check.inspect(cfg["tracker"]["adapter"], ext_dir)
            add("tracker", True, "%s (%s)" % (info["adapter"], ", ".join(info["capabilities"])))
            if info["missing"]:
                warnings.append("tracker adapter lacks %s; those steps go to the report as manual commands"
                                % ", ".join(info["missing"]))
            whoami(repo, info, add, warnings, trust == "trusted")
        except (tracker_check.AdapterError, OSError) as exc:
            add("tracker", False, str(exc))
    else:
        add("tracker", False, "tracker.adapter is not set")

    spec_plan = os.path.join(skills_dir, "spec-plan", "scripts")
    if add("spec-plan", os.path.isfile(os.path.join(spec_plan, "spec_check.py")),
           "found next to this skill" if os.path.isdir(spec_plan) else "install the spec-plan package"):
        langs = cfg["spec"].get("languages", {})
        if cfg["spec"]["schema"] == "spec-plan":
            code, out = _run([sys.executable, os.path.join(spec_plan, "install_schema.py"), "--root", repo,
                              "--specs-lang", langs.get("specs", "en"),
                              "--tracker-lang", langs.get("tracker", "es")], repo)
            if out and "already installed" not in out:
                warnings.append("install_schema: " + out.replace("\n", " | "))
        cmd = [sys.executable, os.path.join(spec_plan, "spec_check.py"), "--root", repo,
               "--min-cli", cfg["spec"]["min_cli_version"], "--expect-schema", cfg["spec"]["schema"], "--json"]
        if openspec_bin:
            cmd += ["--openspec-bin", openspec_bin]
        code, out = _run(cmd, repo)
        try:
            report = json.loads(out)
            failed = [c for c in report["checks"] if not c["ok"]]
            add("spec-check", code == 0, "ok" if code == 0 else "; ".join("%s: %s" % (c["id"], c["detail"])
                                                                          for c in failed))
        except ValueError:
            add("spec-check", False, out or "spec_check.py failed with exit %d" % code)
    else:
        add("spec-check", False, "skipped: spec-plan is missing")

    add("pr-review", os.path.isfile(os.path.join(skills_dir, "pr-review", "scripts", "tally.py")),
        "found next to this skill" if os.path.isdir(os.path.join(skills_dir, "pr-review"))
        else "install the pr-review package")

    pct = queue_state.free_disk_pct(repo)
    need = float(cfg["queue"]["min_free_disk_pct"])
    add("disk", pct is not None and pct >= need, "%s%% free, minimum %s%% (queue.min_free_disk_pct; a machine "
                                                 "setting, in the developer layer)" % (pct, need))
    add("code-host", *code_host(repo))

    if exclude_state(repo, cfg["extensions_dir"]):
        warnings.append("added the local state folders to .git/info/exclude (local to this clone, never committed)")
    warnings += ignore_warnings(repo, cfg["extensions_dir"])
    layer = [p for p in (settings_mod.REPO_CONFIG, cfg["extensions_dir"]) if os.path.exists(os.path.join(repo, p))]
    code, pending = _run(["git", "status", "--porcelain", "--"] + layer, repo) if layer else (1, "")
    if code == 0 and pending:
        warnings.append("the repo layer (%s) has files that are not committed: commit them onto %s before "
                        "dispatching; worktrees start from origin/%s and would see no adapter or settings"
                        % (", ".join(layer), cfg["repo"]["base_branch"], cfg["repo"]["base_branch"]))
    code, pending = _run(["git", "status", "--porcelain", "--", "openspec"], repo)
    if code == 0 and pending:
        warnings.append("openspec/ has files that are not committed: get them onto %s (a small pull request) "
                        "before dispatching, worktrees start from origin/%s"
                        % (cfg["repo"]["base_branch"], cfg["repo"]["base_branch"]))
    return {"ok": all(c["ok"] for c in checks), "checks": checks, "warnings": warnings}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--repo")
    ap.add_argument("--user-config")
    ap.add_argument("--skills-dir", help="folder holding the sibling skills (default: this skill's parent)")
    ap.add_argument("--openspec-bin")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    repo = os.path.abspath(args.repo or settings_mod.repo_root())
    res = run(repo, args.user_config, args.skills_dir, args.openspec_bin)
    if args.json:
        print(json.dumps(res, indent=2))
    else:
        for c in res["checks"]:
            print("%s %-10s %s" % ("PASS" if c["ok"] else "FAIL", c["id"], c["detail"]))
        for w in res["warnings"]:
            print("warn %s" % w)
        print("preflight: %s" % ("ok" if res["ok"] else "FAILED, the queue does not start"))
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    for _stream in (sys.stdout, sys.stderr):  # UTF-8 on every OS, locale and pipe (Windows pipes are cp1252)
        _stream.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
