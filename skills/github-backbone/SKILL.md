---
name: github-backbone
description: Set up or audit a complete GitHub engineering workflow in any repository with the gh CLI - labels (P0-P3, type, team, epic), milestones, epics with sub-issues, issue forms, PR template with an evidence section, CODEOWNERS, language-aware CI, Dependabot alerts, CONTRIBUTING, docs index, Projects v2 board, rulesets, a baseline release, and agent instruction files (AGENTS.md, CLAUDE.md, Claude Code and Codex permissions). Use when the user wants to set up GitHub for a project, onboard a repo to issues/PRs/CI/project boards, check what is missing (doctor), or make coding agents follow an issue -> branch -> PR -> CI -> review -> merge workflow. Works on a new folder, a local repo without a remote, or a mature GitHub repo; never overwrites existing files or labels.
license: MIT
compatibility: Needs git, GitHub CLI (gh) and python3 3.9+ (standard library only), plus network access to github.com. Works in Claude Code, OpenAI Codex, Gemini CLI, GitHub Copilot, Cursor and other Agent Skills clients.
metadata:
  author: ragnarlothbrok53
  version: "1.0.0"
---

# GitHub backbone

Set up the GitHub side of a project so people and coding agents work through issues,
branches, pull requests, CI and reviews. Everything is idempotent: run it again at any
time and it only fills gaps.

`<skill-dir>` in the commands below is the absolute path of the folder that contains this
SKILL.md. In Claude Code it is `${CLAUDE_SKILL_DIR}`; in other agents use the folder this file
was loaded from. Replace it literally in every command (shell variables do not persist between
commands). `<project>` is the user's repository folder. The scripts never change anything
unless the command is `apply` or `identity` **and** the user has confirmed.

## Hard rules

- Show the plan and get an explicit "yes" from the user before running `apply --yes` or `identity --yes`.
- Never run `gh auth login`, `gh auth refresh` or `gh auth switch` yourself. Give the user the
  exact command (the scripts print it) and wait for them to run it.
- Never choose the commit display name yourself and never copy it from the GitHub profile. Ask
  the user which name to use for commits (suggest their GitHub login as a neutral default) and
  pass exactly what they answer with `--name "<display name>"`.
- Never install software silently. `check-deps.sh` prints the install command; the user runs it.
- Never overwrite user files. The scripts only create missing files, append a marked block
  (`<!-- github-backbone:start -->` ... `end -->`) to instruction files, and merge JSON settings.
- Report what the scripts printed. If something failed or was skipped, say so.

## Step 1: check tools

```bash
sh "<skill-dir>/scripts/check-deps.sh"
```

If anything is MISSING, show the printed install command and stop until the user has installed it.
If gh is not logged in, ask the user to run `gh auth login -h github.com`.

## Step 2: detect the current state

```bash
python3 "<skill-dir>/scripts/backbone.py" doctor --path <project>
```

Summarise for the user: git repo or not, remote, gh accounts and scopes, which account will be
used, languages, detected agents, and the component table (OK / PARTIAL / MISSING / MANUAL / BLOCKED).
Add `--json` if you want to parse it.

## Step 3: ask the user (one short message)

1. **Tier**
   - `full`: repo (created if there is no remote), settings, labels, milestones, epics, issue
     forms, PR template, CODEOWNERS, CI, CONTRIBUTING, docs index, Dependabot alerts, project
     board, ruleset, baseline release, agent files.
   - `essentials`: labels, issue forms, PR template, CODEOWNERS, CI, CONTRIBUTING, Dependabot alerts, agent files.
   - `tracking`: labels, milestones, epics/issues, project board. No files are written.
   - `custom`: any of `git, identity, forms, pr-template, codeowners, ci, contributing, docs,
     dependabot, agents, commit, repo, settings, labels, milestones, alerts, security-updates,
     epics, project, rulesets, release` via `--tier custom --components a,b,c`.
2. **Account** if several gh accounts exist (`--account <login>`), and **owner/name/visibility**
   for a new repo (`--owner`, `--repo-name`, `--visibility private|public`, default private).
3. **Git author**: offer a repo-local author (`--identity`). Ask: "Which display name should
   your commits show? (suggestion: `<your-login>`)" and accept any name they type. Pass it as
   `--name "<display name>"`. The email is the GitHub noreply address
   (`<id>+<your-login>@users.noreply.github.com`) unless the user gives another with `--email`.
   Without `--name` the identity step stops and asks; it never guesses. An author is needed for
   the initial commit when no global git identity exists.
4. **Merge style** (`--merge`):
   - `squash` (default): `gh pr merge --squash --delete-branch`.
   - `ff`: single-author history. See "Merging and authorship" below.
5. **Agents** to configure (`--agents generic,claude,codex,gemini`; default: detected).
   Claude permissions go to `.claude/settings.json` (shared) or `--claude-settings local`.
   Codex: `.codex/rules/github-backbone.rules` and a config snippet (`--codex-config` writes
   `.codex/config.toml` if absent).
6. **Extras** (optional): `--with dependabot` (version-update PRs; warn: bot-authored PRs break a
   single-author history), `--with security-updates` (same warning), `--discussions`,
   `--topic X`, `--remove-default-labels` (deletes only unused GitHub default labels),
   `--update-labels`, `--require-pr` (ruleset requires PRs; admins bypass), `--baseline-tag vX`.
7. **Epics**: if the user has a roadmap, write it as JSON like `templates/epics.example.json`
   (epic title, body, labels, milestone, tasks) to a temp file and pass `--epics <file>`.
   Labels, milestones and project fields can be overridden with `--config <file>`
   (same keys as `templates/backbone.config.json`).

## Step 4: token scopes

```bash
python3 "<skill-dir>/scripts/backbone.py" scopes --path <project> --tier <tier> [--account <login>]
```

If scopes are missing, give the user the printed `gh auth refresh -h github.com -s ...` line
(and the `gh auth switch` line if the account is not the active one). Wait until they confirm.

## Step 5: show the plan

```bash
python3 "<skill-dir>/scripts/backbone.py" plan --path <project> --tier <tier> [options]
```

Show the user the create / update / skip / manual / blocked lines (group long label lists) and
the notes printed under the plan. Explain every `blocked` line and what would unblock it.

## Step 6: apply after a clear yes

```bash
python3 "<skill-dir>/scripts/backbone.py" apply --path <project> --tier <tier> [same options] --yes
```

Without `--yes` the script asks on a terminal and refuses otherwise. Relay the `done` and
`FAILED` lines. If a step failed, fix the cause and run the same command again: finished
steps are skipped. gh calls that hit transient network errors (connection reset, EOF, 502/503)
are already retried three times.

## Step 7: commit the generated files

- Brand-new repo (no commits yet): the `commit` step made the initial commit containing only the
  generated files, and `repo` pushed it.
- Existing repo: follow the workflow the skill just installed. Create `chore/github-backbone`,
  add only the files listed in the plan, commit, push, `gh pr create --fill`, wait for CI, then
  merge with the chosen merge style after the user says so.
- `tracking` tier writes no files, so there is nothing to commit.

## Step 8: verify and hand over

Run `doctor` again and show the table. Then tell the user about manual follow-ups that the
plan listed, typically:
- Project board view: the script tries GitHub's REST view endpoint; if it printed a manual step,
  open the project, choose the view menu, Layout, Board.
- Ruleset skipped on a private repo: rulesets and branch protection need GitHub Pro/Team there.
- Codex: the config snippet goes into `~/.codex/config.toml` or a trusted project's `.codex/config.toml`.
- Pushing as a non-active account: `gh auth switch -h github.com -u <login>` first.

## Merging and authorship

GitHub's squash and rebase merges create new commits whose author or committer identity comes
from the account that presses merge and its GitHub email settings. To keep a single author:
rebase the branch onto `origin/<default>`, squash it locally to one commit, push with
`--force-with-lease`, wait for green CI, then fast-forward the default branch with
`git push origin <branch>:<default>`. GitHub marks the PR as merged because its head commit is
now on the default branch. A ruleset that requires pull requests blocks that push unless the
pusher is a bypass actor (`--require-pr` adds the repository admin role as bypass). Details and
pitfalls: [references/merge-and-authorship.md](references/merge-and-authorship.md).

## More detail

- [references/github-api-notes.md](references/github-api-notes.md): scopes, sub-issue ids, Dependabot
  alerts vs security updates vs version updates, rulesets and plans, project views, retries.
- [references/agent-targets.md](references/agent-targets.md): which files each agent reads and how the
  skill is installed in each.
- `templates/`: every generated file, editable. `templates/workflow-section.md.tmpl` is the single
  source for the workflow text in AGENTS.md, CLAUDE.md, GEMINI.md and CONTRIBUTING.md.
