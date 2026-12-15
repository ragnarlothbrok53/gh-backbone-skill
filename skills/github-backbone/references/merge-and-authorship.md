# Merging and authorship

Notes learned in practice. Read when the user cares who appears as author on the default branch.

## What GitHub does on merge

- **Merge button, squash or rebase**: GitHub writes new commits. Their author/committer
  identity comes from the account that presses merge and its GitHub email settings, not from
  the contributor's local `git config`. A history that should show one author ends up with
  two identities (or a different email for the same person).
- **Merge commit**: adds a merge commit made by the merging account.
- **Bots**: Dependabot version updates and security updates open PRs authored by
  `dependabot[bot]`. Merging them adds that author. Dependabot *alerts* alone create no PRs.

## Single-author fast-forward merge

Precondition: the PR branch is one commit, already rebased on the current default branch, and
CI passed on that exact commit.

```bash
git fetch origin
git switch <branch>
git rebase origin/main                      # bring it up to date
git reset --soft origin/main && git commit  # squash to one commit locally (agents: no rebase -i)
git push --force-with-lease origin <branch> # update the PR; wait for CI to go green
git push origin <branch>:main               # fast-forward main to the PR's commit
```

GitHub marks the PR as merged because its head commit is now on `main`. With
`delete_branch_on_merge` set, GitHub deletes the remote branch; delete the local one with
`git branch -d <branch>`.

If `git push origin <branch>:main` is rejected as non-fast-forward, `main` moved: rebase again,
re-run CI, then push again. Never add `--force` for `main`.

## Interaction with rulesets

- `non_fast_forward` (no force push) and `required_linear_history` are compatible with this flow.
- A `pull_request` rule blocks direct pushes to the default branch, including this fast-forward,
  unless the pusher is a bypass actor. `--require-pr` adds the repository admin role
  (`actor_type: RepositoryRole`, `actor_id: 5` as used in GitHub's examples) as bypass.
- A `required_status_checks` rule needs passing checks on the pushed commit; the PR's CI run
  on the same SHA normally satisfies it.

## Repo settings the skill applies

`allow_squash_merge=true` (PR title + description as the message), `allow_merge_commit=false`,
`allow_rebase_merge=false`, `delete_branch_on_merge=true`. The squash button stays available
for contributors who do not need a single-author history.
