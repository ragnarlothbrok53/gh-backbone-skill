"""Detect local and remote state. Remote lookups are read-only and cached."""
import json
import os
import re
import shutil

from . import common
from .common import gh, gh_json, gh_status, git, run

HOST = "github.com"


def parse_github_remote(url):
    """Return (owner, name) for a github.com remote URL, else (None, None)."""
    m = re.match(r"^(?:https://(?:[^@/]+@)?github\.com/|git@github\.com:|ssh://git@github\.com/)"
                 r"([^/]+)/(.+?)(?:\.git)?/?$", url or "")
    return (m.group(1), m.group(2)) if m else (None, None)


def gh_accounts():
    """List gh accounts on github.com: [{'login', 'active', 'scopes': set}]."""
    data = gh_json(["auth", "status", "--json", "hosts"])
    accounts = []
    if data and isinstance(data.get("hosts"), dict):
        for entry in data["hosts"].get(HOST, []):
            if entry.get("state") != "success":
                continue
            scopes = {s.strip() for s in (entry.get("scopes") or "").split(",") if s.strip()}
            accounts.append({"login": entry.get("login"), "active": bool(entry.get("active")), "scopes": scopes})
        return accounts
    # Older gh without --json: parse the text output.
    code, out, err = gh(["auth", "status", "-h", HOST])
    current = None
    for line in (out + "\n" + err).splitlines():
        m = re.search(r"Logged in to github\.com (?:account|as) (\S+)", line)
        if m:
            current = {"login": m.group(1), "active": True, "scopes": set()}
            accounts.append(current)
        elif current and "Active account: false" in line:
            current["active"] = False
        elif current and "Token scopes:" in line:
            current["scopes"] = set(re.findall(r"'([^']+)'", line))
    return accounts


def detect_languages(path):
    """Return a list of dicts: {'lang', 'install', 'test', 'ecosystem'}."""
    def has(*names):
        return any(os.path.exists(os.path.join(path, n)) for n in names)

    def text(name):
        try:
            with open(os.path.join(path, name), encoding="utf-8") as f:
                return f.read()
        except (OSError, UnicodeDecodeError):
            return ""

    langs = []
    if has("pyproject.toml", "requirements.txt", "setup.py", "setup.cfg", "Pipfile"):
        steps = ["python -m pip install --upgrade pip"]
        if has("requirements.txt"):
            steps.append("pip install -r requirements.txt")
        pyproject = text("pyproject.toml")
        if has("setup.py") or "[project]" in pyproject or "[build-system]" in pyproject:
            steps.append("pip install -e .")  # only when the project is installable
        steps.append("pip install pytest")
        langs.append({"lang": "python", "install": " && ".join(steps), "test": "pytest -q",
                      # exit code 5 means "no tests collected yet"; keep a new repo's CI green
                      "ci_test": "pytest -q || [ $? -eq 5 ]", "ecosystem": "pip"})
    if has("package.json"):
        try:
            scripts = json.loads(text("package.json") or "{}").get("scripts") or {}
        except ValueError:
            scripts = {}
        test_script = scripts.get("test", "")
        if has("pnpm-lock.yaml"):
            install, test = "corepack enable && pnpm install --frozen-lockfile", "pnpm test"
        elif has("yarn.lock"):
            install, test = "corepack enable && yarn install --frozen-lockfile", "yarn test"
        elif has("package-lock.json"):
            install, test = "npm ci", "npm test"
        else:
            install, test = "npm install", "npm test"
        no_tests = not test_script or "no test specified" in test_script
        langs.append({"lang": "node", "install": install, "test": test, "ecosystem": "npm",
                      "missing_tests": "package.json has no real \"test\" script" if no_tests else ""})
    if has("go.mod"):
        langs.append({"lang": "go", "install": "go mod download", "test": "go test ./...", "ecosystem": "gomod"})
    if has("Cargo.toml"):
        langs.append({"lang": "rust", "install": "cargo fetch", "test": "cargo test --all-targets", "ecosystem": "cargo"})
    if has("pom.xml"):
        langs.append({"lang": "java", "install": "mvn -B -q dependency:resolve", "test": "mvn -B verify", "ecosystem": "maven"})
    elif has("build.gradle", "build.gradle.kts"):
        langs.append({"lang": "java", "install": "./gradlew --version", "test": "./gradlew build", "ecosystem": "gradle"})
    return langs


def detect_agents(path):
    def has(*names):
        return any(os.path.exists(os.path.join(path, n)) for n in names)

    found = ["generic"]
    if has(".claude", "CLAUDE.md") or shutil.which("claude"):
        found.append("claude")
    if has(".codex") or shutil.which("codex"):
        found.append("codex")
    if has(".gemini", "GEMINI.md") or shutil.which("gemini"):
        found.append("gemini")
    return found


def first_existing(path, names):
    for n in names:
        if os.path.exists(os.path.join(path, n)):
            return n
    return None


class Context:
    """Everything the planner needs to know, gathered once."""

    def __init__(self, path, account=None, owner=None, name=None, visibility="private", config=None):
        self.path = os.path.abspath(path)
        self.config = config or {}
        self.visibility = visibility
        self.has_git = shutil.which("git") is not None
        self.has_gh = shutil.which("gh") is not None
        self.gh_version = ""
        if self.has_gh:
            _, out, _ = run(["gh", "--version"])
            m = re.search(r"gh version (\S+)", out)
            self.gh_version = m.group(1) if m else ""

        # git
        self.exists = os.path.isdir(self.path)
        self.is_repo = False
        self.has_commits = False
        self.branch = ""
        self.remote_url = ""
        self.git_name = self.git_email = self.cred_username = ""
        if self.has_git and self.exists:
            code, out, _ = git(["rev-parse", "--show-toplevel"], self.path)
            self.is_repo = code == 0 and os.path.realpath(out) == os.path.realpath(self.path)
            self.inside_other_repo = code == 0 and not self.is_repo
            if self.is_repo:
                self.has_commits = git(["rev-parse", "--verify", "-q", "HEAD"], self.path)[0] == 0
                self.branch = git(["symbolic-ref", "--short", "HEAD"], self.path)[1]
                self.remote_url = git(["remote", "get-url", "origin"], self.path)[1]
                self.git_name = git(["config", "--local", "user.name"], self.path)[1]
                self.git_email = git(["config", "--local", "user.email"], self.path)[1]
                self.cred_username = git(["config", "--local", "credential.https://github.com.username"], self.path)[1]
        else:
            self.inside_other_repo = False
        self.remote_owner, self.remote_name = parse_github_remote(self.remote_url)

        # auth
        self.accounts = gh_accounts() if self.has_gh else []
        active = [a for a in self.accounts if a["active"]]
        self.active_login = active[0]["login"] if active else ""
        self.login = account or self.active_login
        chosen = [a for a in self.accounts if a["login"] == self.login]
        self.authed = bool(chosen)
        self.scopes = chosen[0]["scopes"] if chosen else set()
        self.account_error = ""
        if account and not chosen:
            self.account_error = "gh is not logged in as '{}' (run: gh auth login -h github.com)".format(account)
        elif account and account != self.active_login:
            code, token, _ = run(["gh", "auth", "token", "-h", HOST, "-u", account])
            if code == 0 and token:
                common.GH_ENV["GH_TOKEN"] = token  # used by this script's gh calls only

        # target repository on GitHub
        self.owner = self.remote_owner or owner or self.login
        self.name = self.remote_name or name or os.path.basename(self.path.rstrip("/"))
        self.repo_info = None
        self.remote_exists = False
        if self.remote_owner and self.authed:
            self.repo_info = gh_json(["api", "repos/{}/{}".format(self.owner, self.name)])
            self.remote_exists = self.repo_info is not None
        self.will_create_repo = False  # set by the planner when the 'repo' component runs
        self._cache = {}

        self.languages = detect_languages(self.path) if self.exists else []
        self.agents = detect_agents(self.path)

    # ---------- helpers ----------

    @property
    def full_name(self):
        return "{}/{}".format(self.owner, self.name)

    @property
    def default_branch(self):
        if self.repo_info:
            return self.repo_info.get("default_branch") or "main"
        return self.branch or "main"

    @property
    def is_admin(self):
        return bool(self.repo_info and (self.repo_info.get("permissions") or {}).get("admin"))

    @property
    def is_private(self):
        if self.repo_info:
            return bool(self.repo_info.get("private"))
        return self.visibility != "public"

    @property
    def owner_is_org(self):
        if self.repo_info:
            return (self.repo_info.get("owner") or {}).get("type") == "Organization"
        return bool(self.owner and self.login and self.owner.lower() != self.login.lower())

    def local(self, rel):
        return os.path.join(self.path, rel)

    def remote_blocker(self):
        """Why remote work cannot happen now, or '' if it can (or will after repo create)."""
        if not self.has_gh:
            return "needs gh"
        if self.account_error:
            return self.account_error
        if not self.authed:
            return "needs auth: run gh auth login -h github.com"
        if self.will_create_repo:
            return ""
        if self.remote_url and not self.remote_owner:
            return "origin is not a github.com remote"
        if not self.remote_owner:
            return "needs remote: no origin yet (add the 'repo' component to create it)"
        if not self.remote_exists:
            return "origin points to {} but that repo is not reachable".format(self.full_name)
        return ""

    def cached(self, key, fn):
        if key not in self._cache:
            self._cache[key] = fn()
        return self._cache[key]

    # ---------- remote readers (empty when the repo is about to be created) ----------

    def labels(self):
        if self.will_create_repo:
            return {}
        def fetch():
            data = gh_json(["label", "list", "-R", self.full_name, "--limit", "1000", "--json", "name,color,description"]) or []
            return {d["name"].lower(): d for d in data}
        return self.cached("labels", fetch)

    def milestones(self):
        if self.will_create_repo:
            return set()
        def fetch():
            data = gh_json(["api", "--paginate", "repos/{}/milestones?state=all&per_page=100".format(self.full_name)]) or []
            return {m["title"] for m in data}
        return self.cached("milestones", fetch)

    def issues(self, state="all"):
        if self.will_create_repo:
            return []
        return self.cached("issues-" + state, lambda: gh_json([
            "issue", "list", "-R", self.full_name, "--state", state, "--limit", "1000",
            "--json", "number,title,url,state,labels,milestone"]) or [])

    def alerts_enabled(self):
        """True / False, or None when it cannot be read (not admin)."""
        if self.will_create_repo:
            return False
        if not self.is_admin:
            return None
        def fetch():
            status, _ = gh_status("repos/{}/vulnerability-alerts".format(self.full_name))
            return {204: True, 404: False}.get(status)
        return self.cached("alerts", fetch)

    def security_updates_enabled(self):
        if self.will_create_repo:
            return False
        if not self.is_admin:
            return None
        data = gh_json(["api", "repos/{}/automated-security-fixes".format(self.full_name)])
        return bool(data and data.get("enabled"))

    def rulesets(self):
        if self.will_create_repo:
            return []
        return self.cached("rulesets", lambda: gh_json(["api", "repos/{}/rulesets".format(self.full_name)]))

    def plan_name(self):
        """GitHub plan of the owner if visible ('free', 'pro', 'team', ...), else ''."""
        def fetch():
            if self.owner_is_org:
                data = gh_json(["api", "orgs/" + self.owner])
            else:
                data = gh_json(["api", "user"]) if self.owner.lower() == self.login.lower() else None
            return ((data or {}).get("plan") or {}).get("name", "") or ""
        return self.cached("plan", fetch)

    def release_exists(self, tag):
        if self.will_create_repo:
            return False
        return gh(["release", "view", tag, "-R", self.full_name, "--json", "tagName"])[0] == 0

    def remote_has_commits(self):
        if self.will_create_repo:
            return False
        status, _ = gh_status("repos/{}/commits?per_page=1".format(self.full_name))
        return status == 200

    def projects(self):
        """Projects owned by the repo owner: [{'number','title','id','url'}], or None if unreadable."""
        if "project" not in self.scopes and "read:project" not in self.scopes:
            return None
        def fetch():
            data = gh_json(["project", "list", "--owner", self.owner, "--limit", "200", "--format", "json"])
            return None if data is None else data.get("projects", [])
        return self.cached("projects", fetch)

    def linked_projects(self):
        """Projects linked to the repository: [{'number', 'title'}]."""
        if self.will_create_repo:
            return []
        def fetch():
            query = ("query($o:String!,$n:String!){repository(owner:$o,name:$n)"
                     "{projectsV2(first:100){nodes{number title}}}}")
            data = gh_json(["api", "graphql", "-f", "query=" + query, "-f", "o=" + self.owner, "-f", "n=" + self.name])
            try:
                return data["data"]["repository"]["projectsV2"]["nodes"]
            except (TypeError, KeyError):
                return []
        return self.cached("linked", fetch)

    # ---------- local files ----------

    def local_state(self):
        p = self.path
        wf_dir = self.local(".github/workflows")
        forms_dir = self.local(".github/ISSUE_TEMPLATE")
        return {
            "issue_templates": sorted(os.listdir(forms_dir)) if os.path.isdir(forms_dir) else [],
            "pr_template": first_existing(p, [".github/pull_request_template.md", ".github/PULL_REQUEST_TEMPLATE.md",
                                              "pull_request_template.md", "PULL_REQUEST_TEMPLATE.md",
                                              "docs/pull_request_template.md", ".github/PULL_REQUEST_TEMPLATE"]),
            "codeowners": first_existing(p, [".github/CODEOWNERS", "CODEOWNERS", "docs/CODEOWNERS"]),
            "workflows": sorted(f for f in os.listdir(wf_dir) if f.endswith((".yml", ".yaml"))) if os.path.isdir(wf_dir) else [],
            "dependabot": first_existing(p, [".github/dependabot.yml", ".github/dependabot.yaml"]),
            "contributing": first_existing(p, ["CONTRIBUTING.md", ".github/CONTRIBUTING.md", "docs/CONTRIBUTING.md"]),
            "docs_index": first_existing(p, ["docs/README.md", "docs/index.md"]),
            "agents_md": first_existing(p, ["AGENTS.md"]),
            "claude_md": first_existing(p, ["CLAUDE.md", ".claude/CLAUDE.md"]),
            "gemini_md": first_existing(p, ["GEMINI.md"]),
            "claude_settings": first_existing(p, [".claude/settings.json", ".claude/settings.local.json"]),
            "codex_config": first_existing(p, [".codex/config.toml"]),
        }
