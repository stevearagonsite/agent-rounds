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

## Where to run

- `<skills>` is the folder that holds the installed skills: the parent of
  the folder this SKILL.md is in (for example `.agents/skills`). Write that
  path where the commands say `<skills>`.
- Run every command from the root of the repo or worktree being worked on,
  never from the skill folder: the scripts find the repo with git from the
  current directory.
- Nothing carries over between sessions except files. Read the state back
  from them; do not rely on what an earlier session said.

## Install into a repo

```sh
python3 <skills>/spec-plan/scripts/install_schema.py --specs-lang en --tracker-lang es
```

What it writes (`openspec/`) must reach the base branch (a small pull
request of its own) before work starts, so every branch and worktree has it.

- Copies `openspec/schemas/spec-plan/` when missing.
- Writes `openspec/config.yaml` when missing (`schema: spec-plan` plus a
  `context:` with the language rules).
- Never overwrites. Mismatches are printed for a human to settle.

## spec-check

```sh
python3 <skills>/spec-plan/scripts/spec_check.py --min-cli 2.1.0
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
2. `openspec new change <name> --schema spec-plan`, in the branch (or
   worktree) of the ticket, so the change is committed with the work.
3. `openspec instructions specs --change <name>` prints where the file goes
   (`openspec/changes/<name>/specs/<capability>/spec.md`) and its rules.
   Write it following [references/writing-specs.md](references/writing-specs.md).
4. `openspec instructions tracker --change <name>`, then write `tracker.md`
   (pointer only). Put the plan on the ticket in the tracker language: with
   ticket-rounds, through its tracker adapter (`comment`); without it, with
   whatever tool reaches your tracker, or hand the plan to the developer to
   paste.
5. `openspec validate --all --strict` must be green before a pull request
   opens.
6. After the pull request of the last phase merges: `openspec archive <name>`.

## Context

`openspec/config.yaml` `context:` holds only constraints an agent cannot
deduce from the code: languages, compliance rules, hard platform limits. No
architecture summaries, no file maps.
