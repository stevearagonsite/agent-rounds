#!/usr/bin/env python3
"""Install the spec-plan OpenSpec schema into a consumer repo if it is missing.

- Copies openspec/schemas/spec-plan/ from this package when the repo has none.
- Writes openspec/config.yaml when it does not exist, pointing `schema:` at
  spec-plan and filling `context:` with the language rules.
- Never overwrites: an existing schema or config is left alone and any
  mismatch is reported so a human decides.

Usage: install_schema.py [--root DIR] [--specs-lang en] [--tracker-lang es] [--dry-run] [--json]
--root defaults to the git top level of the current directory. A skill
folder is refused as root: the schema belongs in the consumer repo.
Exit 0 when the repo ends up with the schema and a config, 1 otherwise.
"""

import argparse
import filecmp
import json
import os
import shutil
import subprocess
import sys

sys.dont_write_bytecode = True  # no __pycache__ inside the installed skill
UTF8 = {"encoding": "utf-8", "errors": "replace"}  # child output, the same on every OS and locale

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import yaml_lite  # noqa: E402

SCHEMA_NAME = "spec-plan"
PKG_SCHEMA = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                          "openspec", "schemas", SCHEMA_NAME)

LANG_NAMES = {"en": "English", "es": "Spanish", "pt": "Portuguese", "fr": "French", "de": "German", "it": "Italian"}


def lang_name(code):
    return LANG_NAMES.get(code, code)


def config_text(specs_lang, tracker_lang):
    return (
        "schema: %s\n"
        "\n"
        "# Only constraints an agent cannot deduce from the code.\n"
        "context: |\n"
        "  Write specs in %s.\n"
        "  Write tracker.md and every tracker comment in %s.\n"
        % (SCHEMA_NAME, lang_name(specs_lang), lang_name(tracker_lang))
    )


def _same_text(a, b):
    """Byte-equal once line endings are ignored: Git for Windows checks text out with CRLF."""
    with open(a, "rb") as fa, open(b, "rb") as fb:
        return fa.read().replace(b"\r\n", b"\n") == fb.read().replace(b"\r\n", b"\n")


def _dirs_differ(a, b):
    cmp = filecmp.dircmp(a, b)
    if cmp.left_only or cmp.right_only or cmp.funny_files:
        return True
    if any(not _same_text(os.path.join(a, f), os.path.join(b, f)) for f in cmp.diff_files):
        return True
    return any(_dirs_differ(os.path.join(a, d), os.path.join(b, d)) for d in cmp.common_dirs)


def repo_root(cwd=None):
    out = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=cwd or os.getcwd(), capture_output=True,
                         **UTF8)
    return out.stdout.strip() if out.returncode == 0 else os.path.abspath(cwd or os.getcwd())


def is_skill_folder(path):
    """A skill installed inside a repo (SKILL.md below the repo's top level) is never the consumer repo.

    A repo whose top level is itself a skill is a valid root."""
    path = os.path.realpath(path)
    if path == os.path.realpath(os.path.join(PKG_SCHEMA, os.pardir, os.pardir, os.pardir)):
        return True
    if not os.path.isfile(os.path.join(path, "SKILL.md")):
        return False
    return os.path.realpath(repo_root(path)) != path


def _schema_version(folder):
    try:
        return int((yaml_lite.load_file(os.path.join(folder, "schema.yaml")) or {}).get("version"))
    except (yaml_lite.YamlError, OSError, TypeError, ValueError):
        return None


def schema_drift(dest):
    """Why the repo's copy differs from the package's, without touching it."""
    have, ship = _schema_version(dest), _schema_version(PKG_SCHEMA)
    where = "openspec/schemas/%s/" % SCHEMA_NAME
    compare = "compare with `diff -ru %s %s` and update it by hand" % (PKG_SCHEMA, where)
    if have is not None and ship is not None and have < ship:
        return "keep existing %s: version %d is older than the packaged version %d; %s" % (where, have, ship, compare)
    if have is not None and ship is not None and have > ship:
        return "keep existing %s: version %d is newer than this package (%d); update the package" % (where, have, ship)
    return "keep existing %s: same version %s but edited in this repo; %s" % (where, have, compare)


def install(root, specs_lang="en", tracker_lang="es", dry_run=False):
    actions, problems = [], []
    if is_skill_folder(root):
        return {"ok": False, "root": root, "dry_run": dry_run, "actions": [],
                "problems": ["%s is a skill folder; run from the repo (or pass --root <repo>)" % root]}
    links = [rel for rel in ("openspec", os.path.join("openspec", "schemas"),
                             os.path.join("openspec", "schemas", SCHEMA_NAME), os.path.join("openspec", "config.yaml"))
             if os.path.islink(os.path.join(root, rel))]
    if links:  # a clone could point them anywhere on disk
        return {"ok": False, "root": root, "dry_run": dry_run, "actions": [],
                "problems": ["%s is a symlink; nothing is written through it (make it a real folder)" % links[0]]}
    dest = os.path.join(root, "openspec", "schemas", SCHEMA_NAME)
    if not os.path.isdir(dest):
        actions.append("copy schema to openspec/schemas/%s/" % SCHEMA_NAME)
        if not dry_run:
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            shutil.copytree(PKG_SCHEMA, dest)
    elif _dirs_differ(PKG_SCHEMA, dest):
        actions.append(schema_drift(dest))

    cfg = os.path.join(root, "openspec", "config.yaml")
    if not os.path.isfile(cfg):
        actions.append("write openspec/config.yaml (schema %s, specs %s, tracker %s)"
                       % (SCHEMA_NAME, specs_lang, tracker_lang))
        if not dry_run:
            os.makedirs(os.path.dirname(cfg), exist_ok=True)
            for sub in ("specs", os.path.join("changes", "archive")):
                os.makedirs(os.path.join(root, "openspec", sub), exist_ok=True)
            with open(cfg, "w", encoding="utf-8") as fh:
                fh.write(config_text(specs_lang, tracker_lang))
    else:
        try:
            current = yaml_lite.load_file(cfg) or {}
        except yaml_lite.YamlError as exc:
            current = {}
            problems.append("openspec/config.yaml unreadable: %s" % exc)
        if current.get("schema") != SCHEMA_NAME:
            problems.append("openspec/config.yaml uses schema '%s'; set `schema: %s` or point it at another "
                            "project schema that passes spec-check" % (current.get("schema"), SCHEMA_NAME))
        if not str(current.get("context") or "").strip():
            problems.append("openspec/config.yaml has no `context:`; add the language lines:\n"
                            + config_text(specs_lang, tracker_lang).split("context: |\n", 1)[1])
    return {"ok": not problems, "root": root, "dry_run": dry_run, "actions": actions, "problems": problems}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", help="repo root (default: git top level of the current directory)")
    ap.add_argument("--specs-lang", default="en")
    ap.add_argument("--tracker-lang", default="es")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    res = install(os.path.abspath(args.root or repo_root()), args.specs_lang, args.tracker_lang, args.dry_run)
    if args.json:
        print(json.dumps(res, indent=2))
    else:
        for a in res["actions"]:
            print("-", a)
        for p in res["problems"]:
            print("! ", p)
        if not res["actions"] and not res["problems"]:
            print("spec-plan schema already installed")
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    for _stream in (sys.stdout, sys.stderr):  # UTF-8 on every OS, locale and pipe (Windows pipes are cp1252)
        _stream.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
