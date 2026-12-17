# GitHub Backbone

A cross-agent skill that sets up a complete GitHub engineering workflow in any repository
with the `gh` CLI, and checks it later. It works on a brand-new folder, a local repo without
a remote, or a mature GitHub repo in the middle of a project. It never overwrites your files
or labels: it shows a plan (create / update / skip / manual / blocked), asks, then fills only
the gaps. Re-run it any time.

Licence: MIT (see [LICENSE](LICENSE)).

## What it sets up

| Tier | Components |
|---|---|
| `full` | repo (if no remote), merge settings, labels, milestones, epics with sub-issues, issue forms, PR template with Evidence, CODEOWNERS, CI, CONTRIBUTING, docs index, Dependabot alerts, Projects v2 board (Status/Priority/Step/Team, issues added, Board view), default-branch ruleset, baseline release, agent files |
| `essentials` | labels, issue forms, PR template, CODEOWNERS, CI, CONTRIBUTING, Dependabot alerts, agent files |
| `tracking` | labels, milestones, epics/issues, project board (no files written) |
| `custom` | any components you list |

Agent files: one workflow text (issue -> branch -> PR -> CI -> review -> merge, plus evidence
rules) rendered into `AGENTS.md`, `CLAUDE.md`, `GEMINI.md` and `CONTRIBUTING.md`; Claude Code
permission rules in `.claude/settings.json`; Codex command rules in `.codex/rules/` and a
`config.toml` snippet.

CI is language-aware (Python, Node with npm/pnpm/yarn, Go, Rust, Java) and uses
`actions/checkout@v7`, `actions/setup-python@v7`, `actions/setup-node@v7`, `actions/setup-go@v7`,
`actions/setup-java@v6`, `dtolnay/rust-toolchain@stable`.

## What it looks like

![Issues list with priority, team and type labels and step milestones](docs/images/issues.png)

![Issues, pull requests, project roadmap and workflow runs](docs/images/overview-1.png)

![Issues, pull requests, project roadmap and workflow runs](docs/images/overview-2.png)

## Requirements

`git`, GitHub CLI `gh` (logged in), `python3` 3.9+ (standard library only). No `jq`.
Check with `sh skills/github-backbone/scripts/check-deps.sh`; it prints install commands for
brew, apt, dnf, winget and scoop and installs nothing.

## Install

The skill is the folder `skills/github-backbone/` (`SKILL.md`, `scripts/`, `templates/`,
`references/`). Copy or symlink it, or install the repo as a plugin.

The repository is `ragnarlothbrok53/gh-backbone-skill`. Every command below also accepts a local
path to a clone instead.

To copy the skill folder for a manual install:

```bash
git clone https://github.com/ragnarlothbrok53/gh-backbone-skill.git
```

### Claude Code

As a plugin from this marketplace:

```bash
claude plugin marketplace add ragnarlothbrok53/gh-backbone-skill
# or, inside a session: /plugin marketplace add ragnarlothbrok53/gh-backbone-skill
claude plugin install github-backbone@gh-backbone-skill
```

Invoke with `/github-backbone:github-backbone` or ask, for example "set up GitHub for this repo".

As a plain skill: copy `skills/github-backbone` to `~/.claude/skills/github-backbone`
(all projects) or `<project>/.claude/skills/github-backbone` (one project). Invoke with
`/github-backbone`.

### OpenAI Codex

Copy `skills/github-backbone` to `~/.agents/skills/github-backbone` (all projects) or
`<project>/.agents/skills/github-backbone`. Codex does not read `~/.codex/skills` or
`.claude/skills`. Invoke with `$github-backbone`, pick it from `/skills`, or ask in words.

As a plugin: `codex plugin marketplace add ragnarlothbrok53/gh-backbone-skill` registers
`.agents/plugins/marketplace.json`;
install `github-backbone` from the Plugins Directory in the app.

### Gemini CLI

```bash
gemini skills install https://github.com/ragnarlothbrok53/gh-backbone-skill --path skills/github-backbone
```

or copy the folder to `.gemini/skills/` / `.agents/skills/` (workspace) or `~/.gemini/skills/`.

### GitHub Copilot, Cursor and others

Copy the folder to `<project>/.agents/skills/github-backbone` (read by Copilot, Cursor, Codex and
Gemini CLI), `.github/skills/` (Copilot) or `.cursor/skills/` (Cursor). Agents without skill
support still follow the generated `AGENTS.md`.

## Use without an agent

```bash
S=skills/github-backbone/scripts
python3 $S/backbone.py doctor --path ~/code/myproject             # what is there, what is missing
python3 $S/backbone.py scopes --path ~/code/myproject --tier full # gh auth refresh command if needed
python3 $S/backbone.py plan   --path ~/code/myproject --tier full --identity --name "<display name>"
python3 $S/backbone.py apply  --path ~/code/myproject --tier full --identity --name "<display name>"   # asks y/N
```

`--identity` sets a repo-local git author: the display name is whatever you pass with `--name`
(on a terminal it asks, suggesting your GitHub login; it never copies your profile name), and the
email is your GitHub noreply address (`<id>+<your-login>@users.noreply.github.com`) unless you pass
`--email`. Without `--name` an agent run stops and asks.

Useful options: `--account <your-login>`, `--owner`, `--repo-name`, `--visibility public`,
`--merge ff` (single-author fast-forward merges), `--agents generic,claude,codex,gemini`,
`--claude-settings local`, `--codex-config`, `--with dependabot,security-updates`,
`--remove-default-labels`, `--update-labels`, `--require-pr`, `--discussions`, `--topic X`,
`--epics epics.json`, `--config config.json`. Run `backbone.py --help` for all.

## Safety

- `doctor`, `plan` and `scopes` only read. `apply` and `identity` change things only after a
  confirmation (terminal prompt or `--yes`); a write guard refuses any write in dry-run mode.
- The skill never runs `gh auth login/refresh/switch` and never installs software; it prints
  the commands for you.
- Existing files are kept. Instruction files get a marked block that is replaced in place on
  re-runs; `.claude/settings.json` is merged; labels with other colours are left alone unless
  `--update-labels`; GitHub default labels are removed only with `--remove-default-labels` and
  only when unused.

## Known limits

- Rulesets and branch protection on private repositories need GitHub Pro, Team or Enterprise.
  The skill reports and skips.
- Project Board views use GitHub's new REST endpoint; if it is refused, switch the view layout
  to Board in the web UI.
- Codex plugin installation happens in the Codex app; the `path: "./"` marketplace entry is not
  yet confirmed by Codex docs (copying the skill folder always works).

See [PLAN.md](PLAN.md) for the design and [CHANGELOG.md](CHANGELOG.md) for versions.
