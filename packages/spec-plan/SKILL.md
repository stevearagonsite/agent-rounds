---
name: spec-plan
description: OpenSpec schema "spec-plan" — behavior specs live in the repo, the plan and its progress live in the ticket tracker. Use when opening, writing, validating or archiving an OpenSpec change, when a repo needs the spec-plan schema installed, or when running spec-check before a ticket queue.
---

# spec-plan

An OpenSpec workflow schema with two artifacts:

1. `specs` — behavior deltas under `specs/**/*.md`.
2. `tracker` — `tracker.md`, a pointer to the ticket. It requires `specs`.

`apply` requires the tracker pointer and its instruction ends with
`openspec archive`. The plan, tasks and progress never live in the repo: they
live on the ticket.

Requires the OpenSpec CLI, version 2.1 or later. There is no mode without
specs.

## Install into a repo

Run from the repo root (paths below are relative to this skill's folder):

```sh
python3 scripts/install_schema.py --root . --specs-lang en --tracker-lang es
```

- Copies `openspec/schemas/spec-plan/` when missing.
- Writes `openspec/config.yaml` when missing (`schema: spec-plan` plus a
  `context:` with the language rules).
- Never overwrites. Mismatches are printed for a human to settle.

## spec-check

```sh
python3 scripts/spec_check.py --root . --min-cli 2.1.0
```

Exits 1 when any check fails; a queue must stop. Checks: CLI present and new
enough, `openspec/config.yaml` exists, `schema:` points at
`openspec/schemas/<name>/`, `context:` is not empty, the schema has a specs
artifact and a tracker pointer artifact that requires it, `apply.requires`
includes the pointer, `apply.instruction` ends with `openspec archive`,
`openspec schema validate <name>` accepts the schema, and
`openspec validate --all --strict` passes. See
[references/spec-check.md](references/spec-check.md).

## Writing a change

1. `openspec list --specs` — reuse an existing capability when the behavior
   belongs there. Name new capabilities for the durable behavior, never for
   the work.
2. `openspec new change <name> --schema spec-plan`.
3. Write `specs/<capability>/spec.md` following
   [references/writing-specs.md](references/writing-specs.md).
4. Write `tracker.md` (pointer only) and put the plan on the ticket in the
   tracker language.
5. `openspec validate --all --strict` must be green before a pull request
   opens.
6. After the pull request of the last phase merges: `openspec archive <name>`.

## Context

`openspec/config.yaml` `context:` holds only constraints an agent cannot
deduce from the code: languages, compliance rules, hard platform limits. No
architecture summaries, no file maps.
