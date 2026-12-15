"""Shared helpers: running commands, the dry-run write guard, plan actions, file edits."""
import json
import os
import re
import subprocess
import time

SKILL_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TEMPLATES = os.path.join(SKILL_DIR, "templates")

MARK_START = "<!-- github-backbone:start -->"
MARK_END = "<!-- github-backbone:end -->"

# Writes are refused unless apply mode turns this off.
DRY_RUN = True
# Extra environment for gh (GH_TOKEN when a non-active account is chosen).
GH_ENV = {}

TRANSIENT = ("connection reset", "eof", "i/o timeout", "tls handshake timeout",
             "http 502", "http 503", "http 504", "timeout awaiting", "something went wrong while executing")


class WriteRefused(Exception):
    pass


def run(cmd, cwd=None, input_text=None, env_extra=None):
    """Run a command, return (exit_code, stdout, stderr). Never raises on failure."""
    env = os.environ.copy()
    env.update(env_extra or {})
    try:
        p = subprocess.run(cmd, cwd=cwd, input=input_text, capture_output=True, text=True, env=env)
        return p.returncode, p.stdout.strip(), p.stderr.strip()
    except FileNotFoundError:
        return 127, "", "command not found: " + cmd[0]


def gh(args, cwd=None, write=False, retry=True, input_text=None):
    """Run gh. Reads are always allowed; writes only when DRY_RUN is off.
    Transient network errors are retried (3 attempts, 1s/2s/4s)."""
    if write and DRY_RUN:
        raise WriteRefused("dry run: refused gh " + " ".join(args))
    attempts = 3 if retry else 1
    code, out, err = 1, "", ""
    for i in range(attempts):
        code, out, err = run(["gh"] + args, cwd=cwd, input_text=input_text, env_extra=GH_ENV)
        if code == 0 or not any(t in err.lower() for t in TRANSIENT):
            break
        if i < attempts - 1:
            time.sleep(2 ** i)
    return code, out, err


def gh_json(args, cwd=None):
    """Run a read-only gh command and parse JSON output. Returns None on any failure."""
    code, out, _ = gh(args, cwd=cwd)
    if code != 0 or not out:
        return None
    try:
        return json.loads(out)
    except ValueError:
        return None


def gh_status(path):
    """GET an API path with --include; return (http_status, body_text). Status 0 means no answer."""
    _, out, err = gh(["api", "--include", path])
    found = re.search(r"HTTP/\S+ (\d{3})", out) or re.search(r"HTTP (\d{3})", err)
    return (int(found.group(1)) if found else 0), out or err


def git(args, cwd, write=False):
    if write and DRY_RUN:
        raise WriteRefused("dry run: refused git " + " ".join(args))
    return run(["git"] + args, cwd=cwd)


class Action:
    """One line of the plan. verb: create | update | skip | manual | blocked."""

    def __init__(self, component, verb, target, detail="", do=None):
        self.component = component
        self.verb = verb
        self.target = target
        self.detail = detail
        self.do = do  # callable run at apply time; returns a short result string

    def line(self):
        detail = "  (" + self.detail + ")" if self.detail else ""
        return "  {:<18} {:<8} {}{}".format("[" + self.component + "]", self.verb, self.target, detail)


# ---------- templates and files ----------

def template(rel_path, values=None):
    """Read a template and replace @@KEY@@ tokens (GitHub's ${{ }} syntax stays untouched)."""
    with open(os.path.join(TEMPLATES, rel_path), encoding="utf-8") as f:
        text = f.read()
    for key, value in (values or {}).items():
        text = text.replace("@@" + key + "@@", value)
    return text


def read(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except (OSError, UnicodeDecodeError):
        return None


def write(path, text):
    if DRY_RUN:
        raise WriteRefused("dry run: refused write " + path)
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def upsert_block(existing, block):
    """Put a marker-delimited block into text. Returns (verb, new_text).
    No text -> create. Markers present -> replace in place. No markers -> append."""
    if existing is None:
        return "create", block.rstrip() + "\n"
    if MARK_START in existing and MARK_END in existing:
        head = existing.split(MARK_START, 1)[0]
        tail = existing.split(MARK_END, 1)[1]
        new = head + block.strip() + tail
        return ("skip" if new == existing else "update"), new
    return "update", existing.rstrip() + "\n\n" + block.strip() + "\n"


def merge_permissions(existing_text, allow, ask):
    """Merge allow/ask rules into a Claude settings JSON text. Returns (verb, new_text, added)."""
    data = {}
    if existing_text:
        data = json.loads(existing_text)  # caller handles invalid JSON
    perms = data.setdefault("permissions", {})
    added = 0
    for key, rules in (("allow", allow), ("ask", ask)):
        current = perms.setdefault(key, [])
        for rule in rules:
            if rule not in current:
                current.append(rule)
                added += 1
    if existing_text is None:
        data = {"$schema": "https://json.schemastore.org/claude-code-settings.json", **data}
        return "create", json.dumps(data, indent=2) + "\n", added
    if added == 0:
        return "skip", existing_text, 0
    return "update", json.dumps(data, indent=2) + "\n", added
