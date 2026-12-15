# GitHub API notes

Facts the scripts rely on, with sources. Checked December 2026 against gh 2.103.

## Token scopes (classic OAuth token used by gh)

| Need | Scope | Why |
|---|---|---|
| Any repo work (labels, issues, milestones, settings, releases, rulesets, alerts) | `repo` | gh's default login already has `repo`, `read:org`, `gist` |
| Pushing files under `.github/workflows/` over HTTPS | `workflow` | GitHub refuses workflow-file pushes without it |
| Projects (v2) | `project` (`read:project` for read-only) | `gh project` docs: minimum scope is `project` |
| Org-owned projects | `read:org` | Org lookups |
| Not needed | `admin:repo_hook`, `delete_repo` | No webhooks are created, nothing is deleted |

Add scopes yourself (interactive): `gh auth refresh -h github.com -s project,workflow`.
`gh auth refresh` acts on the **active** account; switch first with `gh auth switch -h github.com -u <login>`.
`gh auth status --json hosts` lists every account with its scopes.
Source: https://cli.github.com/manual/gh_project, `gh auth refresh --help`.

## Sub-issues

- `POST /repos/{owner}/{repo}/issues/{number}/sub_issues` with body `sub_issue_id` = the child's
  numeric **id** (from `GET /repos/{owner}/{repo}/issues/{n}` -> `.id`), not its number.
  Send it typed: `gh api -X POST ... -F sub_issue_id=123` (`-f` would send a string).
- List: `GET .../issues/{number}/sub_issues`; parent: `GET .../issues/{number}/parent`.
- Newer gh also has `gh issue create --parent N` and `gh issue edit N --add-sub-issue M`;
  the scripts use the REST call so older gh versions work too.
Source: https://docs.github.com/en/rest/issues/sub-issues

## Dependabot: three different things

| Feature | What it does | API / file |
|---|---|---|
| Alerts (+ dependency graph) | Notifies about vulnerable dependencies. No PRs. | `GET/PUT/DELETE /repos/{o}/{r}/vulnerability-alerts` (204 enabled, 404 disabled; admin needed) |
| Security updates | Opens PRs that bump vulnerable dependencies | `GET/PUT/DELETE /repos/{o}/{r}/automated-security-fixes` |
| Version updates | Opens PRs for all outdated dependencies on a schedule | `.github/dependabot.yml` |

The skill enables alerts by default. Security and version updates are opt-in because their PRs
are authored by `dependabot[bot]`, which breaks a single-author history.
Note: for a non-admin, `vulnerability-alerts` also answers 404, so the scripts check
`permissions.admin` first. Source: https://docs.github.com/en/rest/repos/repos

## Rulesets and plans

- Create: `POST /repos/{o}/{r}/rulesets` with `name`, `enforcement` (`active`), `target`
  (`branch`), `conditions.ref_name.include: ["~DEFAULT_BRANCH"]`, `rules` such as `deletion`,
  `non_fast_forward`, `required_linear_history`, `pull_request` (needs its five parameters).
  Source: https://docs.github.com/en/rest/repos/rules
- GitHub's plans page lists protected branches for private repositories only under Pro and
  Team (https://docs.github.com/en/get-started/learning-about-github/githubs-plans). The
  scripts skip rulesets for a private repo when the owner's plan is visibly `free`, and treat a
  403/422 at creation as "skipped: plan or permissions". `GET /user` shows `plan` only with
  extra scopes, so the plan is often unknown; the script then tries and reports.

## Projects (v2)

- New projects already have a single-select **Status** field (Todo / In Progress / Done);
  the scripts add Priority, Step and Team only if missing.
- Board views: GitHub now documents `POST /users/{user_id}/projectsV2/{number}/views` (numeric
  user id) and `POST /orgs/{org}/projectsV2/{number}/views`, body `name`, `layout`
  (`table|board|roadmap`), API version header `2026-03-10`
  (https://docs.github.com/en/rest/projects/views). Earlier there was no API and the layout had to
  be switched in the UI. The script tries the endpoint and falls back to telling the user:
  project, view menu, Layout, Board. Not tested against a live project by this skill's author.
- Existing views can be read with GraphQL: `projectV2(number){views{nodes{name layout}}}`,
  layout values such as `TABLE_LAYOUT`, `BOARD_LAYOUT`.

## Transient errors

gh GraphQL calls (projects) sometimes fail with `connection reset by peer`, `EOF` or 502/503.
The scripts retry every gh call up to 3 times (1s, 2s, 4s), except issue creation, which is not
retried because a retry could open a duplicate issue; re-running the skill finds it by title.
