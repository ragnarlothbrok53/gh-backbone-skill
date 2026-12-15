"""Build the plan. One function per component; each returns a list of Actions.
Planning only reads. Each Action's `do` callable makes the change at apply time."""
import json
import os

from . import common
from .common import Action, gh, git, read, template, upsert_block, write

# Apply order. 'repo' must come before the remote components.
ORDER = ["git", "identity", "forms", "pr-template", "codeowners", "ci", "contributing", "docs", "dependabot",
         "agents", "commit", "repo", "settings", "labels", "milestones", "alerts", "security-updates",
         "epics", "project", "rulesets", "release"]

TIERS = {
    "full": ["git", "forms", "pr-template", "codeowners", "ci", "contributing", "docs", "agents", "commit",
             "repo", "settings", "labels", "milestones", "alerts", "epics", "project", "rulesets", "release"],
    "essentials": ["forms", "pr-template", "codeowners", "ci", "contributing", "agents", "labels", "alerts"],
    "tracking": ["labels", "milestones", "epics", "project"],
}

REMOTE = {"repo", "settings", "labels", "milestones", "alerts", "security-updates", "epics", "project",
          "rulesets", "release"}
FORMS = ["bug.yml", "task.yml", "experiment.yml", "data-source.yml", "feature.yml", "config.yml"]
BOARD_VIEW_API = "2026-03-10"


class Options:
    """Choices from the command line, with defaults."""

    def __init__(self, **kw):
        self.merge = kw.get("merge") or "squash"            # squash | ff
        self.agents = kw.get("agents")                      # list or None (= detected)
        self.claude_settings = kw.get("claude_settings") or "shared"  # shared | local
        self.codex_config = bool(kw.get("codex_config"))
        self.update_labels = bool(kw.get("update_labels"))
        self.remove_default_labels = bool(kw.get("remove_default_labels"))
        self.require_pr = bool(kw.get("require_pr"))
        self.discussions = kw.get("discussions")
        self.topics = kw.get("topics") or []
        self.baseline_tag = kw.get("baseline_tag")
        self.description = kw.get("description") or ""
        self.identity_login = kw.get("identity_login")      # login for the repo-local git author
        self.commit_name = kw.get("commit_name")            # display name for commits: only from the user
        self.commit_email = kw.get("commit_email")          # default: the GitHub noreply address


class Planner:
    def __init__(self, ctx, opts):
        self.ctx = ctx
        self.opts = opts
        self.cfg = ctx.config
        self.ls = ctx.local_state()
        self.notes = []          # text printed after the plan
        self.generated = []      # files written this run (staged by the 'commit' step)
        self.created_issues = []  # issue URLs created this run (added to the project)
        self.components = []
        self.commit_planned = False  # set when the 'commit' step will create the first commit

    # ---------- shared values ----------

    def values(self):
        ctx = self.ctx
        tests = [l["test"] for l in ctx.languages]
        return {
            "REPO": ctx.full_name,
            "NAME": ctx.name,
            "OWNER": ctx.login or ctx.owner or "OWNER",
            "DEFAULT_BRANCH": ctx.default_branch,
            "TEST_CMD": " && ".join(tests) if tests else "the project's test command",
            "MERGE_TEXT": self.merge_text(),
        }

    def merge_text(self):
        b = self.ctx.default_branch
        if self.opts.merge == "ff":
            return ("Single-author history (fast-forward). Make the branch one commit on top of "
                    "`origin/{b}` (`git fetch origin && git rebase origin/{b}`, then "
                    "`git reset --soft origin/{b} && git commit` to squash locally), "
                    "`git push --force-with-lease origin <branch>`, wait for green CI, and after approval run "
                    "`git push origin <branch>:{b}`. GitHub then marks the PR merged. Do not use the merge "
                    "button: GitHub's squash and rebase merges re-create commits stamped with the merging "
                    "account's name and email.").format(b=b)
        return ("After approval and green CI: `gh pr merge <number> --squash --delete-branch` "
                "(one commit per PR on `{b}`). GitHub creates the squash commit, so its author and "
                "committer come from the merging account's GitHub settings.").format(b=b)

    def workflow_block(self):
        return template("workflow-section.md.tmpl", self.values())

    def write_file(self, rel, text):
        def do():
            write(self.ctx.local(rel), text)
            self.generated.append(rel)
            return "wrote " + rel
        return do

    def remote_block(self, component):
        """Return a blocked Action list if remote work is impossible, else None."""
        reason = self.ctx.remote_blocker()
        if reason:
            return [Action(component, "blocked", reason)]
        return None

    # ---------- local components ----------

    def plan_git(self):
        ctx = self.ctx
        if ctx.is_repo:
            return [Action("git", "skip", "git repository", "branch " + (ctx.branch or "?"))]
        if ctx.inside_other_repo:
            return [Action("git", "blocked", "folder is inside another git repository; run from its root")]
        if not ctx.has_git:
            return [Action("git", "blocked", "git is not installed (run scripts/check-deps.sh)")]

        def do():
            os.makedirs(ctx.path, exist_ok=True)
            code, _, err = git(["init", "-b", "main"], ctx.path, write=True)
            if code:
                raise RuntimeError(err)
            ctx.is_repo, ctx.branch = True, "main"
            return "initialised git repository (main)"
        return [Action("git", "create", "git init -b main", ctx.path, do)]

    def plan_forms(self):
        existing = self.ls["issue_templates"]
        out = []
        for name in FORMS:
            rel = ".github/ISSUE_TEMPLATE/" + name
            stem = name.split(".")[0].split("-")[0]
            similar = [f for f in existing if f != name and stem in f.lower()]
            if name in existing or (name == "config.yml" and "config.yaml" in existing):
                out.append(Action("forms", "skip", rel, "exists"))
            elif similar and name != "config.yml":
                out.append(Action("forms", "skip", rel, "similar template exists: " + ", ".join(similar)))
            else:
                out.append(Action("forms", "create", rel, "", self.write_file(rel, template("issue-forms/" + name))))
        return out

    def plan_pr_template(self):
        if self.ls["pr_template"]:
            return [Action("pr-template", "skip", self.ls["pr_template"], "exists")]
        rel = ".github/pull_request_template.md"
        return [Action("pr-template", "create", rel, "with Evidence section",
                       self.write_file(rel, template("pull_request_template.md")))]

    def plan_codeowners(self):
        if self.ls["codeowners"]:
            return [Action("codeowners", "skip", self.ls["codeowners"], "exists")]
        if not self.ctx.login:
            return [Action("codeowners", "blocked", ".github/CODEOWNERS", "needs a GitHub login (gh auth login)")]
        rel = ".github/CODEOWNERS"
        detail = "* @" + self.ctx.login + (" (edit to use a team for org repos)" if self.ctx.owner_is_org else "")
        return [Action("codeowners", "create", rel, detail, self.write_file(rel, template("codeowners.tmpl", self.values())))]

    def plan_ci(self):
        ctx = self.ctx
        if self.ls["workflows"]:
            return [Action("ci", "skip", ".github/workflows/", "existing workflows kept: " + ", ".join(self.ls["workflows"]))]
        if not ctx.languages:
            return [Action("ci", "manual", "CI workflow", "no Python/Node/Go/Rust/Java project files found; re-run after adding code")]
        out = []
        single = len(ctx.languages) == 1
        for lang in ctx.languages:
            rel = ".github/workflows/" + ("ci.yml" if single else "ci-" + lang["lang"] + ".yml")
            if lang.get("missing_tests"):
                out.append(Action("ci", "manual", rel, lang["missing_tests"] + "; add one, then re-run (CI would fail)"))
                continue
            vals = dict(self.values())
            vals["INSTALL"] = lang["install"].replace(" && ", "\n          ")
            vals["TEST"] = lang.get("ci_test", lang["test"])
            text = template("workflows/" + lang["lang"] + ".yml", vals)
            out.append(Action("ci", "create", rel, lang["lang"] + ": " + lang["test"], self.write_file(rel, text)))
        return out

    def plan_contributing(self):
        rel = self.ls["contributing"] or "CONTRIBUTING.md"
        existing = read(self.ctx.local(rel))
        if existing is None:
            text = template("contributing.md.tmpl", dict(self.values(), WORKFLOW=self.workflow_block().strip()))
            return [Action("contributing", "create", rel, "", self.write_file(rel, text))]
        verb, text = upsert_block(existing, self.workflow_block())
        detail = "workflow block up to date" if verb == "skip" else "add/refresh workflow block, rest kept"
        return [Action("contributing", verb, rel, detail, self.write_file(rel, text) if verb != "skip" else None)]

    def plan_docs(self):
        if self.ls["docs_index"]:
            return [Action("docs", "skip", self.ls["docs_index"], "exists")]
        rel = "docs/README.md"
        return [Action("docs", "create", rel, "docs index", self.write_file(rel, template("docs/README.md.tmpl", self.values())))]

    def plan_dependabot(self):
        if self.ls["dependabot"]:
            return [Action("dependabot", "skip", self.ls["dependabot"], "exists")]
        ecosystems = [l["ecosystem"] for l in self.ctx.languages] + ["github-actions"]
        lines = ["# Dependabot version updates. Note: its pull requests are authored by dependabot[bot],",
                 "# so merging them adds a second author to the history.", "version: 2", "updates:"]
        for eco in dict.fromkeys(ecosystems):
            lines += ['  - package-ecosystem: "{}"'.format(eco), '    directory: "/"',
                      "    schedule:", '      interval: "weekly"', "    open-pull-requests-limit: 5"]
        rel = ".github/dependabot.yml"
        return [Action("dependabot", "create", rel, "version updates for " + ", ".join(dict.fromkeys(ecosystems)) +
                       "; bot PRs break single-author history", self.write_file(rel, "\n".join(lines) + "\n"))]

    def plan_agents(self):
        ctx = self.ctx
        agents = self.opts.agents or ctx.agents
        block = self.workflow_block()
        out = []

        def block_action(rel):
            verb, text = upsert_block(read(ctx.local(rel)), block)
            detail = {"create": "workflow section", "update": "append/refresh workflow block, rest kept",
                      "skip": "workflow block up to date"}[verb]
            return Action("agents", verb, rel, detail, self.write_file(rel, text) if verb != "skip" else None)

        out.append(block_action("AGENTS.md"))
        if "claude" in agents:
            rel = self.ls["claude_md"] or "CLAUDE.md"
            current = read(ctx.local(rel)) or ""
            if "@AGENTS.md" in current:
                out.append(Action("agents", "skip", rel, "already imports @AGENTS.md"))
            else:
                out.append(block_action(rel))
            out += self.claude_settings_actions()
        if "codex" in agents:
            out += self.codex_actions()
        if "gemini" in agents:
            out.append(block_action("GEMINI.md"))
        return out

    def claude_settings_actions(self):
        ctx = self.ctx
        rel = ".claude/settings.local.json" if self.opts.claude_settings == "local" else ".claude/settings.json"
        rules = json.loads(template("claude-permissions.json", self.values()))
        allow = list(rules["allow"])
        for lang in ctx.languages:
            allow += rules["tests"].get(lang["lang"], [])
        existing = read(ctx.local(rel))
        try:
            verb, text, added = common.merge_permissions(existing, allow, rules["ask"])
        except ValueError:
            return [Action("agents", "blocked", rel, "not valid JSON; fix it, then re-run")]
        detail = "{} allow/ask rules for gh, git and tests".format(added) if verb != "skip" else "rules present"
        out = [Action("agents", verb, rel, detail, self.write_file(rel, text) if verb != "skip" else None)]
        if self.opts.claude_settings == "local":
            ignore = read(ctx.local(".gitignore")) or ""
            if ".claude/settings.local.json" not in ignore:
                new = ignore.rstrip("\n") + ("\n" if ignore else "") + ".claude/settings.local.json\n"
                out.append(Action("agents", "update" if ignore else "create", ".gitignore",
                                  "ignore .claude/settings.local.json", self.write_file(".gitignore", new)))
        return out

    def codex_actions(self):
        ctx = self.ctx
        rel = ".codex/rules/github-backbone.rules"
        text = template("codex.rules.tmpl", self.values())
        current = read(ctx.local(rel))
        if current == text:
            out = [Action("agents", "skip", rel, "up to date")]
        else:
            out = [Action("agents", "create" if current is None else "update", rel,
                          "prefix rules: allow routine gh, prompt for merge/push", self.write_file(rel, text))]
        snippet = template("codex-config.toml.tmpl")
        if self.opts.codex_config and not self.ls["codex_config"]:
            out.append(Action("agents", "create", ".codex/config.toml", "on-request + workspace-write + network",
                              self.write_file(".codex/config.toml", snippet)))
        else:
            where = ".codex/config.toml exists" if self.ls["codex_config"] else "not written (use --codex-config)"
            out.append(Action("agents", "manual", "Codex config snippet (printed below)", where))
            self.notes.append("Codex config snippet:\n" + snippet)
        return out

    def plan_commit(self):
        ctx = self.ctx
        if ctx.has_commits:
            branch = "chore/github-backbone"
            self.notes.append(
                "Commit the generated files through the normal workflow:\n"
                "  git switch -c {b} && git add <files listed above> && git commit -m \"chore: set up GitHub workflow\"\n"
                "  git push -u origin {b} && gh pr create --fill".format(b=branch))
            return [Action("commit", "manual", "commit generated files on a branch + open a PR", "commands printed below")]
        email = ctx.git_email or (git(["config", "user.email"], ctx.path)[1] if ctx.is_repo
                                  else git(["config", "--global", "user.email"], None)[1])
        if ctx.remote_exists and ctx.remote_has_commits():
            return [Action("commit", "manual", "initial commit", "origin already has commits; pull them first")]
        if not email:
            return [Action("commit", "blocked", "initial commit",
                           'no git identity; add --identity --name "<display name>" (repo-local author, GitHub noreply email)')]

        def do():
            if not self.generated:
                return "nothing generated, no commit"
            code, _, err = git(["add", "--"] + self.generated, ctx.path, write=True)
            if code == 0:
                code, _, err = git(["commit", "-m", "chore: set up GitHub workflow (github-backbone)"], ctx.path, write=True)
            if code:
                raise RuntimeError(err)
            ctx.has_commits = True
            return "committed {} generated files on {}".format(len(self.generated), ctx.branch or "main")
        self.commit_planned = True
        return [Action("commit", "create", "initial commit with the generated files only",
                       "author " + email, do)]

    def plan_identity(self):
        """Repo-local git author and credential helper pinned to gh.
        The display name always comes from the user (--name); it is never taken from the GitHub profile.
        The email is the GitHub noreply address unless --email is given."""
        ctx = self.ctx
        login = self.opts.identity_login or ctx.login
        if not ctx.is_repo and "git" not in self.components:
            return [Action("identity", "blocked", "git identity", "not a git repository (add the 'git' component)")]
        if not login:
            return [Action("identity", "blocked", "git identity", "needs a GitHub login (gh auth login)")]
        name = (self.opts.commit_name or "").strip()
        if not name:
            current = git(["config", "--local", "user.name"], ctx.path)[1] if ctx.is_repo else ""
            ask = ('ask the user which display name to use for commits, then re-run with --name "<display name>"'
                   ' (neutral suggestion: --name "{}")'.format(login))
            if current:
                ask += "; current local user.name: " + current
            return [Action("identity", "blocked", "commit display name", ask)]
        email = (self.opts.commit_email or "").strip()
        if not email:
            user = common.gh_json(["api", "users/" + login])
            if not user:
                return [Action("identity", "blocked", "git identity", "could not read users/" + login)]
            login = user["login"]
            email = "{}+{}@users.noreply.github.com".format(user["id"], login)
        key_helper = "credential.https://github.com.helper"
        wanted = [("user.name", name), ("user.email", email), ("credential.https://github.com.username", login)]
        out = []
        for key, value in wanted:
            current = git(["config", "--local", key], ctx.path)[1] if ctx.is_repo else ""
            if current == value:
                out.append(Action("identity", "skip", key, value))
            else:
                def do(key=key, value=value):
                    code, _, err = git(["config", "--local", key, value], ctx.path, write=True)
                    if code:
                        raise RuntimeError(err)
                    return "set {} = {}".format(key, value)
                out.append(Action("identity", "update", key, value + (" (was: " + current + ")" if current else ""), do))
        raw = git(["config", "--local", "--null", "--get-all", key_helper], ctx.path)[1] if ctx.is_repo else ""
        helpers = raw.split("\0")[:-1] if raw else []  # --null keeps the empty "reset" entry visible
        if helpers == ["", "!gh auth git-credential"]:
            out.append(Action("identity", "skip", key_helper, "pinned to gh auth git-credential"))
        else:
            def pin():
                git(["config", "--local", "--unset-all", key_helper], ctx.path, write=True)
                for value in ("", "!gh auth git-credential"):
                    code, _, err = git(["config", "--local", "--add", key_helper, value], ctx.path, write=True)
                    if code:
                        raise RuntimeError(err)
                return "credential helper for github.com pinned to gh auth git-credential"
            out.append(Action("identity", "update", key_helper, "reset, then '!gh auth git-credential'", pin))
        if ctx.active_login and login.lower() != ctx.active_login.lower():
            self.notes.append(
                "gh's credential helper only answers for the ACTIVE gh account (it exits 1 for another username),\n"
                "so pushes from this repo fail instead of using the wrong account. Before pushing run:\n"
                "  gh auth switch -h github.com -u " + login)
        ctx.git_email = email  # lets the 'commit' step know an identity will exist
        return out

    # ---------- remote components ----------

    def plan_repo(self):
        ctx = self.ctx
        if ctx.remote_owner and ctx.remote_exists:
            return [Action("repo", "skip", ctx.full_name, "origin exists")]
        blocked = ctx.remote_blocker()
        if ctx.remote_url and blocked:
            return [Action("repo", "blocked", blocked)]
        if not ctx.has_gh or not ctx.authed:
            return [Action("repo", "blocked", ctx.remote_blocker())]
        if gh(["api", "repos/" + ctx.full_name])[0] == 0:
            return [Action("repo", "manual", ctx.full_name,
                           "already exists on GitHub; connect it: git remote add origin https://github.com/{}.git".format(ctx.full_name))]
        will_push = ctx.has_commits or self.commit_planned
        ctx.will_create_repo = True
        flag = "--public" if ctx.visibility == "public" else "--private"

        def do():
            args = ["repo", "create", ctx.full_name, flag, "--source", ctx.path, "--remote", "origin"]
            if self.opts.description:
                args += ["--description", self.opts.description]
            if ctx.has_commits:
                args.append("--push")
            code, out, err = gh(args, write=True, retry=False)
            if code:
                raise RuntimeError(err or out)
            ctx.remote_owner, ctx.remote_name, ctx.remote_exists = ctx.owner, ctx.name, True
            ctx.repo_info = common.gh_json(["api", "repos/" + ctx.full_name])
            ctx.will_create_repo = False
            return "created {} ({}){}".format(ctx.full_name, ctx.visibility, " and pushed" if ctx.has_commits else "")
        push = "push existing commits" if ctx.has_commits else ("push the initial commit" if will_push else "nothing to push yet")
        detail = "{}, set as origin, {}".format(ctx.visibility, push)
        if ctx.login and ctx.active_login and ctx.login != ctx.active_login:
            detail += "; this push uses {}'s token (GH_TOKEN)".format(ctx.login)
            self.notes.append("You chose {0}, but the active gh account is {1}. Your own later `git push` and gh\n"
                              "commands use the active account. Before working in this repo run:\n"
                              "  gh auth switch -h github.com -u {0}".format(ctx.login, ctx.active_login))
        return [Action("repo", "create", ctx.full_name, detail, do)]

    def plan_settings(self):
        blocked = self.remote_block("settings")
        if blocked:
            return blocked
        ctx = self.ctx
        if not ctx.will_create_repo and not ctx.is_admin:
            return [Action("settings", "blocked", "repository settings", "needs admin access")]
        info = ctx.repo_info or {}
        want = {"allow_squash_merge": True, "allow_merge_commit": False, "allow_rebase_merge": False,
                "delete_branch_on_merge": True}
        flags = {"allow_squash_merge": ["--enable-squash-merge", "--squash-merge-commit-message", "pr-title-description"],
                 "allow_merge_commit": ["--enable-merge-commit=false"],
                 "allow_rebase_merge": ["--enable-rebase-merge=false"],
                 "delete_branch_on_merge": ["--delete-branch-on-merge"]}
        discussions = self.opts.discussions if self.opts.discussions is not None else self.cfg["repo"].get("discussions")
        if discussions:
            want["has_discussions"] = True
            flags["has_discussions"] = ["--enable-discussions"]
        changes, args = [], []
        for key, value in want.items():
            if ctx.will_create_repo or info.get(key) != value:
                changes.append("{}={}".format(key, str(value).lower()))
                args += flags[key]
        topics = [t for t in (self.opts.topics or self.cfg["repo"].get("topics", [])) if t not in (info.get("topics") or [])]
        for t in topics:
            args += ["--add-topic", t]
        if topics:
            changes.append("topics +" + ",".join(topics))
        if not changes:
            return [Action("settings", "skip", "merge settings", "squash only, delete branch on merge already set")]

        def do():
            code, out, err = gh(["repo", "edit", ctx.full_name] + args, write=True)
            if code:
                raise RuntimeError(err or out)
            return "updated: " + ", ".join(changes)
        return [Action("settings", "update", "repository settings", ", ".join(changes), do)]

    def plan_labels(self):
        blocked = self.remote_block("labels")
        if blocked:
            return blocked
        ctx = self.ctx
        existing = ctx.labels()
        out = []
        for lab in self.cfg["labels"]:
            name, color, desc = lab["name"], lab["color"], lab.get("description", "")
            cur = existing.get(name.lower())
            create = ["label", "create", name, "-R", ctx.full_name, "--color", color, "--description", desc]
            if cur is None:
                out.append(Action("labels", "create", name, desc, self.gh_do(create, "created label " + name)))
            elif cur.get("color", "").lower() == color.lower() and (cur.get("description") or "") == desc:
                out.append(Action("labels", "skip", name, "exists"))
            elif self.opts.update_labels:
                out.append(Action("labels", "update", name, "color/description", self.gh_do(create + ["--force"], "updated label " + name)))
            else:
                out.append(Action("labels", "skip", name, "exists with different color/description, kept"))
        if self.opts.remove_default_labels:
            ours = {l["name"].lower() for l in self.cfg["labels"]}
            for name in self.cfg["github_default_labels"]:
                if name.lower() not in existing or name.lower() in ours:
                    continue
                used = self.label_in_use(name)
                if used:
                    out.append(Action("labels", "skip", name, "GitHub default label in use, kept"))
                else:
                    out.append(Action("labels", "update", name, "delete unused GitHub default label",
                                      self.gh_do(["label", "delete", name, "-R", ctx.full_name, "--yes"], "deleted label " + name)))
        return out

    def label_in_use(self, name):
        for kind in ("issue", "pr"):
            data = common.gh_json([kind, "list", "-R", self.ctx.full_name, "--label", name, "--state", "all",
                                   "--limit", "1", "--json", "number"])
            if data:
                return True
        return False

    def gh_do(self, args, message, retry=True):
        def do():
            code, out, err = gh(args, write=True, retry=retry)
            if code:
                raise RuntimeError(err or out)
            return message
        return do

    def plan_milestones(self):
        blocked = self.remote_block("milestones")
        if blocked:
            return blocked
        existing = self.ctx.milestones()
        out = []
        for m in self.cfg["milestones"]:
            if m["title"] in existing:
                out.append(Action("milestones", "skip", m["title"], "exists"))
            else:
                args = ["api", "-X", "POST", "repos/{}/milestones".format(self.ctx.full_name),
                        "-f", "title=" + m["title"], "-f", "description=" + m.get("description", "")]
                out.append(Action("milestones", "create", m["title"], m.get("description", ""),
                                  self.gh_do(args, "created milestone " + m["title"], retry=False)))
        return out

    def plan_alerts(self):
        blocked = self.remote_block("alerts")
        if blocked:
            return blocked
        state = self.ctx.alerts_enabled()
        target = "Dependabot security alerts"
        if state is True:
            return [Action("alerts", "skip", target, "enabled")]
        if state is None:
            return [Action("alerts", "blocked", target, "needs admin access to read or enable")]
        args = ["api", "-X", "PUT", "repos/{}/vulnerability-alerts".format(self.ctx.full_name)]
        return [Action("alerts", "create", target, "alerts only, no bot pull requests", self.gh_do(args, "enabled Dependabot alerts"))]

    def plan_security_updates(self):
        blocked = self.remote_block("security-updates")
        if blocked:
            return blocked
        state = self.ctx.security_updates_enabled()
        target = "Dependabot security updates"
        if state:
            return [Action("security-updates", "skip", target, "enabled")]
        if state is None:
            return [Action("security-updates", "blocked", target, "needs admin access")]
        args = ["api", "-X", "PUT", "repos/{}/automated-security-fixes".format(self.ctx.full_name)]
        return [Action("security-updates", "create", target, "opens bot PRs; breaks single-author history",
                       self.gh_do(args, "enabled Dependabot security updates"))]

    def plan_epics(self):
        epics = self.cfg.get("epics") or []
        if not epics:
            return [Action("epics", "skip", "epics", "none defined (pass --epics FILE, see templates/epics.example.json)")]
        blocked = self.remote_block("epics")
        if blocked:
            return blocked
        from .issues import plan_epic  # kept separate to keep this file readable
        out = []
        for epic in epics:
            out += plan_epic(self, epic)
        return out

    def plan_project(self):
        blocked = self.remote_block("project")
        if blocked:
            return blocked
        if "project" not in self.ctx.scopes:
            return [Action("project", "blocked", "Projects board", "needs token scope 'project' (see: backbone.py scopes)")]
        from .project import plan_project
        return plan_project(self)

    def plan_rulesets(self):
        blocked = self.remote_block("rulesets")
        if blocked:
            return blocked
        ctx = self.ctx
        rcfg = self.cfg["ruleset"]
        target = "ruleset '{}'".format(rcfg["name"])
        if not ctx.will_create_repo and not ctx.is_admin:
            return [Action("rulesets", "blocked", target, "needs admin access")]
        plan = ctx.plan_name()
        if ctx.is_private and plan == "free":
            return [Action("rulesets", "blocked", target,
                           "private repo on GitHub Free: rulesets/branch protection need Pro, Team or Enterprise; skipped")]
        current = ctx.rulesets()
        if current and any(r.get("name") == rcfg["name"] for r in current):
            return [Action("rulesets", "skip", target, "exists")]
        require_pr = self.opts.require_pr or rcfg.get("require_pull_request")
        rules = [{"type": "deletion"}, {"type": "non_fast_forward"}, {"type": "required_linear_history"}]
        body = {"name": rcfg["name"], "target": "branch", "enforcement": "active",
                "conditions": {"ref_name": {"include": ["~DEFAULT_BRANCH"], "exclude": []}}, "rules": rules}
        detail = "default branch: no deletion, no force-push, linear history"
        if require_pr:
            rules.append({"type": "pull_request", "parameters": {
                "dismiss_stale_reviews_on_push": False, "require_code_owner_review": False,
                "require_last_push_approval": False, "required_approving_review_count": 0,
                "required_review_thread_resolution": False}})
            # actor_id 5 is the repository admin role in GitHub's examples (not stated in the API docs).
            body["bypass_actors"] = [{"actor_id": 5, "actor_type": "RepositoryRole", "bypass_mode": "always"}]
            detail += ", changes via PR (admins may bypass"
            detail += "; needed for the fast-forward merge)" if self.opts.merge == "ff" else ")"

        def do():
            code, out, err = gh(["api", "-X", "POST", "repos/{}/rulesets".format(ctx.full_name), "--input", "-"],
                                write=True, input_text=json.dumps(body))
            if code:
                text = (err + " " + out).lower()
                if "upgrade" in text or "403" in text or "422" in text:
                    return "skipped: GitHub refused the ruleset (plan or permissions): " + (err or out)[:200]
                raise RuntimeError(err or out)
            return "created " + target
        if not plan:
            detail += ("; private repo needs GitHub Pro/Team, plan not visible: will try and skip if refused"
                       if ctx.is_private else "; will try and skip if refused")
        return [Action("rulesets", "create", target, detail, do)]

    def plan_release(self):
        blocked = self.remote_block("release")
        if blocked:
            return blocked
        ctx = self.ctx
        rel = self.cfg["release"]
        tag = self.opts.baseline_tag or rel["tag"]
        if ctx.release_exists(tag):
            return [Action("release", "skip", "release " + tag, "exists")]
        will_have_commits = ctx.remote_has_commits() or (ctx.will_create_repo and (ctx.has_commits or self.commit_planned))
        if not will_have_commits:
            return [Action("release", "blocked", "release " + tag, "needs at least one commit on the default branch")]

        def do():
            args = ["release", "create", tag, "-R", ctx.full_name, "--target", ctx.default_branch,
                    "--title", rel["title"], "--notes", rel["notes"]]
            code, out, err = gh(args, write=True, retry=False)
            if code:
                raise RuntimeError(err or out)
            return "created release " + tag
        return [Action("release", "create", "release " + tag, "baseline tag on " + ctx.default_branch, do)]

    # ---------- entry ----------

    def build(self, components):
        self.components = [c for c in ORDER if c in components]
        actions = []
        for comp in self.components:
            fn = getattr(self, "plan_" + comp.replace("-", "_"))
            actions += fn()
        return actions
