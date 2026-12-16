# Cloudflare Workers AI

Workers AI exposes OpenAI-compatible chat completions per account.

- `provider`: `cloudflare-workers-ai`
- `model`: a Workers AI text model id, for example one under `@cf/` (required)
- key: `CLOUDFLARE_API_TOKEN` (token with Workers AI read/run permission)
- account: `CLOUDFLARE_ACCOUNT_ID` from the environment; the script builds
  `https://api.cloudflare.com/client/v4/accounts/<account>/ai/v1`.
  `endpoint_env` can name a variable with a full base URL instead (for
  example an AI Gateway URL).
