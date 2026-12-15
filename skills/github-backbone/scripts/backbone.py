#!/usr/bin/env python3
"""github-backbone: set up and audit a GitHub engineering workflow with the gh CLI.

  doctor    what is set up and what is missing (read-only)
  plan      every change a tier would make: create / update / skip / manual / blocked (read-only)
  apply     make the changes (asks first; --yes skips the question, --dry-run only plans)
  scopes    token scopes the tier needs and the exact gh auth refresh command
  identity  repo-local git author with the GitHub noreply email + credential helper pinned to gh

Python 3.9+ standard library only. Run from anywhere; --path selects the target folder.
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from backbone_lib import common  # noqa: E402
from backbone_lib.detect import Context  # noqa: E402
from backbone_lib.plan import ORDER, REMOTE, TIERS, Options, Planner  # noqa: E402

OPT_IN = {"dependabot", "security-updates", "identity"}


def load_config(paths):
    with open(os.path.join(common.TEMPLATES, "backbone.config.json"), encoding="utf-8") as f:
        cfg = json.load(f)
    for path in paths:
        with open(path, encoding="utf-8") as f:
            cfg.update(json.load(f))  # top-level keys replace the defaults
    return cfg


def pick_components(args):
    if args.tier == "custom":
        comps = [c.strip() for c in (args.components or "").split(",") if c.strip()]
    else:
        comps = list(TIERS[args.tier])
    comps += [c.strip() for c in (args.with_ or "").split(",") if c.strip()]
    if args.identity is not None:
        comps.append("identity")
    drop = {c.strip() for c in (args.without or "").split(",") if c.strip()}
    unknown = [c for c in comps + list(drop) if c not in ORDER]
    if unknown:
        sys.exit("unknown component(s): {}\nknown: {}".format(", ".join(unknown), ", ".join(ORDER)))
    return [c for c in ORDER if c in comps and c not in drop]


def make_context(args):
    cfg = load_config(([args.config] if args.config else []) + ([args.epics] if args.epics else []))
    return Context(args.path, account=args.account, owner=args.owner, name=args.repo_name,
                   visibility=args.visibility, config=cfg)


def make_planner(ctx, args):
    agents = [a.strip() for a in args.agents.split(",")] if args.agents else None
    opts = Options(merge=args.merge, agents=agents, claude_settings=args.claude_settings,
                   codex_config=args.codex_config, update_labels=args.update_labels,
                   remove_default_labels=args.remove_default_labels, require_pr=args.require_pr,
                   discussions=args.discussions, topics=args.topic, baseline_tag=args.baseline_tag,
                   description=args.description, identity_login=args.identity or None,
                   commit_name=args.name, commit_email=args.email)
    return Planner(ctx, opts)


def scopes_needed(ctx, components):
    need = set()
    if any(c in REMOTE for c in components):
        need.add("repo")
    if "ci" in components:
        need.add("workflow")  # pushing .github/workflows/* over HTTPS needs it
    if "project" in components:
        need.add("project")
        if ctx.owner_is_org:
            need.add("read:org")
    return need


# ---------- output ----------

def print_env(ctx):
    print("Folder     " + ctx.path + ("" if ctx.exists else "  (does not exist yet)"))
    tools = "git {} | gh {}".format("ok" if ctx.has_git else "MISSING", ctx.gh_version or "MISSING")
    print("Tools      " + tools + " | python " + sys.version.split()[0])
    if ctx.is_repo:
        remote = ctx.remote_url or "none"
        print("Git        repo on branch {} | commits: {} | origin: {}".format(
            ctx.branch or "?", "yes" if ctx.has_commits else "none", remote))
    else:
        print("Git        not a git repository" + (" (inside another repo)" if ctx.inside_other_repo else ""))
    if ctx.accounts:
        accs = ", ".join("{}{} [{}]".format(a["login"], " (active)" if a["active"] else "", ", ".join(sorted(a["scopes"])))
                         for a in ctx.accounts)
        print("Auth       " + accs)
        print("Using      " + (ctx.login or "-") + ("  " + ctx.account_error if ctx.account_error else ""))
    else:
        print("Auth       gh not logged in" if ctx.has_gh else "Auth       gh not installed")
    if ctx.repo_info:
        print("GitHub     {} | {} | default branch {} | admin: {}".format(
            ctx.full_name, "private" if ctx.is_private else "public", ctx.default_branch, "yes" if ctx.is_admin else "no"))
    elif ctx.remote_owner:
        print("GitHub     {} (not reachable with this account)".format(ctx.full_name))
    else:
        print("GitHub     no repository yet; would be {} ({})".format(ctx.full_name, ctx.visibility))
    if ctx.is_repo:
        ident = "{} <{}>".format(ctx.git_name or "-", ctx.git_email or "-") if (ctx.git_name or ctx.git_email) else "not set locally"
        pin = ctx.cred_username
        warn = ""
        if pin and ctx.active_login and pin.lower() != ctx.active_login.lower():
            warn = "  MISMATCH: active gh account is {}; run: gh auth switch -h github.com -u {}".format(ctx.active_login, pin)
        print("Identity   " + ident + (" | credential pinned to " + pin if pin else "") + warn)
    langs = ", ".join("{} ({})".format(l["lang"], l["test"]) for l in ctx.languages) or "none detected"
    print("Languages  " + langs)
    print("Agents     " + ", ".join(ctx.agents))


def print_plan(actions, notes):
    for a in actions:
        print(a.line())
    counts = {}
    for a in actions:
        counts[a.verb] = counts.get(a.verb, 0) + 1
    print("\nSummary: " + ", ".join("{} {}".format(counts.get(v, 0), v) for v in
                                     ("create", "update", "skip", "manual", "blocked")))
    for note in notes:
        print("\n" + note.rstrip())


def component_status(actions):
    verbs = {a.verb for a in actions}
    if "blocked" in verbs:
        return "BLOCKED", next(a.target + (" (" + a.detail + ")" if a.detail else "") for a in actions if a.verb == "blocked")
    todo = sum(1 for a in actions if a.verb in ("create", "update"))
    done = sum(1 for a in actions if a.verb == "skip")
    if todo == 0 and "manual" in verbs:
        return "MANUAL", next(a.target + " (" + a.detail + ")" for a in actions if a.verb == "manual")
    if todo == 0:
        return "OK", (actions[0].detail if len(actions) == 1 and actions[0].detail else "{} in place".format(done))
    return ("PARTIAL" if done else "MISSING"), "{} to do, {} in place".format(todo, done)


# ---------- commands ----------

def cmd_doctor(args):
    ctx = make_context(args)
    planner = make_planner(ctx, args)
    comps = pick_components(args)
    actions = planner.build(comps)
    rows = []
    for comp in planner.components:
        status, detail = component_status([a for a in actions if a.component == comp])
        rows.append({"component": comp, "status": status, "detail": detail})
    need = scopes_needed(ctx, comps)
    missing = sorted(need - ctx.scopes) if ctx.authed else sorted(need)
    if args.json:
        print(json.dumps({"path": ctx.path, "repo": ctx.full_name, "is_repo": ctx.is_repo,
                          "remote": ctx.remote_url, "login": ctx.login,
                          "accounts": [dict(a, scopes=sorted(a["scopes"])) for a in ctx.accounts],
                          "languages": ctx.languages, "agents": ctx.agents, "missing_scopes": missing,
                          "components": rows}, indent=2))
        return 0
    print("github-backbone doctor (tier: {})\n".format(args.tier))
    print_env(ctx)
    print("\nComponents")
    for r in rows:
        print("  {:<8} {:<17} {}".format(r["status"], r["component"], r["detail"]))
    if missing:
        print("\nMissing token scopes: {}  ->  gh auth refresh -h github.com -s {}".format(", ".join(missing), ",".join(missing)))
    print("\nNext: backbone.py plan --tier {} --path {}".format(args.tier, ctx.path))
    return 0


def ask_display_name(ctx, args, comps):
    """On a terminal, ask for the commit display name instead of guessing it. Agents pass --name."""
    if "identity" not in comps or args.name or args.dry_run or not sys.stdin.isatty():
        return
    login = args.identity or ctx.login
    try:
        answer = input("Display name for commits (press Enter for your GitHub login '{}'): ".format(login)).strip()
    except EOFError:
        return  # no answer: the identity step stops and asks for --name
    args.name = answer or login


def cmd_plan(args, apply=False):
    ctx = make_context(args)
    comps = pick_components(args)
    if apply:
        ask_display_name(ctx, args, comps)
    planner = make_planner(ctx, args)
    actions = planner.build(comps)
    mode = "apply" if apply and not args.dry_run else "dry run"
    print("github-backbone plan (tier: {}, {})  target: {}  repo: {}\n".format(args.tier, mode, ctx.path, ctx.full_name))
    print_plan(actions, planner.notes)
    todo = [a for a in actions if a.do and a.verb in ("create", "update")]
    if args.command == "identity" and any(a.verb == "blocked" for a in actions):
        print("\nStopped: identity needs the input shown above. Nothing was changed.")
        return 2
    if not apply or args.dry_run:
        how = ("re-run with `apply` instead of `plan`" if not apply else "re-run without --dry-run")
        print("\nNothing was changed. To make these changes, {} and add --yes once the user approved.".format(how))
        return 0
    if not todo:
        print("\nNothing to do.")
        return 0
    if not args.yes:
        if not sys.stdin.isatty():
            print("\nRefusing to change anything without confirmation: re-run with --yes once the user approved this plan.")
            return 2
        try:
            answer = input("\nApply {} changes? [y/N] ".format(len(todo))).strip().lower()
        except EOFError:
            answer = ""
        if answer not in ("y", "yes"):
            print("Cancelled.")
            return 2
    common.DRY_RUN = False
    print("\nApplying")
    failed = 0
    for a in todo:
        try:
            print("  done    [{}] {}".format(a.component, a.do()))
        except Exception as e:  # report and continue, unless later steps depend on it
            failed += 1
            print("  FAILED  [{}] {}: {}".format(a.component, a.target, str(e).strip()[:400]))
            if a.component in ("git", "commit", "repo"):
                print("Stopping: later steps depend on this one. Fix it and re-run; finished steps will be skipped.")
                return 1
    print("\n{} changes applied, {} failed. Re-run `backbone.py doctor` to check.".format(len(todo) - failed, failed))
    return 1 if failed else 0


def cmd_scopes(args):
    ctx = make_context(args)
    comps = pick_components(args)
    need = scopes_needed(ctx, comps)
    print("Account:  {}{}".format(ctx.login or "(not logged in)", "" if ctx.login == ctx.active_login else " (not the active account)"))
    print("Have:     " + (", ".join(sorted(ctx.scopes)) or "-"))
    print("Need:     {}  (tier: {})".format(", ".join(sorted(need)) or "-", args.tier))
    missing = sorted(need - ctx.scopes)
    print("Missing:  " + (", ".join(missing) or "none"))
    print("Not needed: admin:repo_hook (no webhooks), delete_repo (nothing is deleted)")
    if not ctx.authed:
        print("\nLog in first (interactive, run it yourself):\n  gh auth login -h github.com")
    elif missing:
        print("\nRun this yourself (interactive device/browser flow):")
        if ctx.login != ctx.active_login:
            print("  gh auth switch -h github.com -u {}   # refresh works on the active account".format(ctx.login))
        print("  gh auth refresh -h github.com -s " + ",".join(missing))
    return 0


def cmd_identity(args):
    args.tier, args.components, args.with_, args.without = "custom", "identity", "", ""
    if args.identity is None:
        args.identity = ""
    return cmd_plan(args, apply=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["doctor", "plan", "apply", "scopes", "identity"])
    parser.add_argument("--path", default=".", help="target folder (default: current directory)")
    parser.add_argument("--tier", default="full", choices=["full", "essentials", "tracking", "custom"])
    parser.add_argument("--components", help="comma list for --tier custom: " + ",".join(ORDER))
    parser.add_argument("--with", dest="with_", help="add opt-in components: " + ",".join(sorted(OPT_IN)))
    parser.add_argument("--without", help="drop components from the tier")
    parser.add_argument("--dry-run", action="store_true", help="only print the plan (apply, identity)")
    parser.add_argument("--yes", action="store_true", help="skip the confirmation question (after the user approved the plan)")
    parser.add_argument("--json", action="store_true", help="doctor: machine-readable output")
    parser.add_argument("--account", help="gh account (login) to use; default: the active one")
    parser.add_argument("--owner", help="owner for a new repository (user or org); default: the account")
    parser.add_argument("--repo-name", help="name for a new repository; default: folder name")
    parser.add_argument("--visibility", default="private", choices=["private", "public"])
    parser.add_argument("--description", help="description for a new repository")
    parser.add_argument("--merge", default="squash", choices=["squash", "ff"],
                        help="squash: merge with gh pr merge --squash; ff: single-author fast-forward pushes")
    parser.add_argument("--agents", help="comma list: generic,claude,codex,gemini (default: detected)")
    parser.add_argument("--claude-settings", default="shared", choices=["shared", "local"],
                        help="shared: .claude/settings.json (committed); local: .claude/settings.local.json")
    parser.add_argument("--codex-config", action="store_true", help="also write .codex/config.toml if absent")
    parser.add_argument("--identity", nargs="?", const="", default=None, metavar="LOGIN",
                        help="also set the repo-local git author (default login: the account); needs --name")
    parser.add_argument("--name", help="display name for commits (identity); ask the user, never guess")
    parser.add_argument("--email", help="commit email (identity); default: the GitHub noreply address")
    parser.add_argument("--update-labels", action="store_true", help="fix color/description of existing labels")
    parser.add_argument("--remove-default-labels", action="store_true", help="delete unused GitHub default labels")
    parser.add_argument("--require-pr", action="store_true", help="ruleset also requires pull requests (admins bypass)")
    parser.add_argument("--discussions", action="store_true", default=None, help="enable Discussions")
    parser.add_argument("--topic", action="append", help="repository topic (repeatable)")
    parser.add_argument("--baseline-tag", help="tag for the baseline release (default from config: v0.0.0)")
    parser.add_argument("--config", help="JSON file overriding labels, milestones, project, release, ruleset")
    parser.add_argument("--epics", help="JSON file with an 'epics' list (see templates/epics.example.json)")
    args = parser.parse_args()

    if args.command == "doctor":
        return cmd_doctor(args)
    if args.command == "plan":
        return cmd_plan(args)
    if args.command == "apply":
        return cmd_plan(args, apply=True)
    if args.command == "scopes":
        return cmd_scopes(args)
    return cmd_identity(args)


if __name__ == "__main__":
    sys.exit(main())
