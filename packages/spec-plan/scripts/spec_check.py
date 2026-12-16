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
--root defaults to the git top level of the current directory.
The binary can also come from $OPENSPEC_BIN.
"""

import argparse
import json
import os
import re
import subprocess
import sys

sys.dont_write_bytecode = True  # no __pycache__ inside the installed skill

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import yaml_lite  # noqa: E402

DEFAULT_MIN_CLI = "2.1.0"


def parse_version(text):
    m = re.search(r"(\d+)\.(\d+)(?:\.(\d+))?", text or "")
    if not m:
        return None
    return tuple(int(x or 0) for x in m.groups())


def _run(cmd, cwd):
    try:
        proc = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=300)
    except FileNotFoundError:
        return None, "", "not found: %s" % cmd[0]
    except subprocess.TimeoutExpired:
        return None, "", "timed out: %s" % " ".join(cmd)
    return proc.returncode, proc.stdout, proc.stderr


class Report:
    def __init__(self):
        self.checks = []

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

    code, out, err = _run([openspec_bin, "--version"], root)
    have = parse_version(out) if code == 0 else None
    need = parse_version(min_cli)
    if have is None:
        rep.add("cli", False, "openspec CLI not available (%s)" % (err.strip() or "no version"))
    else:
        rep.add("cli", have >= need, "openspec %s, minimum %s" % (".".join(map(str, have)), min_cli))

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
        code, out, err = _run([openspec_bin, "schema", "validate", schema_name], root)
        lines = [ln.strip() for ln in (out + "\n" + err).splitlines()
                 if ln.strip() and not ln.lower().startswith("note:")]
        rep.add("schema_valid", code == 0, "openspec schema validate %s: %s"
                % (schema_name, "; ".join(lines[-3:]) or "exit %s" % code))
    else:
        rep.add("schema_valid", False, "skipped: CLI or schema missing")

    if have is not None and config is not None:
        code, out, err = _run([openspec_bin, "validate", "--all", "--strict", "--no-interactive"], root)
        detail = (out.strip().splitlines() or err.strip().splitlines() or [""])[-1]
        rep.add("validate", code == 0, "openspec validate --all --strict: %s" % (detail or "exit %s" % code))
    else:
        rep.add("validate", False, "skipped: CLI or config missing")
    return rep


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", help="repo root (default: git top level of the current directory)")
    ap.add_argument("--min-cli", default=DEFAULT_MIN_CLI)
    ap.add_argument("--openspec-bin", default=os.environ.get("OPENSPEC_BIN", "openspec"))
    ap.add_argument("--expect-schema", help="fail unless config.yaml names this schema")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    if args.root:
        root = args.root
    else:
        top = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True)
        root = top.stdout.strip() if top.returncode == 0 else "."
    rep = check(os.path.abspath(root), args.min_cli, args.openspec_bin, args.expect_schema)
    if args.json:
        print(json.dumps({"ok": rep.ok, "checks": rep.checks}, indent=2))
    else:
        for c in rep.checks:
            print("%s %-16s %s" % ("PASS" if c["ok"] else "FAIL", c["id"], c["detail"]))
        print("spec-check: %s" % ("ok" if rep.ok else "FAILED, stop the queue"))
    return 0 if rep.ok else 1


if __name__ == "__main__":
    sys.exit(main())
