# Project extensions

Everything specific to one project lives in the consumer repo under
`extensions_dir` (default `.ticket-rounds/extensions/`). All files are
optional.

| file | purpose |
|------|---------|
| `risk-tiers.json` | rules that give a ticket its tier and lane (`<skills>/ticket-rounds/scripts/risk_tier.py`) |
| `blocked.json` | paths agents must not touch, with the reason |
| `deploy.md` | how a merge reaches each environment, and what to check after |
| `rubrics/*.md` | review rubrics per path, read by pr-review's compliance hunter |
| `trackers/<name>.md` | a project-specific tracker adapter (wins over the packaged one; used only after `settings.py trust`, see [config.md](config.md)) |

## risk-tiers.json

```json
{
  "default": "medium",
  "default_lane": "feature",
  "rules": [
    { "tier": "high", "lane": "infra", "paths": ["infra/**", "migrations/**"] },
    { "tier": "high", "labels": ["security", "billing"] },
    { "tier": "low", "lane": "docs", "paths": ["docs/**", "*.md"] }
  ]
}
```

The highest matching tier wins. Path globs: `dir/**` matches everything
below `dir`; other patterns use shell-style matching on the whole path.

## blocked.json

```json
{ "paths": ["vendor/**"], "reason": "vendored code, update upstream instead" }
```

## rubrics/*.md

```markdown
---
paths: ["src/api/**"]
---
- Every new endpoint checks the caller's permission before reading data.
```
