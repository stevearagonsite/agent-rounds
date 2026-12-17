# spec-check

`<skills>/spec-plan/scripts/spec_check.py` decides whether a repo can run spec-driven work.
Every check is required. Output is one line per check (`--json` for a
machine-readable report) and exit code 1 on any failure.

| id | passes when |
|----|-------------|
| `cli` | `openspec --version` runs and is >= `--min-cli` (default 2.1.0) |
| `config` | `openspec/config.yaml` exists and is a mapping |
| `schema_ref` | `schema: <name>` and `openspec/schemas/<name>/schema.yaml` exists |
| `context` | `context:` is a non-empty string |
| `specs_artifact` | an artifact `generates` a `specs/**/*.md` pattern |
| `tracker_artifact` | an artifact generates `tracker.md` and `requires` the specs artifact |
| `apply_requires` | `apply.requires` lists the tracker artifact |
| `apply_archive` | the last non-empty line of `apply.instruction` contains `openspec archive` |
| `schema_valid` | `openspec schema validate <name>` exits 0 (templates exist, the structure is what the CLI expects) |
| `validate` | `openspec validate --all --strict --no-interactive` exits 0 |

Warnings (not blocking): capability folders that are not kebab-case ASCII
(`session timeout`, `sesión-expira`) — they work, but invite near-duplicate
capabilities.

`--exec ARGS` runs the checked CLI with ARGS (exit 127 when it is missing or
too old); `--archive-check CHANGE` runs `archive CHANGE --yes` on a temporary
copy of `openspec/` and reports what OpenSpec says.

The schema does not have to be `spec-plan`: any project schema that meets
these checks works. The binary can be overridden with `--openspec-bin` or
`$OPENSPEC_BIN`.

## When it fails

- `cli`: install or upgrade the OpenSpec CLI (the message says how; with
  npx and no global install, set `OPENSPEC_BIN="npx -y @fission-ai/openspec@2.4.1"`, an exact version, never `@latest`).
- `config` / `schema_ref` / `context`: run `python3 <skills>/spec-plan/scripts/install_schema.py` from the repo; it
  creates what is missing and prints what it will not overwrite.
- `schema_valid`: the CLI's own message names the problem (often a missing
  template); restore the file or reinstall the schema.
- artifact and apply checks: the project schema was edited; compare it with
  `openspec/schemas/spec-plan/schema.yaml` in this skill.
- `validate`: run `openspec validate --all --strict` and fix the reported
  items before starting the queue.
