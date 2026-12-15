"""Epics: a parent issue, its sub-issues, and a task list in the epic body."""
from .common import Action, gh, gh_json

TASKS_START = "<!-- github-backbone:tasks:start -->"
TASKS_END = "<!-- github-backbone:tasks:end -->"


def plan_epic(planner, epic):
    ctx = planner.ctx
    issues = {i["title"]: i for i in ctx.issues()}
    title = epic["title"]
    tasks = epic.get("tasks", [])
    current = issues.get(title)
    linked = set()
    out = []
    if current:
        subs = gh_json(["api", "repos/{}/issues/{}/sub_issues?per_page=100".format(ctx.full_name, current["number"])]) or []
        linked = {s["title"] for s in subs}
        out.append(Action("epics", "skip", "#{} {}".format(current["number"], title), "epic exists"))
    else:
        out.append(Action("epics", "create", title, "epic, labels: " + ", ".join(epic.get("labels", ["epic"]))))
    changed = not current
    for task in tasks:
        found = issues.get(task["title"])
        if found and task["title"] in linked:
            out.append(Action("epics", "skip", "  #{} {}".format(found["number"], task["title"]), "sub-issue exists"))
        elif found:
            out.append(Action("epics", "update", "  #{} {}".format(found["number"], task["title"]), "link as sub-issue"))
            changed = True
        else:
            out.append(Action("epics", "create", "  " + task["title"], "sub-issue"))
            changed = True
    if changed:
        out.append(Action("epics", "update", "  task list in epic body", "checklist of sub-issues"))
    # One callable does the whole epic, in order, at apply time.
    out[0].do = (lambda: sync_epic(planner, epic, issues)) if changed else None
    return out


def sync_epic(planner, epic, issues):
    ctx = planner.ctx
    repo = ctx.full_name
    labels_now = {l["name"].lower() for l in (gh_json(["label", "list", "-R", repo, "--limit", "1000", "--json", "name"]) or [])}
    milestones_now = {m["title"] for m in (gh_json(["api", "repos/{}/milestones?state=all&per_page=100".format(repo)]) or [])}
    skipped = set()

    def ensure(item, body_extra=""):
        found = issues.get(item["title"])
        if found:
            return found["number"], found.get("state", "OPEN")
        labels = [l for l in item.get("labels", []) if l.lower() in labels_now]
        skipped.update(l for l in item.get("labels", []) if l.lower() not in labels_now)
        args = ["issue", "create", "-R", repo, "--title", item["title"], "--body", (item.get("body", "") + body_extra).strip() or " "]
        for l in labels:
            args += ["--label", l]
        if item.get("milestone") in milestones_now:
            args += ["--milestone", item["milestone"]]
        code, out, err = gh(args, write=True, retry=False)  # no retry: a retry could open a duplicate
        if code:
            raise RuntimeError("could not create issue '{}': {}".format(item["title"], err or out))
        url = out.strip().splitlines()[-1]
        number = int(url.rstrip("/").split("/")[-1])
        issues[item["title"]] = {"number": number, "title": item["title"], "url": url, "state": "OPEN"}
        planner.created_issues.append({"url": url, "labels": labels, "milestone": item.get("milestone")})
        return number, "OPEN"

    epic_item = dict(epic, labels=epic.get("labels", ["epic"]))
    epic_number, _ = ensure(epic_item)
    subs = gh_json(["api", "repos/{}/issues/{}/sub_issues?per_page=100".format(repo, epic_number)]) or []
    linked = {s["number"] for s in subs}
    lines = []
    for task in epic.get("tasks", []):
        task = dict(task)
        task.setdefault("milestone", epic.get("milestone"))
        number, state = ensure(task, "\n\nPart of #{}".format(epic_number))
        if number not in linked:
            issue_id = gh_json(["api", "repos/{}/issues/{}".format(repo, number)])["id"]
            # sub_issue_id is the issue's numeric id (not its number); -F sends it as an integer.
            code, out, err = gh(["api", "-X", "POST", "repos/{}/issues/{}/sub_issues".format(repo, epic_number),
                                 "-F", "sub_issue_id={}".format(issue_id)], write=True)
            if code:
                raise RuntimeError("could not link #{} to #{}: {}".format(number, epic_number, err or out))
        lines.append("- [{}] #{}".format("x" if state == "CLOSED" else " ", number))

    block = "{}\n### Tasks\n\n{}\n{}".format(TASKS_START, "\n".join(lines), TASKS_END)
    body = (gh_json(["issue", "view", str(epic_number), "-R", repo, "--json", "body"]) or {}).get("body", "")
    if TASKS_START in body and TASKS_END in body:
        new_body = body.split(TASKS_START, 1)[0] + block + body.split(TASKS_END, 1)[1]
    else:
        new_body = body.rstrip() + "\n\n" + block + "\n"
    if new_body != body:
        code, out, err = gh(["issue", "edit", str(epic_number), "-R", repo, "--body-file", "-"], write=True, input_text=new_body)
        if code:
            raise RuntimeError(err or out)
    note = "; labels not found and skipped: " + ", ".join(sorted(skipped)) if skipped else ""
    return "epic #{} synced with {} sub-issues{}".format(epic_number, len(lines), note)
