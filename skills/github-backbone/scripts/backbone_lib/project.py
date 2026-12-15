"""Projects (v2) board: create, link to the repo, add fields, add issues, add a Board view."""
import json

from .common import Action, gh, gh_json

VIEWS_API_VERSION = "2026-03-10"


def wanted_fields(cfg):
    """Field name -> option list. 'milestones' and 'teams' expand from the config."""
    out = {}
    for name, spec in cfg["project"]["fields"].items():
        if spec == "milestones":
            options = [m["title"] for m in cfg["milestones"]]
        elif spec == "teams":
            options = [l["name"].split(":", 1)[1] for l in cfg["labels"] if l["name"].startswith("team:")]
        else:
            options = list(spec)
        if options:
            out[name] = options
    return out


def field_map(number, owner):
    data = gh_json(["project", "field-list", str(number), "--owner", owner, "--format", "json", "--limit", "100"]) or {}
    return {f["name"]: f for f in data.get("fields", [])}


def board_view_exists(ctx, number):
    kind = "organization" if ctx.owner_is_org else "user"
    query = ("query($o:String!,$n:Int!){%s(login:$o){projectV2(number:$n){views(first:50){nodes{name layout}}}}}" % kind)
    data = gh_json(["api", "graphql", "-f", "query=" + query, "-f", "o=" + ctx.owner, "-F", "n={}".format(number)])
    try:
        views = data["data"][kind]["projectV2"]["views"]["nodes"]
    except (TypeError, KeyError):
        return None
    return any(v.get("layout") == "BOARD_LAYOUT" for v in views)


def plan_project(planner):
    ctx = planner.ctx
    projects = ctx.projects()
    if projects is None:
        return [Action("project", "blocked", "Projects board", "could not list projects for " + ctx.owner)]
    linked = ctx.linked_projects()
    title = planner.cfg["project"].get("title")
    if not title and linked:
        title = linked[0]["title"]  # reuse the board already linked to this repo
    title = title or ctx.name
    found = next((p for p in projects if p.get("title") == title), None)
    linked_numbers = {p["number"] for p in linked}
    rt = {"number": found["number"] if found else None, "id": found["id"] if found else None}
    fields = wanted_fields(planner.cfg)
    out = []

    # 1. the project itself
    if found:
        out.append(Action("project", "skip", "project #{} '{}'".format(found["number"], title), "exists"))
    else:
        def create():
            data = gh_json_write(["project", "create", "--owner", ctx.owner, "--title", title, "--format", "json"])
            rt["number"], rt["id"] = data["number"], data["id"]
            return "created project #{} '{}' ({})".format(data["number"], title, data.get("url", ""))
        out.append(Action("project", "create", "project '{}'".format(title), "owner {}; Status field is built in".format(ctx.owner), create))

    # 2. link to the repository
    if found and found["number"] in linked_numbers:
        out.append(Action("project", "skip", "link to " + ctx.full_name, "linked"))
    else:
        def link():
            run_write(["project", "link", str(rt["number"]), "--owner", ctx.owner, "--repo", ctx.name])
            return "linked project #{} to {}".format(rt["number"], ctx.full_name)
        out.append(Action("project", "create", "link to " + ctx.full_name, "", link))

    # 3. fields (Status is built in to every new project)
    existing = field_map(found["number"], ctx.owner) if found else {}
    if found:
        out.append(Action("project", "skip", "field Status", "built-in field"))
    for name, options in fields.items():
        if name in existing:
            have = {o["name"] for o in existing[name].get("options", [])}
            missing = [o for o in options if o not in have]
            if missing:
                out.append(Action("project", "skip", "field " + name,
                                  "exists with its own options, kept (not in it: {})".format(", ".join(missing))))
            else:
                out.append(Action("project", "skip", "field " + name, "exists"))
        else:
            def make(name=name, options=options):
                run_write(["project", "field-create", str(rt["number"]), "--owner", ctx.owner, "--name", name,
                           "--data-type", "SINGLE_SELECT", "--single-select-options", ",".join(options)])
                return "created field {} ({})".format(name, ", ".join(options))
            out.append(Action("project", "create", "field " + name, ", ".join(options), make))

    # 4. issues on the board
    open_issues = ctx.issues("open")
    on_board = set()
    if found:
        data = gh_json(["project", "item-list", str(found["number"]), "--owner", ctx.owner, "--format", "json", "--limit", "1000"]) or {}
        on_board = {(i.get("content") or {}).get("url") for i in data.get("items", [])}
    missing = [i for i in open_issues if i["url"] not in on_board]
    if missing or ("epics" in planner.components and planner.cfg.get("epics")):
        detail = "{} open issues not on the board, plus issues created by this run".format(len(missing))
        out.append(Action("project", "create", "add issues to the board", detail,
                          lambda: add_items(planner, rt, missing)))
    elif found:
        detail = "all {} open issues present".format(len(open_issues)) if open_issues else "no open issues yet"
        out.append(Action("project", "skip", "issues on the board", detail))

    # 5. Board view (REST endpoint; falls back to a manual step)
    has_board = board_view_exists(ctx, found["number"]) if found else False
    if has_board:
        out.append(Action("project", "skip", "Board view", "exists"))
    else:
        out.append(Action("project", "create", "Board view", "REST API; if refused, switch layout in the UI",
                          lambda: create_board_view(ctx, rt)))
    return out


def gh_json_write(args):
    code, out, err = gh(args, write=True)
    if code:
        raise RuntimeError(err or out)
    return json.loads(out)


def run_write(args):
    code, out, err = gh(args, write=True)
    if code:
        raise RuntimeError(err or out)
    return out


def add_items(planner, rt, missing):
    """Add issues to the project and fill Priority / Team / Step from labels and milestone."""
    ctx = planner.ctx
    number = str(rt["number"])
    if not rt.get("id"):
        rt["id"] = (gh_json(["project", "view", number, "--owner", ctx.owner, "--format", "json"]) or {}).get("id")
    fields = field_map(number, ctx.owner)
    todo = [{"url": i["url"], "labels": [l["name"] for l in i.get("labels", [])],
             "milestone": (i.get("milestone") or {}).get("title")} for i in missing]
    seen = {t["url"] for t in todo}
    todo += [c for c in planner.created_issues if c["url"] not in seen]
    added = 0
    for item in todo:
        data = gh_json_write(["project", "item-add", number, "--owner", ctx.owner, "--url", item["url"], "--format", "json"])
        added += 1
        values = {}
        for label in item["labels"]:
            if label in ("P0", "P1", "P2", "P3"):
                values["Priority"] = label
            elif label.startswith("team:"):
                values["Team"] = label.split(":", 1)[1]
        if item.get("milestone"):
            values["Step"] = item["milestone"]
        for field_name, option_name in values.items():
            field = fields.get(field_name)
            option = next((o for o in (field or {}).get("options", []) if o["name"] == option_name), None)
            if field and option and rt.get("id"):
                run_write(["project", "item-edit", "--id", data["id"], "--project-id", rt["id"],
                           "--field-id", field["id"], "--single-select-option-id", option["id"]])
    return "added {} issues to project #{}".format(added, number)


def create_board_view(ctx, rt):
    if ctx.owner_is_org:
        path = "orgs/{}/projectsV2/{}/views".format(ctx.owner, rt["number"])
    else:
        user_id = (gh_json(["api", "users/" + ctx.owner]) or {}).get("id")
        path = "users/{}/projectsV2/{}/views".format(user_id, rt["number"])
    code, out, err = gh(["api", "-X", "POST", path, "-H", "X-GitHub-Api-Version: " + VIEWS_API_VERSION,
                         "-f", "name=Board", "-f", "layout=board"], write=True)
    if code:
        return ("manual step: GitHub refused the view API ({}). Open the project, click the view tab "
                "menu -> Layout -> Board, then group by Status.".format((err or out)[:120]))
    return "created Board view"
