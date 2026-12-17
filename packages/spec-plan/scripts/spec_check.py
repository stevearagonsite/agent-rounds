#!/usr/bin/env python3
"""spec-check: verify a repo is ready to run spec-driven work with OpenSpec.

Every check must pass; any failure exits 1 so a queue can stop before it
starts. Checks, in order:

  cli            openspec CLI present and >= --min-cli
  config         openspec/config.yaml exists and parses
  schema_ref     config `schema:` names a project schema in openspec/schemas/<name>/
  context        config `context:` is not empty
  specs_artifact the schema has an artifact that generates specs/**/*.md
  tracker_artifact the schema has an artifact that generates tracker.md and requires the specs artifact
  apply_requires apply.requires includes the tracker artifact
  apply_archive  apply.instruction ends with an `openspec archive` line
  schema_valid   `openspec schema validate <name>` accepts the schema (templates included)
  validate       `openspec validate --all --strict` passes

Usage: spec_check.py [--root DIR] [--min-cli 2.1.0] [--expect-schema NAME] [--openspec-bin openspec] [--json]
       spec_check.py [--min-cli 2.1.0] --exec ARGS...        run the checked CLI with ARGS (only if new enough)
       spec_check.py [--min-cli 2.1.0] --archive-check NAME  try `openspec archive NAME` on a copy of openspec/
--root defaults to the git top level of the current directory.
The binary comes from --openspec-bin, else $OPENSPEC_BIN, else `openspec` in PATH. It may be a path
(spaces allowed) or a command with arguments, for example "npx -y @fission-ai/openspec@2.4.1".
Use --exec for every other OpenSpec call (validate in the stamp, the spec gate), so the version that
was checked is the one that runs.
"""

import argparse
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True  # no __pycache__ inside the installed skill
UTF8 = {"encoding": "utf-8", "errors": "replace"}  # child output, the same on every OS and locale

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import yaml_lite  # noqa: E402

DEFAULT_MIN_CLI = "2.1.0"


TESTED_CLI = "2.4.1"  # the newest OpenSpec these skills were tested with; suggested pinned, never @latest
INSTALL_HINT = ("install OpenSpec %s or later, pinned: `npm install -g @fission-ai/openspec@" + TESTED_CLI + "`, or "
                "without a global install set OPENSPEC_BIN=\"npx -y @fission-ai/openspec@" + TESTED_CLI + "\"")
_VERSION = r"v?(\d+)\.(\d+)(?:\.(\d+))?(-[0-9A-Za-z.-]+)?"
_CAPABILITY = re.compile(r"^[a-z0-9][a-z0-9-]*$")
_WINDOWS_DEVICE = re.compile(r"^(con|prn|aux|nul|com[0-9]|lpt[0-9])(\.|$)", re.I)


def parse_version(text):
    """(major, minor, patch, release) from `openspec --version`, or None.

    A line holding only a version wins over versions inside other lines (update notices, runtime
    warnings); a prerelease (2.1.0-beta.1) sorts below its release."""
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    found = None
    for ln in lines:
        found = re.fullmatch(r"(?:openspec\s+)?(?:version\s+)?" + _VERSION, ln, re.I)
        if found:
            break
    if found is None:
        for ln in lines:
            found = re.search(_VERSION, ln)
            if found:
                break
    if found is None:
        return None
    major, minor, patch, pre = found.groups()
    return int(major), int(minor), int(patch or 0), 0 if pre else 1


def show_version(v):
    return "%d.%d.%d%s" % (v[0], v[1], v[2], "" if v[3] else " (prerelease)")


def command_of(openspec_bin):
    """One executable path (spaces allowed) or a command with arguments."""
    if os.path.isfile(openspec_bin) or shutil.which(openspec_bin):
        return [openspec_bin]
    try:
        return shlex.split(openspec_bin) or [openspec_bin]
    except ValueError:
        return [openspec_bin]


def cli_version(cmd, root, min_cli):
    """(ok, version tuple or None, detail)."""
    code, out, err = _run(cmd + ["--version"], root)
    have = parse_version(out) if code == 0 else None
    if have is None:
        return False, None, "OpenSpec CLI not available (%s); %s" % (
            (err.strip() or out.strip() or "no version").splitlines()[-1], INSTALL_HINT % min_cli)
    if have < parse_version(min_cli):
        return False, have, "openspec %s, minimum %s; %s" % (show_version(have), min_cli, INSTALL_HINT % min_cli)
    return True, have, "openspec %s, minimum %s" % (show_version(have), min_cli)


def _run(cmd, cwd):
    try:
        proc = subprocess.run(cmd, cwd=cwd, capture_output=True, **UTF8, timeout=300)
    except (FileNotFoundError, PermissionError):
        return None, "", "not found: %s" % cmd[0]
    except subprocess.TimeoutExpired:
        return None, "", "timed out: %s" % " ".join(cmd)
    return proc.returncode, proc.stdout, proc.stderr


class Report:
    def __init__(self):
        self.checks = []
        self.warnings = []

    def add(self, cid, ok, detail):
        self.checks.append({"id": cid, "ok": bool(ok), "detail": detail})
        return ok

    @property
    def ok(self):
        return all(c["ok"] for c in self.checks)


def _generates_specs(pattern):
    return isinstance(pattern, str) and pattern.replace("\\", "/").startswith("specs/") and pattern.endswith(".md")


def _last_line(text):
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    return lines[-1] if lines else ""


def check(root, min_cli=DEFAULT_MIN_CLI, openspec_bin="openspec", expect_schema=None):
    rep = Report()
    cmd = command_of(openspec_bin)
    cli_ok, have, detail = cli_version(cmd, root, min_cli)
    rep.add("cli", cli_ok, detail)

    cfg_path = os.path.join(root, "openspec", "config.yaml")
    config = None
    if not os.path.isfile(cfg_path):
        rep.add("config", False, "openspec/config.yaml is missing")
    else:
        try:
            config = yaml_lite.load_file(cfg_path) or {}
            ok = isinstance(config, dict)
            rep.add("config", ok, "openspec/config.yaml parsed" if ok else "config.yaml is not a mapping")
            if not ok:
                config = None
        except (yaml_lite.YamlError, OSError) as exc:
            rep.add("config", False, "openspec/config.yaml unreadable: %s" % exc)

    schema = None
    schema_name = None
    if config is not None:
        name = config.get("schema")
        schema_file = os.path.join(root, "openspec", "schemas", str(name), "schema.yaml") if name else None
        if not name:
            rep.add("schema_ref", False, "config has no `schema:`")
        elif expect_schema and name != expect_schema:
            rep.add("schema_ref", False, "config uses schema '%s', expected '%s'" % (name, expect_schema))
        elif not os.path.isfile(schema_file):
            rep.add("schema_ref", False, "schema '%s' is not in openspec/schemas/%s/" % (name, name))
        else:
            try:
                schema = yaml_lite.load_file(schema_file)
                rep.add("schema_ref", isinstance(schema, dict), "openspec/schemas/%s/schema.yaml" % name)
                schema_name = str(name)
            except (yaml_lite.YamlError, OSError) as exc:
                rep.add("schema_ref", False, "schema.yaml unreadable: %s" % exc)
                schema = None
        context = config.get("context")
        rep.add("context", isinstance(context, str) and context.strip() != "",
                "context present" if isinstance(context, str) and context.strip() else "`context:` is empty or missing")

    if isinstance(schema, dict):
        artifacts = schema.get("artifacts") or []
        specs = [a for a in artifacts if isinstance(a, dict) and _generates_specs(a.get("generates"))]
        rep.add("specs_artifact", bool(specs),
                "artifact '%s' generates %s" % (specs[0]["id"], specs[0]["generates"]) if specs
                else "no artifact generates specs/**/*.md")
        spec_ids = {a.get("id") for a in specs}
        trackers = [a for a in artifacts if isinstance(a, dict) and a.get("generates") == "tracker.md"]
        tracker = next((t for t in trackers if spec_ids & set(t.get("requires") or [])), None)
        if not trackers:
            rep.add("tracker_artifact", False, "no artifact generates tracker.md")
        elif tracker is None:
            rep.add("tracker_artifact", False, "tracker.md artifact does not require the specs artifact")
        else:
            rep.add("tracker_artifact", True, "artifact '%s' requires %s" % (tracker["id"], sorted(spec_ids)))
        apply = schema.get("apply") if isinstance(schema.get("apply"), dict) else {}
        requires = apply.get("requires") or []
        rep.add("apply_requires", tracker is not None and tracker["id"] in requires,
                "apply.requires = %s" % requires)
        last = _last_line(apply.get("instruction"))
        rep.add("apply_archive", "openspec archive" in last,
                "apply.instruction ends with: %s" % (last or "<empty>"))

    if have is not None and schema_name:
        code, out, err = _run(cmd + ["schema", "validate", schema_name], root)
        lines = [ln.strip() for ln in (out + "\n" + err).splitlines()
                 if ln.strip() and not ln.lower().startswith("note:")]
        rep.add("schema_valid", code == 0, "openspec schema validate %s: %s"
                % (schema_name, "; ".join(lines[-3:]) or "exit %s" % code))
    elif have is None:
        rep.add("schema_valid", False, "skipped: the OpenSpec CLI is not available")
    else:
        rep.add("schema_valid", False, "skipped: no project schema to validate (see schema_ref)")

    if have is not None and config is not None:
        code, out, err = _run(cmd + ["validate", "--all", "--strict", "--no-interactive"], root)
        lines = [ln.strip() for ln in (out + "\n" + err).splitlines() if ln.strip()]
        failed = [ln for ln in lines if ln.startswith(("✗", "x ", "FAIL"))]
        totals = [ln for ln in lines if ln.lower().startswith("totals")]
        detail = "; ".join(failed[:5] + totals[-1:]) or (lines[-1] if lines else "exit %s" % code)
        rep.add("validate", code == 0, "openspec validate --all --strict: %s" % detail)
    else:
        rep.add("validate", False, "skipped: CLI or config missing")
    rep.warnings += capability_warnings(root)
    return rep


def capability_warnings(root):
    """Capability folders should be kebab-case ASCII: a space or an accent makes a second, near-duplicate name."""
    dirs = [os.path.join(root, "openspec", "specs")]
    changes = os.path.join(root, "openspec", "changes")
    if os.path.isdir(changes):
        dirs += [os.path.join(changes, c, "specs") for c in sorted(os.listdir(changes)) if c != "archive"]
    out = []
    for d in dirs:
        if not os.path.isdir(d):
            continue
        for name in sorted(os.listdir(d)):
            if os.path.isdir(os.path.join(d, name)) and _WINDOWS_DEVICE.match(name):
                out.append("capability '%s' (%s) is a reserved device name on Windows: the folder cannot be "
                           "checked out there; rename it" % (name, os.path.relpath(d, root)))
            elif os.path.isdir(os.path.join(d, name)) and not _CAPABILITY.match(name):
                out.append("capability '%s' (%s) is not kebab-case ASCII; prefer [a-z0-9-] names in the specs "
                           "language" % (name, os.path.relpath(d, root)))
    return out


def exec_cli(cmd, root, min_cli, args):
    ok, _, detail = cli_version(cmd, root, min_cli)
    if not ok:
        print("spec-check: %s" % detail, file=sys.stderr)
        return 127
    try:
        return subprocess.run(cmd + list(args), cwd=root).returncode
    except OSError as exc:
        print("spec-check: %s" % exc, file=sys.stderr)
        return 127


def archive_check(cmd, root, min_cli, change):
    """Run `openspec archive CHANGE` on a copy of openspec/: a stale MODIFIED block shows up before the merge."""
    ok, _, detail = cli_version(cmd, root, min_cli)
    if not ok:
        print("spec-check: %s" % detail, file=sys.stderr)
        return 127
    if not os.path.isdir(os.path.join(root, "openspec", "changes", change)):
        print("spec-check: no active change '%s'" % change, file=sys.stderr)
        return 1
    work = tempfile.mkdtemp(prefix="spec-check-archive-")
    try:
        shutil.copytree(os.path.join(root, "openspec"), os.path.join(work, "openspec"))
        code, out, err = _run(cmd + ["archive", change, "--yes"], work)
        print((out + err).strip())
        print("archive-check %s: %s" % (change, "ok" if code == 0 else "FAILED; refresh the change against the "
                                                                    "current specs before the merge"))
        return 0 if code == 0 else 1
    finally:
        shutil.rmtree(work, ignore_errors=True)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", help="repo root (default: git top level of the current directory)")
    ap.add_argument("--min-cli", default=DEFAULT_MIN_CLI)
    ap.add_argument("--openspec-bin", default=os.environ.get("OPENSPEC_BIN", "openspec"))
    ap.add_argument("--expect-schema", help="fail unless config.yaml names this schema")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--archive-check", metavar="CHANGE", help="try archiving CHANGE on a copy of openspec/")
    ap.add_argument("--exec", nargs=argparse.REMAINDER, help="run the checked OpenSpec CLI with these arguments")
    args = ap.parse_args(argv)
    if args.root:
        root = args.root
    else:
        top = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, **UTF8)
        root = top.stdout.strip() if top.returncode == 0 else "."
    root = os.path.abspath(root)
    if args.exec is not None:
        return exec_cli(command_of(args.openspec_bin), root, args.min_cli, args.exec)
    if args.archive_check:
        return archive_check(command_of(args.openspec_bin), root, args.min_cli, args.archive_check)
    rep = check(root, args.min_cli, args.openspec_bin, args.expect_schema)
    if args.json:
        print(json.dumps({"ok": rep.ok, "checks": rep.checks, "warnings": rep.warnings}, indent=2))
    else:
        for c in rep.checks:
            print("%s %-16s %s" % ("PASS" if c["ok"] else "FAIL", c["id"], c["detail"]))
        for w in rep.warnings:
            print("WARN %s" % w)
        print("spec-check: %s" % ("ok" if rep.ok else "FAILED, stop the queue"))
    return 0 if rep.ok else 1


if __name__ == "__main__":
    for _stream in (sys.stdout, sys.stderr):  # UTF-8 on every OS, locale and pipe (Windows pipes are cp1252)
        _stream.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
