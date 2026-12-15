# PLAN: github-backbone skill

One skill that sets up a GitHub engineering workflow (labels, issue forms, CI, project
board, rulesets, agent instructions) in any repository using the `gh` CLI. The agent
follows `SKILL.md`; one Python script (standard library, Python 3.9+) does the
mechanical work and never changes anything unless `--apply` is passed.

## Layout

```
gh-backbone-skill/                    repo root = Claude marketplace root = plugin root
  .claude-plugin/plugin.json          Claude Code plugin manifest (name: github-backbone)
  .claude-plugin/marketplace.json     Claude Code marketplace, plugin source "./"
  plugin.json                         portable Agent Plugins manifest (Codex reads this)
  .agents/plugins/marketplace.json    Codex marketplace, source {local, "./"}
  skills/github-backbone/             THE SKILL (copy this folder to install standalone)
    SKILL.md                          agent instructions (onboarding flow)
    scripts/backbone.py               doctor | plan | apply | scopes | identity
    scripts/check-deps.sh             POSIX sh: git/gh/python3 check + install hints
    templates/                        issue forms, PR template, CI per language, docs,
                                      workflow-section.md.tmpl (single source of truth)
    references/                       defaults config, merge/authorship notes, API notes
  README.md  LICENSE  CHANGELOG.md  PLAN.md
```

## Setup tiers (components)

| Component | full | essentials | tracking |
|---|---|---|---|
| git init, repo create (if no remote), repo settings | x | | |
| labels | x | x | x |
| milestones, epics + sub-issues, project board | x | | x |
| issue forms, PR template, CODEOWNERS, CI, CONTRIBUTING | x | x | |
| docs/ index, dependabot.yml (opt-in), baseline release, rulesets | x | | |
| Dependabot security alerts | x | x | |
| agent files (AGENTS.md, CLAUDE.md, .claude/settings.json, Codex rules) | x | x | |

`custom` = any list via `--components`.

## Onboarding flow (what SKILL.md tells the agent to do)

1. `check-deps.sh` -> missing tools get per-OS install commands (brew/apt/dnf/winget/scoop); never install silently.
2. `backbone.py doctor` -> git repo? remote? gh auth (all accounts, scopes)? existing
   labels, milestones, templates, workflows, CODEOWNERS, project, dependabot, docs, agents.
3. Ask the user: tier, visibility, account, owner, optional extras.
4. `backbone.py scopes --tier X` -> exact `gh auth refresh -h github.com -s ...` for the user to run.
5. `backbone.py plan --tier X` -> "will create / will update / will skip / manual" list.
6. User confirms -> `backbone.py apply --tier X --apply` (one more confirmation if run in a terminal).
7. Agent commits generated files on a branch and opens a PR, following the generated workflow.

## Idempotency

- Every component first reads the current state and plans only the missing parts.
- Files are never overwritten. Markdown instruction files get a marker block
  (`<!-- github-backbone:start --> ... end -->`) that is appended or replaced in place.
  `.claude/settings.json` is merged as JSON (union of rules).
- Remote objects match by name/title (labels, milestones, issues, project, fields, ruleset, tag).
- Without a remote or auth, remote parts report "needs remote" or "needs auth" and
  never fail. Dry runs only issue GET requests; a write guard refuses mutating calls.
- Transient gh errors (connection reset, EOF, 502/503, timeouts) are retried 3 times.

## Files generated per agent (one source: `templates/workflow-section.md.tmpl`)

- Generic (Codex, Cursor, Copilot, Gemini, Zed, Jules, ...): `AGENTS.md` block.
- Claude Code: `CLAUDE.md` block (Claude reads AGENTS.md only when there is no CLAUDE.md)
  + `.claude/settings.json` (or `settings.local.json`) allow/ask rules.
- Codex: AGENTS.md block + `.codex/rules/github-backbone.rules` (prefix rules) + printed
  `config.toml` snippet (written to `.codex/config.toml` only if absent and requested).
- Gemini CLI: `GEMINI.md` block when selected.

## Marketplace packaging

- Claude Code: `/plugin marketplace add <owner>/gh-backbone-skill` then
  `/plugin install github-backbone@github-backbone`; skill runs as `/github-backbone:github-backbone`.
  Validated with `claude plugin validate`.
- Codex: `codex plugin marketplace add <owner>/gh-backbone-skill` (reads
  `.agents/plugins/marketplace.json`); install from the app's Plugins Directory; or copy
  the skill to `.agents/skills/` / `~/.agents/skills/`; invoke with `$github-backbone`.
- Gemini CLI: `gemini skills install <git-url> --path skills/github-backbone`.
- Copilot / Cursor: copy to `.agents/skills/`, `.github/skills/` or `.claude/skills/`.

## Known limits (reported, not hidden)

Rulesets/protected branches on private repos need a paid plan -> skip with a message.
Board view creation uses a new REST endpoint; on failure the user switches layout in the UI.
Codex accepting a plugin `path: "./"` is not confirmed in docs.
