# System 1 contract

A "System 1" model answers fast, narrow questions. It is **off by
default** and the queue works the same without it.

## Decisions

| decision | question | options |
|----------|----------|---------|
| `prioritize` | which ticket goes first | ticket keys |
| `model_effort` | which model/effort a role needs for a ticket | `"<model>@<effort>"` strings built from `models`/`efforts` |
| `ci_triage` | is a failed CI job flaky, infra or a real failure | `flaky`, `infra`, `real` |

## Modes (`system1.decisions.<decision>`)

- `off` — not called.
- `shadow` — called and logged to `.ticket-rounds/system1.jsonl` with the
  core's own answer and whether they agree; the core's answer is used.
  Use it to measure before trusting.
- `primary` — its answer is used when it is one of the options and
  `confidence >= system1.min_confidence`; otherwise the core's answer.

The core always computes its own answer first, and any provider error,
timeout or malformed answer falls back to it.

## Provider interface

```
decide(decision, question, options, context) -> {choice, confidence, rationale}
```

Request and answer are JSON. `<skills>/ticket-rounds/scripts/system1.py` implements the reference
providers over an OpenAI-compatible chat completions call, plus
`command` (a local command: request on stdin, answer on stdout) for
anything else.

## Settings

In the developer layer only (`~/.config/ticket-rounds/config.json`); in the
repo layer `system1` is ignored and preflight fails ([../config.md](../config.md)).

```json
"system1": {
  "provider": "jev-openrouter",
  "model": null,
  "api_key_env": null,
  "endpoint_env": null,
  "min_confidence": 0.7,
  "timeout_s": 10,
  "decisions": { "prioritize": "shadow", "model_effort": "off", "ci_triage": "off" }
}
```

Keys are only ever read from the environment variable named in
`api_key_env` (or the provider's default variable). Endpoints that are
specific to an account come from environment variables too.

Adapters: [jev-openrouter](jev-openrouter.md) ·
[azure-foundry](azure-foundry.md) ·
[cloudflare-workers-ai](cloudflare-workers-ai.md) · [openai](openai.md).
