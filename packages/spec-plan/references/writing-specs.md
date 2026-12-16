# Writing specs for spec-plan

Specs describe what someone outside the code can observe. They are the
contract a reviewer checks the implementation against.

## Rules

- **Observable behavior only.** No class, function, table or library names;
  no implementation steps. If the code could change without a user, client or
  downstream system noticing, it is not spec material.
- **One behavior per requirement.** Split requirements that say "and" about
  two different outcomes.
- **Scenarios for the main case, plus edge cases that behave differently.**
  Do not add scenarios that repeat the main case with other data.
- **Format.** `### Requirement: <name>`, normative text with SHALL or MUST,
  then `#### Scenario: <name>` (four hashes) with `- **WHEN**` and
  `- **THEN**` lines. Descriptions stay under 500 characters or
  `validate --strict` fails.
- **ADDED** for new behavior. **MODIFIED** copies the complete existing
  requirement (header, text, every scenario) and edits it; a partial copy
  drops content at archive. **REMOVED** carries `**Reason**` and
  `**Migration**`. **RENAMED** uses `FROM:` / `TO:`.
- **Durable capability names.** `session-timeout`, `invoice-export`; never
  `fix-123` or `refactor-login`. Run `openspec list --specs` first and reuse
  the existing path when the behavior belongs to it.
- **New capability** files start with `## Purpose` (one or two sentences,
  at least 50 characters).
- **No behavior change** (refactor, tooling, docs): set `skip_specs: true` in
  the change's `.openspec.yaml`. Never invent a requirement to pass
  validation.

## Languages

The project context in `openspec/config.yaml` declares the languages. The
defaults installed by this skill are: specs in English, `tracker.md` and
tracker comments in Spanish. Change them with `--specs-lang` and
`--tracker-lang` at install time or by editing `context:`.

## tracker.md

Pointer only: ticket key, link, phase number, whether it is the last phase.
No checklists, no status. The plan and its progress are written on the
ticket.
