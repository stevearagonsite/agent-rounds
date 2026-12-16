# Microsoft (Azure OpenAI / Foundry)

Foundry and Azure OpenAI deployments expose the OpenAI-compatible v1 API
at `<resource endpoint>/openai/v1`.

- `provider`: `azure-foundry`
- `model`: the **deployment name** (required)
- key: `AZURE_OPENAI_API_KEY`, sent as the `api-key` header
- endpoint: `AZURE_OPENAI_ENDPOINT` (resource URL, from the environment;
  `/openai/v1` is appended). `endpoint_env` can name another variable that
  holds the full base URL instead.
