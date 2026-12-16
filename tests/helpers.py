"""Shared paths and helpers for the test suite (stdlib only)."""

import contextlib
import io
import os
import shutil
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True  # keep packages free of __pycache__ (apm copies the folder)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PKGS = os.path.join(ROOT, "packages")
TICKET = os.path.join(PKGS, "ticket-rounds")
REVIEW = os.path.join(PKGS, "pr-review")
SPEC = os.path.join(PKGS, "spec-plan")
FIXTURES = os.path.join(ROOT, "tests", "fixtures")
FAKE_BIN = os.path.join(FIXTURES, "bin")

for scripts in (os.path.join(TICKET, "scripts"), os.path.join(REVIEW, "scripts"), os.path.join(SPEC, "scripts")):
    if scripts not in sys.path:
        sys.path.insert(0, scripts)


def tempdir(test):
    path = tempfile.mkdtemp(prefix="agent-rounds-test-")
    test.addCleanup(shutil.rmtree, path, True)
    return path


def git_repo(test):
    path = tempdir(test)
    for cmd in (["git", "init", "-q", "-b", "main"],
                ["git", "config", "user.email", "test@example.invalid"],
                ["git", "config", "user.name", "Test"],
                ["git", "config", "commit.gpgsign", "false"]):
        subprocess.run(cmd, cwd=path, check=True, capture_output=True)
    return path


def commit(repo, files, message="change"):
    for rel, content in files.items():
        full = os.path.join(repo, rel)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w", encoding="utf-8") as fh:
            fh.write(content)
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-q", "-m", message], cwd=repo, check=True, capture_output=True)
    return subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, check=True, capture_output=True,
                          text=True).stdout.strip()


@contextlib.contextmanager
def quiet():
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        yield out, err
