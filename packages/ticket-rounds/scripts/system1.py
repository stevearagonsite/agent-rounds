#!/usr/bin/env python3
"""system1: optional fast-decision model behind a swappable provider.

The core always computes its own answer first (heuristics in the skill).
Per decision (prioritize, model_effort, ci_triage) the mode is:

  off      the provider is not called; the core answer is used.
  shadow   the provider is called and logged; the core answer is used.
  primary  the provider answer is used when it is one of the options and
           its confidence >= system1.min_confidence; otherwise the core
           answer is used. Any provider error falls back to the core.

Providers (settings system1.provider): jev-openrouter, azure-foundry,
cloudflare-workers-ai, openai, command. Keys are read only from the
environment variable named by system1.api_key_env (or the provider's
default variable). See references/system1/.

Usage:
  system1.py decide --decision prioritize --options '["A-1","A-2"]' --core A-1 \
      --prompt "Which ticket first?" [--context-file FILE] [--json]
Decisions are appended to <main checkout>/.ticket-rounds/system1.jsonl (shared by worktrees).
"""

import argparse
import datetime as _dt
import http.client
import json
import math
import os
import re
import subprocess
import sys

sys.dont_write_bytecode = True  # no __pycache__ inside the installed skill
UTF8 = {"encoding": "utf-8", "errors": "replace"}  # child output, the same on every OS and locale
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

DECISIONS = ("prioritize", "model_effort", "ci_triage")

PROVIDERS = {
    "jev-openrouter": {"base": "https://openrouter.ai/api/v1", "key_env": "OPENROUTER_API_KEY",
                       "model": "typesafe/jev-router", "auth": "bearer"},
    "openai": {"base": "https://api.openai.com/v1", "key_env": "OPENAI_API_KEY", "model": None, "auth": "bearer"},
    "azure-foundry": {"base_env": "AZURE_OPENAI_ENDPOINT", "suffix": "/openai/v1", "key_env": "AZURE_OPENAI_API_KEY",
                      "model": None, "auth": "api-key"},
    "cloudflare-workers-ai": {"base": "https://api.cloudflare.com/client/v4/accounts/{account}/ai/v1",
                              "account_env": "CLOUDFLARE_ACCOUNT_ID", "key_env": "CLOUDFLARE_API_TOKEN",
                              "model": None, "auth": "bearer"},
}

SYSTEM_PROMPT = (
    "You make one fast decision for a software delivery queue. Pick exactly one of the given options. "
    "Answer with JSON only: {\"choice\": <one option, verbatim>, \"confidence\": <0..1>, "
    "\"rationale\": <one short sentence>}."
)


class ProviderError(Exception):
    pass


class HttpProvider:
    """OpenAI-compatible chat completions (all four reference providers speak it)."""

    def __init__(self, name, cfg, env=None, opener=None):
        env = os.environ if env is None else env
        spec = PROVIDERS[name]
        self.name = name
        self.model = cfg.get("model") or spec.get("model")
        if not self.model:
            raise ProviderError("system1.model is required for %s" % name)
        key_env = cfg.get("api_key_env") or spec["key_env"]
        self.key = env.get(key_env)
        if not self.key:
            raise ProviderError("environment variable %s is not set" % key_env)
        if cfg.get("endpoint_env"):
            base = env.get(cfg["endpoint_env"])
            if not base:
                raise ProviderError("environment variable %s is not set" % cfg["endpoint_env"])
            base = base.rstrip("/")
        elif "base_env" in spec:
            base = env.get(spec["base_env"])
            if not base:
                raise ProviderError("environment variable %s is not set" % spec["base_env"])
            base = base.rstrip("/") + spec.get("suffix", "")
        else:
            base = spec["base"]
            if "{account}" in base:
                account = env.get(spec["account_env"])
                if not account:
                    raise ProviderError("environment variable %s is not set" % spec["account_env"])
                base = base.replace("{account}", account)
        self.url = base + "/chat/completions"
        self.auth = spec["auth"]
        self.timeout = float(cfg.get("timeout_s", 10))
        self.opener = opener or urllib.request.urlopen

    def decide(self, decision, prompt, options, context=None):
        body = {
            "model": self.model,
            "temperature": 0,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": json.dumps({"decision": decision, "question": prompt,
                                                        "options": options, "context": context})},
            ],
        }
        headers = {"Content-Type": "application/json"}
        if self.auth == "api-key":
            headers["api-key"] = self.key
        else:
            headers["Authorization"] = "Bearer " + self.key
        req = urllib.request.Request(self.url, data=json.dumps(body).encode("utf-8"), headers=headers, method="POST")
        try:
            with self.opener(req, timeout=self.timeout) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
        except (urllib.error.URLError, OSError, ValueError, http.client.HTTPException) as exc:
            raise ProviderError("%s request failed: %s" % (self.name, exc))
        try:
            content = payload["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError):
            raise ProviderError("%s returned no message" % self.name)
        return parse_answer(content)


class CommandProvider:
    """Runs a local command: JSON request on stdin, JSON answer on stdout."""

    def __init__(self, cfg):
        if not cfg.get("command"):
            raise ProviderError("system1.command is required for provider 'command'")
        self.command = cfg["command"]
        self.timeout = float(cfg.get("timeout_s", 10))

    def decide(self, decision, prompt, options, context=None):
        req = json.dumps({"decision": decision, "question": prompt, "options": options, "context": context})
        try:
            proc = subprocess.run(["sh", "-c", self.command], input=req, capture_output=True, **UTF8,
                                  timeout=self.timeout)
        except subprocess.TimeoutExpired:
            raise ProviderError("command timed out")
        except OSError as exc:
            raise ProviderError("cannot run sh: %s" % exc)
        if proc.returncode != 0:
            raise ProviderError("command exited %d" % proc.returncode)
        return parse_answer(proc.stdout)


def parse_answer(text):
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        raise ProviderError("answer is not JSON")
    try:
        data = json.loads(m.group(0))
    except ValueError:
        raise ProviderError("answer is not JSON")
    if not isinstance(data, dict):
        raise ProviderError("answer is not a JSON object")
    try:
        conf = float(data.get("confidence", 0))
    except (TypeError, ValueError):
        conf = 0.0
    if not math.isfinite(conf) or not 0.0 <= conf <= 1.0:
        conf = 0.0  # NaN or a percentage would slip past min_confidence
    return {"choice": data.get("choice"), "confidence": conf, "rationale": str(data.get("rationale", ""))[:300]}


def make_provider(cfg, env=None, opener=None):
    name = cfg.get("provider")
    if not name:
        raise ProviderError("system1.provider is not set")
    if name == "command":
        return CommandProvider(cfg)
    if name not in PROVIDERS:
        raise ProviderError("unknown provider '%s'" % name)
    return HttpProvider(name, cfg, env, opener)


def decide(cfg, decision, options, core_choice, prompt, context=None, provider=None, log=None):
    """Return {choice, source, mode, core, system1, error}. Never raises for provider failures."""
    if decision not in DECISIONS:
        raise ValueError("unknown decision '%s'" % decision)
    if core_choice not in options:
        raise ValueError("core choice must be one of the options")
    mode = (cfg.get("decisions") or {}).get(decision, "off")
    result = {"decision": decision, "mode": mode, "core": core_choice, "choice": core_choice, "source": "core",
              "system1": None, "error": None}
    if mode == "off":
        return result
    try:
        prov = provider or make_provider(cfg)
        answer = prov.decide(decision, prompt, options, context)
        result["system1"] = answer
    except ProviderError as exc:
        result["error"] = str(exc)
        answer = None
    if mode == "primary" and answer:
        if answer["choice"] not in options:
            result["error"] = "system1 choice is not one of the options"
        elif answer["confidence"] < float(cfg.get("min_confidence", 0.7)):
            result["error"] = "system1 confidence %.2f below threshold" % answer["confidence"]
        else:
            result["choice"], result["source"] = answer["choice"], "system1"
    result["agree"] = bool(answer) and answer["choice"] == core_choice
    if log:
        log(result)
    return result


class _Refused:
    """Stands in for a provider the developer has not trusted: the core answer is used."""

    def __init__(self, reason):
        self.reason = reason

    def decide(self, *args):
        raise ProviderError(self.reason)


def _file_logger(repo):
    from journal import shared_root, state_path  # the log is shared by every worktree, like the journal

    def write(entry):
        try:
            path = state_path(shared_root(repo), ".ticket-rounds", "system1.jsonl")
        except OSError as exc:
            print("system1: not logged: %s" % exc, file=sys.stderr)
            return
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(dict(entry, at=_dt.datetime.now(_dt.timezone.utc).isoformat())) + "\n")
    return write


def main(argv=None):
    import settings as settings_mod
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("decide")
    p.add_argument("--decision", required=True, choices=DECISIONS)
    p.add_argument("--options", required=True, help="JSON array of options")
    p.add_argument("--core", required=True, help="the core's own choice")
    p.add_argument("--prompt", required=True)
    p.add_argument("--context-file")
    p.add_argument("--repo")
    p.add_argument("--user-config")
    p.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    repo = args.repo or settings_mod.repo_root()
    cfg = settings_mod.load(repo, args.user_config)["system1"]
    context = None
    if args.context_file:
        with open(args.context_file, encoding="utf-8") as fh:
            context = fh.read()[:8000]
    untrusted = [k for k in ("system1.command", "system1.api_key_env", "system1.endpoint_env")
                 if settings_mod.from_untrusted_repo(repo, args.user_config, k)]
    provider = _Refused("%s comes from the repo and is not trusted (settings.py trust --show)"
                        % ", ".join(untrusted)) if untrusted else None
    try:
        res = decide(cfg, args.decision, json.loads(args.options), args.core, args.prompt, context,
                     provider=provider, log=_file_logger(repo))
    except ValueError as exc:
        print("system1: %s" % exc, file=sys.stderr)
        return 1
    print(json.dumps(res, indent=2) if args.json else res["choice"])
    return 0


if __name__ == "__main__":
    for _stream in (sys.stdout, sys.stderr):  # UTF-8 on every OS, locale and pipe (Windows pipes are cp1252)
        _stream.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
