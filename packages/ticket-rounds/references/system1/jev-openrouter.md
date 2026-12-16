# Jev via OpenRouter

TypeSafe's System One model Jev, reached through OpenRouter's
OpenAI-compatible API.

- `provider`: `jev-openrouter`
- `model`: default `typesafe/jev-router` (OpenRouter model id)
- key: `OPENROUTER_API_KEY` (or the variable named in `api_key_env`)
- endpoint: OpenRouter's public API; no account-specific host.

```sh
export OPENROUTER_API_KEY=...   # in your shell or secret manager, never in settings
python3 <skills>/ticket-rounds/scripts/system1.py decide --decision prioritize \
  --options '["ABC-1","ABC-2"]' --core ABC-1 --prompt "Which ticket first?" --json
```

Start in `shadow` and compare agreement in `.ticket-rounds/system1.jsonl`
before switching a decision to `primary`.
