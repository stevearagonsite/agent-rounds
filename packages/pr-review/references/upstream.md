# Upstream review plugins

Evaluated before writing this skill (2026-12): the public `code-review`
plugin in `anthropics/claude-plugins-official` (`plugins/code-review`,
Apache-2.0, commit `2495147df4e7bba2ecf3365c8ddd2a5e0e3bf7c5`).

Not used as an APM dependency, and nothing was copied from it:

- it reviews an open pull request on the hosting service and posts comments
  there; this skill reviews a local range before any pull request exists;
- it is a single slash command written for one harness (model names and
  tool names in the text); APM deploys commands only to some targets, while
  this skill must read the same on every target;
- it has no range pinning per round, no ledger, no caps, no round cap and no
  gates, which are the core of this skill.

Its sibling `pr-review-toolkit` ships review agents with similar themes
(silent failures, tests, simplification). Its agents are harness-specific
too, so the hunters here are written from scratch as plain instructions.

To use either plugin next to this skill, add it to the consumer's own
`apm.yml` pinned to a commit, for example:

```yaml
dependencies:
  apm:
    - git: https://github.com/anthropics/claude-plugins-official.git
      path: plugins/code-review
      ref: 2495147df4e7bba2ecf3365c8ddd2a5e0e3bf7c5
```

If text from either plugin is ever copied into this package, keep its
Apache-2.0 LICENSE and add a NOTICE file naming the source.
