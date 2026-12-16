# Optional hooks

Nothing in this skill needs hooks. Where a harness supports them, two are
useful; add them yourself in that harness's hook configuration (APM does
not install them from this package).

1. **Session start → resume.** Run
   `python3 <skills-dir>/ticket-rounds/scripts/journal.py resume`
   so the agent sees unfinished tickets before doing anything else.
2. **Before a push → stamp check.** Run
   `python3 <skills-dir>/ticket-rounds/scripts/quality_stamp.py verify --require tests --require openspec`
   and block the push when it exits non-zero.

Harnesses without hooks: the SKILL.md steps already run both commands at
the right moments.
