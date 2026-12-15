# Changelog

All notable changes to this project are documented here. Versions follow semantic versioning.

## [1.0.0] - 2026-12-15

### Added
- `github-backbone` skill (Agent Skills format) with onboarding flow in `SKILL.md`.
- `scripts/backbone.py` (Python 3.9+, standard library): `doctor`, `plan`, `apply`, `scopes`,
  `identity`; tiers `full`, `essentials`, `tracking`, `custom`; write guard for dry runs;
  retries for transient gh errors.
- Identity step: commit display name only from `--name` (or a terminal prompt suggesting the
  GitHub login), never from the GitHub profile; email is the GitHub noreply address unless
  `--email` is given; `--repo-name` names a new repository.
- `scripts/check-deps.sh`: POSIX dependency check with brew/apt/dnf/winget/scoop hints.
- Templates: five issue forms + config, PR template with Evidence, CODEOWNERS, CONTRIBUTING,
  docs index, CI for Python/Node/Go/Rust/Java, Claude permissions, Codex rules and config,
  single-source workflow section.
- Remote setup: repo create, merge settings, labels, milestones, epics with sub-issues,
  Dependabot alerts (security/version updates opt-in), Projects v2 board with fields, items and
  Board view attempt, default-branch ruleset, baseline release.
- Packaging: Claude Code plugin + marketplace (`.claude-plugin/`), portable `plugin.json` and
  Codex marketplace (`.agents/plugins/marketplace.json`).
