# Agent targets

Which instruction files each coding agent reads, and what the skill writes for it.
The workflow text has one source, `templates/workflow-section.md.tmpl`, rendered as a
marker-delimited block into each file.

| Agent | Reads | Skill writes | Permissions |
|---|---|---|---|
| Claude Code | `CLAUDE.md`; reads `AGENTS.md` only when no `CLAUDE.md` exists (v2.1.277+) | block in `CLAUDE.md` (skipped if it already has `@AGENTS.md`) | `.claude/settings.json` or `settings.local.json`: allow routine gh/git/test commands, ask for merges, pushes to the default branch, force pushes |
| OpenAI Codex | `AGENTS.md` (root to cwd), `~/.codex/AGENTS.md` | block in `AGENTS.md` | `.codex/rules/github-backbone.rules` (`prefix_rule`, trusted projects only) + config snippet: `approval_policy = "on-request"`, `sandbox_mode = "workspace-write"`, `[sandbox_workspace_write] network_access = true` |
| GitHub Copilot | `AGENTS.md` (nearest wins), or `CLAUDE.md` / `GEMINI.md`, `.github/copilot-instructions.md` | block in `AGENTS.md` | Copilot settings (not written) |
| Cursor | `AGENTS.md` | block in `AGENTS.md` | Cursor settings (not written) |
| Gemini CLI | `GEMINI.md` by default (configurable) | block in `GEMINI.md` when `gemini` is selected | - |
| Others (Zed, Jules, Aider, opencode, Windsurf, ...) | `AGENTS.md` per agents.md | block in `AGENTS.md` | - |

## Installing this skill per agent

| Agent | Skill folder location | Invoke |
|---|---|---|
| Claude Code | `.claude/skills/github-backbone/` or `~/.claude/skills/github-backbone/`, or as a plugin | `/github-backbone` (plugin: `/github-backbone:github-backbone`) or ask in words |
| Codex | `.agents/skills/github-backbone/` or `~/.agents/skills/github-backbone/` (Codex does not scan `.claude/skills`) | `$github-backbone`, `/skills`, or ask in words |
| Gemini CLI | `.gemini/skills/` or `.agents/skills/` (workspace), `~/.gemini/skills/` or `~/.agents/skills/` | `gemini skills install <repo-url> --path skills/github-backbone`; activates by description |
| GitHub Copilot | `.github/skills/`, `.claude/skills/` or `.agents/skills/`; personal `~/.copilot/skills/` or `~/.agents/skills/` | by description |
| Cursor | `.agents/skills/`, `.cursor/skills/` (also reads `.claude/skills/`, `.codex/skills/`) | `/github-backbone` or by description |

Sources: https://code.claude.com/docs/en/skills, https://code.claude.com/docs/en/memory,
https://learn.chatgpt.com/docs/build-skills, https://learn.chatgpt.com/docs/agent-configuration/agents-md,
https://learn.chatgpt.com/docs/agent-configuration/rules, https://geminicli.com/docs/cli/skills/,
https://docs.github.com/en/copilot/how-tos/copilot-on-github/customize-copilot/customize-cloud-agent/add-skills,
https://docs.github.com/en/copilot/how-tos/configure-custom-instructions/add-repository-instructions,
https://cursor.com/docs/skills, https://agents.md/
