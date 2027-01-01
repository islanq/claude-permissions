"""Pass an agent's request for more access to the user, and save the answer.

    python permission_broker.py why <folder> --edit <path> --run "<command>"
    python permission_broker.py explain <request.json> --project <folder>
    python permission_broker.py ask <request.json> --project <folder>

"why" and "explain" only read. "ask" opens a window that explains each change,
and saves only what the user checks there. There is deliberately no option to
answer in another way, because the caller is an agent and not the user.
"""

import argparse
import copy
import hashlib
import json
import os
import posixpath
import re
import shutil
import sys
import tempfile
import time

from datetime import datetime
from pathlib import Path

import project_permissions as rules


FORMAT = "claude-permission-manager/request"
MAX_CHANGES = 10
MAX_REQUEST_SIZE = 100_000

# How long the window waits, in seconds. Claude's commands can run for ten
# minutes at most.
WAIT = 540

STATUSES = (
    "approved", "partly approved", "declined", "no answer",
    "nothing to change", "refused", "could not ask", "not saved"
)

# The same places as in the app, so that it finds these backups.
BACKUP_LIMIT = 10
BACKUP_TIME = "%Y%m%d-%H%M%S-%f"

# Text that starts a second command, or sends output to a file.
SECOND_COMMAND = re.compile(r"[;&|`<>\r\n]|\$\(")

# Options after which a program runs the text that follows.
CODE_OPTIONS = re.compile(
    r"-c|-e|-p|-r|/c|/k|-en?c?\w*|-comm?a?n?d?|--eval|--print|-lc", re.I
)

# The app's icon as PNG files. They are copied here from claude_icons.py in
# the app, because this script also works without the app.
ICONS = {
    16: (
        "iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAYAAAAf8/9hAAAAZElEQVR4nGNgAAJ5Jf"
        "VUIL4GxP+JxCC1qQxImonViI5TGUi0GcMlDMgCF0vy/v/vagDTxBpCXQPIwdQ14NgC"
        "t/+fDvqhYJAY/QwY+DCI29j8P//abLwYpIbqBlCclCnLTJRmZwAPC5HKEU0mJAAAAA"
        "BJRU5ErkJggg=="
    ),
    32: (
        "iVBORw0KGgoAAAANSUhEUgAAACAAAAAgCAYAAABzenr0AAAA30lEQVR4nGNgQALySu"
        "pyQNwJxJeB+BcQ/6cS/gU1E2S2HAM2AJRIobKl+ByTgs1yWluMjlOQg50ePscWEnIM"
        "0Hiht+Uw3MkATRwD5YDLDLiCv8TT8//bpsr//7sawBjEBolROxoYcEkiW47sCGqHwu"
        "B1AJ2iALcD6IVHHTB4HZAfZ/b/4Rbv/58O+uHFIDUgtVR3ADGWIzti+DlgwKNgwBPh"
        "qAMG3AG2acH/M49P+p9/bTZFGGQGyCySHUANy5EdMagdgLVJRqco+DUoGqUD3iwf2I"
        "7JgHfNBkXndCC75wB2REQP/qPxXgAAAABJRU5ErkJggg=="
    ),
    48: (
        "iVBORw0KGgoAAAANSUhEUgAAADAAAAAwCAYAAABXAvmHAAABS0lEQVR4nO2aMQ6CMB"
        "SGuYmJiyMHIPEEhguY4AEYvICJLi46MLno5hlYHD0Aq2dwbtxrXwKGNCUtRHjvQUm+"
        "AQ32/8qrJH0EQcMxmy8iRaYoFEIhB0aUY0OGqCmnKXioyBEC24BMoS18QiCojYRzeL"
        "NEWTbYodoS1gUo1ryNvP5vgx2mKxEIZASCdCUDgYJAkK4UIOD0kLpv1vJz3El5OvyA"
        "c/gcUUAEruHrwXUwJZwE9JnXge+9QJ8C7EuokiC4iN0FqOIFsPEC2ExH4LpfyvdjJc"
        "UzbgVcA9eiCkCAtsF1+pJwEugy86Y74QUmW0KVBNtFTBkvgI0XwGY6AvE5lWlxkdvX"
        "rVdgDBjrrwLwg30H13GVcBIYYuZNd8ILcCkhp81dootYjGJ7nX2Dg3eLiX2TbxRtVv"
        "aNbmYS5vBaOVFcE/aXPTQRFq/bfAF0GA+pdgh2zQAAAABJRU5ErkJggg=="
    ),
}

# Claude must not get at its own rules, or at programs that git starts.
OWN_SETTINGS = {".claude", ".git"}


class NoWindow(Exception):
    """The user cannot be asked, for example without a display."""


def user_folder():
    override = os.environ.get("CLAUDE_CONFIG_DIR")
    return Path(override).resolve() if override else Path.home() / ".claude"


def one_line(text, maximum):
    """Keep text from an agent short, and on one line."""

    text = " ".join(
        "".join(char if char.isprintable() else " " for char in text).split()
    )
    text = rules.hide_secrets(text)
    return text if len(text) <= maximum else text[:maximum] + "..."


# --------------------------------------------------------------------- Request

def read_request(file):
    """Return a request. Raises ValueError or OSError if it is not usable."""

    path = Path(file)

    if path.stat().st_size > MAX_REQUEST_SIZE:
        raise ValueError("The request is too long.")

    data = json.loads(
        path.read_text("utf-8"), object_pairs_hook=rules.unique_keys
    )

    if not isinstance(data, dict):
        raise ValueError("The request must be one JSON object.")
    if data.get("format") != FORMAT or data.get("version") != 1:
        raise ValueError(f'"format" must be "{FORMAT}" and "version" 1.')

    check_names(data, {"format", "version", "from", "task", "changes"}, "")

    for name in ("from", "task"):
        check_text(data.get(name), f'"{name}"')

    changes = data.get("changes")

    if not isinstance(changes, list) or not 1 <= len(changes) <= MAX_CHANGES:
        raise ValueError(f'"changes" must list 1 to {MAX_CHANGES} changes.')

    seen = []

    for number, change in enumerate(changes, 1):
        if not isinstance(change, dict):
            raise ValueError(f"Change {number} must be an object.")

        names = {"change", "list", "value", "reason"}

        if change.get("change") == "remove":
            names.add("scope")
        elif change.get("change") != "add":
            raise ValueError(f'Change {number}: "change" must be "add" or '
                             '"remove".')

        check_names(change, names, f"Change {number}: ")

        for name in names:
            check_text(change.get(name), f'Change {number}: "{name}"')

        key = [change["change"], change["list"], change["value"],
               change.get("scope")]

        if key in seen:
            raise ValueError(f"Change {number} is listed twice.")

        seen.append(key)

    return data


def check_names(data, known, start):
    for name in sorted(data.keys() - known):
        raise ValueError(f"{start}{one_line(name, 40)} is not part of a "
                         "request. Remove it.")


def check_text(value, name):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be text.")


# ------------------------------------------------------------- What rules mean

def without_ending(details):
    return re.sub(r"(/\*\*?|/)$", "", details)


def describe_place(details):
    """Name the files that a rule covers."""

    plain = without_ending(details)
    anywhere = re.fullmatch(r"(?://?|~/)?\*\*/([^*?/]+)", plain)

    if anywhere:
        return f"everything named {anywhere[1]}, in any folder"

    name = plain.removeprefix("/") if not plain.startswith("//") else plain
    name = name or "the whole project"
    return name if plain == details else (
        f"{name} and everything in it" if plain else name
    )


def full_path(details):
    """Return the real path of a rule that starts with //."""

    path = without_ending(details)[1:]

    if os.name == "nt":
        letter = re.match(r"/([A-Za-z])(?=/|$)", path)
        return f"{letter[1]}:/{path[3:]}" if letter else "/" + path

    return path


def sample_path(details, base, project):
    """Return one path that a rule covers, to compare it with other rules."""

    if details.startswith("//"):
        start, rest = "", details[1:]
    elif details.startswith("~/"):
        start, rest = rules.slashed(Path.home()), details[1:]
    elif details.startswith("/"):
        start, rest = rules.slashed(base), details
    else:
        start = rules.slashed(project)
        rest = "/" + details.removeprefix("./")

    rest = re.sub(r"\*+", "any-name-~", rest).replace("?", "~")
    return start.rstrip("/") + rest


def command_regex(details):
    """Return a pattern for the commands that a rule matches."""

    if details is None:
        return re.compile(".*", re.DOTALL)

    text = re.sub(r":\*$", " *", details)
    optional = text.endswith(" *")
    parts = (text[:-2] if optional else text).split("*")
    pattern = ".*".join(map(re.escape, parts))
    return re.compile(
        pattern + (r"(?:\s.*)?" if optional else ""), re.DOTALL
    )


def strongest_rule(files, project, tool, details, base):
    """Return the (state, rule, scope) that decides, or None."""

    if tool in ("Read", "Edit"):
        if details is None:
            return None

        return rules.Review(project, None, files).access(
            tool, sample_path(details, base, project)
        )

    command = re.sub(r"(:\*| \*)$", "", details or "")

    for wanted in ("deny", "ask", "allow"):
        for file in files:
            for state, rule in file.rules:
                other, other_details = rules.split_rule(rule)

                if state == wanted and other == tool and (
                    command_regex(other_details).fullmatch(command)
                    if tool in rules.SHELLS else
                    other_details in (None, details)
                ):
                    return state, rule, file.scope

    return None


def shows_records(text):
    return any(word.lower() in text.lower() for word in rules.RECORD_WORDS)


def judge_command(tool, details):
    """Return (problem, effect, reasons to take care) for a new command."""

    if details is None:
        return "It allows every command. Name the exact one.", None, None
    if SECOND_COMMAND.search(details):
        return ("It holds more than one command, or writes to a file. Ask "
                "for each command on its own."), None, None

    words = re.sub(r":\*$", " *", details).split()
    # A program can also be named by its full path.
    words[0] = re.split(r"[/\\]", words[0])[-1]
    command = " ".join(words)
    risk = rules.command_risk(command)
    care = []

    if "=" in words[0]:
        return "Start with the program, not with a variable.", None, None

    if risk and risk.startswith("This "):
        care.append(risk)
    elif risk:
        return f"{risk} Name the exact command.", None, None

    if any(command.lower().startswith(name.lower() + " ")
           for name in rules.RUNS_ANYTHING):
        if any(CODE_OPTIONS.fullmatch(word) for word in words[1:]):
            if "*" in details:
                return ("It runs any code that is put in place of the *. "
                        "Name the exact command."), None, None

            care.append("The command holds program code. Read it first.")
        elif "*" in details:
            care.append(f"{words[0]} can run any code, and the * leaves open "
                        "what follows.")

    if shows_records(details):
        care.append("It can show private Windows records, such as event logs "
                    "and crash history.")

    effect = "Claude can run this command without asking."

    if "*" in details:
        effect = ("Claude can run every command of this form without asking. "
                  "The * stands for any text.")

    return None, (
        f"{effect} It runs with your rights, and rules about files don't "
        "limit it."
    ), care


def judge_edit(details, project, state):
    """Return (problem, effect, reasons to take care) for a file rule."""

    care = []
    outside = details.startswith("//")

    if outside:
        path = full_path(details)

        if ".." in path.split("/") or "\\" in details:
            return "Write the full path with forward slashes.", None, None
        if rules.is_network(path) or re.search(r"[*?\[\]]", path):
            return "Name one folder on this computer.", None, None
        if rules.is_broad(path) or rules.same_or_inside(Path.home(), path):
            return "A whole drive or home folder is too broad.", None, None
        if os.name != "nt" and path.count("/") < 2:
            return "A whole top folder, such as /etc, is too broad.", \
                None, None

        care.append("This place is outside the project.")
        parts = path.split("/")
    else:
        problem = rules.rule_problem(f"Edit({details})", "allow")

        if problem:
            return f"{problem.capitalize()}.", None, None

        parts = without_ending(details).split("/")

    names = {part.lower() for part in parts}
    whole = not outside and not without_ending(details)

    if state == "allow":
        if names & OWN_SETTINGS or not whole and any(
            rules.rule_regex("allow", details, project, project).fullmatch(
                f"{rules.slashed(project)}/{own}"
            ) for own in (".claude/settings.json", ".git/config")
        ):
            return ("It covers Claude's own settings or git's own files, "
                    "which an agent cannot ask for."), None, None
        if names & rules.SENSITIVE_OUTSIDE:
            return "It holds passwords or keys.", None, None

    if whole:
        care.append("This is the whole project, including its settings and "
                    "automatic builds.")
    elif names & rules.SENSITIVE_NAMES:
        care.append("Changes here can affect automatic builds or programs "
                    "that start by themselves.")

    if rules.secret_kind(parts[-1]) is not None:
        care.append("Its name often means passwords or keys.")

    place = describe_place(details)

    if state == "ask":
        return None, f"Claude asks each time before it changes {place}.", []

    return None, (
        f"Claude can create, change and empty files in {place} without "
        "asking."
    ), care


def judge_folder(folder, project):
    problem = rules.folder_problem(folder, str(project))

    if problem:
        return f"{problem.capitalize()}.", None, None

    target = os.path.normpath(os.path.join(project, folder))
    names = {part.lower() for part in re.split(r"[/\\]", target)}

    if names & (rules.SENSITIVE_OUTSIDE | OWN_SETTINGS):
        return "It holds settings, passwords or keys.", None, None

    care = []

    if rules.is_network(target):
        care.append("This folder is on the network, so others may use it.")
    if rules.same_or_inside(project, target):
        care.append("It gives access to every folder next to the project.")

    return None, (
        f"Claude can read everything in {target} without asking, and works "
        "there as if it were part of the project."
    ), care


def judge_addition(where, value, project):
    if where == rules.FOLDERS:
        return judge_folder(value, project)

    if where not in ("allow", "ask"):
        return (f'Only "allow", "ask" and "{rules.FOLDERS}" can be added to. '
                "The user changes other settings in Claude Permission "
                "Manager."), None, None

    if rules.SECRET_TEXT.search(value):
        return "It seems to hold a password or key.", None, None
    if not value.isprintable():
        return "It has unusual characters.", None, None

    tool, details = rules.split_rule(value)

    if tool == "Edit" or tool == "Read" and where == "ask":
        if not details:
            return "Add a path, such as Edit(/src/**).", None, None

        problem, effect, care = judge_edit(details, project, where)

        if tool == "Read" and effect:
            effect = effect.replace("changes", "reads")

        return problem, effect, care

    if where == "ask":
        return "Only Read(...) and Edit(...) can be added to ask.", None, None

    if tool == "Read":
        return ("Claude can already read inside the project. For another "
                f'folder, add it to "{rules.FOLDERS}". If a rule blocks '
                "reading, ask to remove that rule."), None, None

    if tool in ("Bash", "PowerShell"):
        return judge_command(tool, details)

    if value == "WebSearch":
        return None, "Claude can search the web without asking.", []

    site = re.fullmatch(r"WebFetch\(domain:((?:\*\.)?[\w-]+(?:\.[\w-]+)+)\)",
                        value)

    if site:
        return None, (
            f"Claude can open pages on {site[1]} without asking."
        ), ["A page can hold text that tries to mislead Claude, and an "
            "address can carry information out."]

    if re.fullmatch(r"mcp__[\w-]+?__[\w-]+", value):
        return None, (
            "Claude can use this tool of a connected service without asking."
        ), ["What it can do depends on that service. Allow it only if you "
            "know the tool."]

    return ("It is too wide, or not something an agent can ask for. Name one "
            "file place, command, website or tool."), None, None


def protects_settings(rule):
    """Tell whether a rule guards places that hold settings or keys."""

    tool, details = rules.split_rule(rule)
    names = set(re.split(r"[/\\]", (details or "").lower()))
    return tool in ("Read", "Edit") and bool(
        names & (OWN_SETTINGS | rules.SENSITIVE_OUTSIDE)
        or {".claude.json", "settings.json", "settings.local.json"} & names
    )


def judge_removal(where, value, scope):
    """Return (effect, reasons to take care)."""

    tool, details = rules.split_rule(value)
    care = []

    if tool in ("Read", "Edit") and details:
        action = {"Read": "reads", "Edit": "changes"}[tool]
        place = describe_place(details)

        if rules.secret_kind(
            posixpath.basename(without_ending(details)).replace("*", "x")
        ) is not None or rules.secret_kind(
            posixpath.basename(without_ending(details)).lstrip("*")
        ) is not None:
            care.append("Its name often means passwords or keys. What Claude "
                        "reads becomes part of the conversation.")

        thing = f"it {action} {place}"
        blocked = "read or change" if tool == "Read" else "change"
        lifted = f"Claude is no longer blocked: it can {blocked} {place}."
    else:
        shown = rules.hide_secrets(details or f"anything with {tool}")
        thing = f"it uses {shown}"
        lifted = f"Claude is no longer blocked: it can use {shown}."

    if shows_records(value):
        care.append("It protects private Windows records, such as event logs "
                    "and crash history.")

    if scope == "Global":
        care.append("This rule protects all your projects, not only this "
                    "one.")
    elif scope == "Shared":
        care.append("This changes a file that everybody who works on the "
                    "project shares.")

    if where == "ask":
        return (f"Claude no longer always asks before {thing}. Other rules "
                "and the permission mode then decide."), care

    return (f"{lifted} It normally asks before it changes files or runs "
            "commands, unless another rule or the permission mode allows "
            "it."), care


# ------------------------------------------------------------------------ Plan

class Settings:
    """One settings file, as it was when the user was asked."""

    def __init__(self, scope, path, base):
        self.path = path
        self.file = rules.SettingsFile(scope, path, base)
        self.raw = path.read_bytes() if path.exists() else None
        self.data = {}

        if not self.file.problem and self.raw is not None:
            self.data = json.loads(self.raw.decode("utf-8-sig"))

    def changed(self, changes):
        """Return the data with these changes."""

        data = copy.deepcopy(self.data)
        permissions = data.setdefault("permissions", {})

        for change in changes:
            values = permissions.setdefault(change["list"], [])

            if change["change"] == "add":
                values.append(change["value"])
            else:
                values[:] = [
                    value for value in values if value != change["value"]
                ]

        return data


class Plan:
    """What a request would change, in words for the user."""

    def __init__(self, project, request):
        self.project = Path(project)
        self.sender = one_line(request["from"], 80)
        self.task = one_line(request["task"], 500)
        user = user_folder()
        folder = self.project / ".claude"
        self.settings = {
            scope: Settings(scope, path, base) for scope, path, base in (
                ("Global", user / "settings.json", user),
                ("Shared", folder / "settings.json", self.project),
                ("Personal", folder / "settings.local.json", self.project)
            )
        }
        self.problems = [
            f"{scope} settings: {settings.file.problem}"
            for scope, settings in self.settings.items()
            if settings.file.problem
        ]
        self.already = []
        self.changes = []

        for change in request["changes"]:
            self.examine(change)

        everything = range(len(self.changes))

        for index in everything:
            stronger = self.still_blocked(index, everything)

            if stronger:
                self.changes[index]["no_effect_yet"] = stronger

    def examine(self, change):
        value, where = change["value"], change["list"]
        scope = change.get("scope", "Personal")
        shown = one_line(value, 200)

        def refuse(why):
            self.problems.append(f"{shown}: {why}")

        if change["change"] == "remove":
            settings = self.settings.get(scope)

            if not settings:
                return refuse('"scope" must be Global, Shared or Personal.')
            if where not in ("ask", "deny"):
                return refuse('Rules can only be removed from "ask" and '
                              '"deny".')
            if (where, value) not in settings.file.rules:
                return refuse(f"There is no such rule in {where} in the "
                              f"{scope} settings.")

            if protects_settings(value):
                return refuse("It protects Claude's own settings or a key "
                              "folder, which an agent cannot ask for.")

            effect, care = judge_removal(where, value, scope)
        else:
            settings = self.settings[scope]
            problem, effect, care = judge_addition(where, value, self.project)

            if problem:
                return refuse(problem)

            if (where, value) in settings.file.rules or (
                where == rules.FOLDERS and value in settings.file.folders
            ):
                self.already.append(value)
                return None

        self.changes.append({
            "change": change["change"], "list": where, "value": value,
            "scope": scope, "effect": effect, "take_care": care,
            "saved_in": str(settings.path),
            "creates_file": settings.raw is None,
            "reason": one_line(change["reason"], 300)
        })
        return None

    def still_blocked(self, index, chosen):
        """Say which rule still stops this change from working, or None."""

        change = self.changes[index]
        chosen = [self.changes[number] for number in chosen]
        files = []

        for scope, settings in self.settings.items():
            file = copy.copy(settings.file)
            file.rules = list(file.rules)

            for other in chosen:
                if other["scope"] != scope or other["list"] == rules.FOLDERS:
                    continue

                pair = other["list"], other["value"]

                if other["change"] == "add":
                    file.rules.append(pair)
                else:
                    file.rules = [rule for rule in file.rules if rule != pair]

            files.append(file)

        base = self.settings[change["scope"]].file.base

        if change["list"] == rules.FOLDERS:
            target = os.path.normpath(
                os.path.join(self.project, change["value"])
            )
            tool, details = "Read", f"/{rules.slashed(target)}/**"
        else:
            tool, details = rules.split_rule(change["value"])

        found = strongest_rule(files, self.project, tool, details, base)

        if not found or found[0] == "allow" or change["change"] == "add" and \
                found[:2] == (change["list"], change["value"]):
            return None

        # An ask rule that was asked for is meant to stay.
        if any(other["change"] == "add" and found[:2] == (
            other["list"], other["value"]
        ) for other in chosen):
            return None

        state, rule, scope = found
        verb = "blocks this" if state == "deny" else "makes Claude ask first"
        return (f"{rules.hide_secrets(rule)} in the {scope} settings still "
                f"{verb}.")

    def describe(self):
        return {
            "status": "refused" if self.problems else "ready",
            "project": str(self.project),
            "problems": self.problems,
            "already_set": self.already,
            "changes": self.changes,
        }


# ------------------------------------------------------------------------ Save

def check_destination(path):
    for item in (path.parent, path):
        if item.is_symlink() or item.is_junction() or item.resolve() != item:
            raise ValueError(f"{path} is behind a link, which is not "
                             "supported.")


def backup_folder(path):
    digest = hashlib.sha256(str(path).encode("utf-8")).hexdigest()[:10]
    name = path.parent.parent.name or "root"
    return user_folder() / "permission-manager-backups" / f"{name}-{digest}"


def back_up(path):
    """Copy a settings file to where the app keeps its copies."""

    folder = backup_folder(path)
    folder.mkdir(parents=True, exist_ok=True)

    if path.exists():
        stamp = datetime.now().strftime(BACKUP_TIME)
        shutil.copy2(path, folder / f"{path.name}.{stamp}.bak")

        for old in sorted(folder.glob("*.bak"))[:-BACKUP_LIMIT]:
            old.unlink()


def record_save(path):
    """Tell the app when this was saved, for its restart reminder."""

    file = backup_folder(path) / "saved.json"

    try:
        restart = json.loads(file.read_text("utf-8")).get("restart")
    except (OSError, ValueError, AttributeError):
        restart = None

    try:
        file.write_text(json.dumps(
            {"time": time.time(), "restart": restart}
        ), "utf-8")
    except OSError:
        pass        # The settings are saved. Only the reminder is lost.


def write_settings(path, raw):
    """Replace a settings file in one step."""

    path.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as file:
        temporary = Path(file.name)
        file.write(raw)
        file.flush()
        os.fsync(file.fileno())

    try:
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def save(plan, chosen):
    """Save the chosen changes, or none of them if anything goes wrong."""

    work = []

    for scope, settings in plan.settings.items():
        changes = [plan.changes[index] for index in chosen
                   if plan.changes[index]["scope"] == scope]

        if changes:
            text = json.dumps(
                settings.changed(changes), indent=2, ensure_ascii=False
            )
            work.append((settings, (text + "\n").encode("utf-8")))

    for settings, _ in work:
        check_destination(settings.path)
        current = settings.path.read_bytes() if settings.path.exists() \
            else None

        if current != settings.raw:
            raise ValueError("The settings changed while the user was asked. "
                             "Ask again.")

    done = []

    try:
        for settings, raw in work:
            back_up(settings.path)
            write_settings(settings.path, raw)
            done.append(settings)
    except OSError:
        for settings in done:
            if settings.raw is None:
                settings.path.unlink()
            else:
                write_settings(settings.path, settings.raw)

        raise

    for settings in done:
        record_save(settings.path)


# ---------------------------------------------------------------------- Window

# The app's colors.
PALETTES = {
    "Light": {
        "window": "#F0F0F0", "field": "#FFFFFF", "text": "#000000",
        "muted": "#5B6472", "border": "#C4C8CE", "edge": "#767D87",
        "button": "#E3E5E8", "hover": "#D5D9DE", "selected": "#0A64C2",
        "primary_hover": "#084F9A", "selected_text": "#FFFFFF",
        "ask": "#8A5700",
    },
    "Dark": {
        "window": "#1F2227", "field": "#17191D", "text": "#E6E8EB",
        "muted": "#A0A7B2", "border": "#3D434C", "edge": "#77808C",
        "button": "#2F343B", "hover": "#3B424B", "selected": "#2A5EA8",
        "primary_hover": "#3569B5", "selected_text": "#FFFFFF",
        "ask": "#F2C14E",
    },
}
UI_FONT, MONO_FONT = ("Segoe UI", "Consolas") if os.name == "nt" else (
    "DejaVu Sans", "DejaVu Sans Mono"
)
TEXT_WIDTH = 600


def chosen_palette():
    """Follow the appearance that the user chose in the app."""

    try:
        theme = json.loads((user_folder() / "permission-manager.json")
                           .read_text("utf-8")).get("theme")
    except (OSError, ValueError, AttributeError):
        theme = None

    if theme not in PALETTES:
        theme = "Dark" if system_is_dark() else "Light"

    return PALETTES[theme]


def system_is_dark():
    if os.name != "nt":
        return False

    import winreg

    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
        ) as key:
            return winreg.QueryValueEx(key, "AppsUseLightTheme")[0] == 0
    except OSError:
        return False


def change_title(change):
    value = rules.hide_secrets(change["value"])

    if change["list"] == rules.FOLDERS:
        return "Open another folder to Claude"
    if change["change"] == "remove":
        what = {"Read": "reading files", "Edit": "changing files",
                "Bash": "a command", "PowerShell": "a command"}.get(
            rules.split_rule(value)[0], "a tool"
        )
        return f"Remove a block on {what}" if change["list"] == "deny" \
            else f"Stop always asking before {what}"
    if change["list"] == "ask":
        return "Ask first"

    return {
        "Edit": "Change files without asking",
        "Bash": "Run a command without asking",
        "PowerShell": "Run a command without asking",
        "WebSearch": "Search the web without asking",
        "WebFetch": "Open a website without asking",
    }.get(rules.split_rule(value)[0], "Use a connected service without asking")


class ConsentWindow:
    """Shows a plan. "answer" is a list of numbers, or None without one."""

    def __init__(self, plan, wait):
        import tkinter as tk

        self.tk = tk
        self.colors = chosen_palette()
        self.answer = None
        self.boxes = []

        try:
            self.root = tk.Tk()
        except tk.TclError as error:
            raise NoWindow(str(error)) from error

        root = self.root
        self.pictures = self.draw_box(False), self.draw_box(True)
        self.checked = [tk.BooleanVar(root, False) for _ in plan.changes]
        root.title("Claude asks for more access")
        self.icons = self.show_icon()
        root.configure(bg=self.colors["window"], padx=22, pady=18)
        root.resizable(False, False)

        self.label(root, "An agent asks for more access", size=15,
                   bold=True).pack(anchor="w")
        self.label(root, f"Project: {plan.project}", "muted").pack(
            anchor="w", pady=(2, 10)
        )
        self.label(root, f"{plan.sender} says it needs this for: "
                         f"{plan.task}").pack(anchor="w", pady=(0, 12))
        self.label(
            root, "Check only what you want to allow. If you are unsure, "
                  "leave it unchecked: Claude can go on asking you.", "muted"
        ).pack(anchor="w", pady=(0, 8))

        footer = tk.Frame(root, bg=self.colors["window"])
        footer.pack(side="bottom", fill="x")
        self.create_footer(footer, wait)
        self.create_list(root, plan.changes)

        root.protocol("WM_DELETE_WINDOW", self.decline)
        root.bind("<Escape>", lambda event: self.decline())
        self.timer = root.after(int(wait * 1000), self.close)

        root.update_idletasks()
        root.geometry("+{}+{}".format(
            max((root.winfo_screenwidth() - root.winfo_reqwidth()) // 2, 0),
            max((root.winfo_screenheight() - root.winfo_reqheight()) // 3, 0)
        ))
        # It opens behind other windows otherwise, and nobody notices it.
        root.attributes("-topmost", True)
        root.lift()
        self.refuse.focus_set()

    def show_icon(self):
        """Use the app's icon instead of Tk's feather."""

        if os.name == "nt":
            # Otherwise the taskbar shows Python's icon.
            import ctypes

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
                "claude-permission-manager"
            )

        images = [
            self.tk.PhotoImage(master=self.root, data=data)
            for data in ICONS.values()
        ]
        self.root.iconphoto(True, *images)
        return images           # Tk forgets images that nobody holds.

    def draw_box(self, checked, size=17):
        """Draw a checkbox, because Tk's own is hard to see in the dark."""

        colors = self.colors
        picture = self.tk.PhotoImage(master=self.root, width=size + 9,
                                     height=size)
        edge = colors["selected" if checked else "edge"]
        picture.put(edge, to=(0, 0, size, size))
        picture.put(edge if checked else colors["field"],
                    to=(1, 1, size - 1, size - 1))

        if checked:
            for x, y in ((4, 8), (5, 9), (6, 10), (7, 9), (8, 8), (9, 7),
                         (10, 6), (11, 5), (12, 4)):
                picture.put(colors["selected_text"], to=(x, y, x + 1, y + 3))

        return picture

    def label(self, parent, text, color="text", size=10, bold=False,
              mono=False, width=TEXT_WIDTH):
        return self.tk.Label(
            parent, text=text, bg=parent.cget("bg"), fg=self.colors[color],
            font=(MONO_FONT if mono else UI_FONT, size,
                  "bold" if bold else "normal"),
            justify="left", wraplength=width
        )

    def button(self, parent, text, command, main=False):
        colors = self.colors
        back = colors["selected"] if main else colors["button"]
        front = colors["selected_text"] if main else colors["text"]
        return self.tk.Button(
            parent, text=text, command=command, bg=back, fg=front,
            activebackground=colors["primary_hover" if main else "hover"],
            activeforeground=front, disabledforeground=colors["muted"],
            font=(UI_FONT, 10, "bold" if main else "normal"),
            relief="flat", borderwidth=0, padx=16, pady=7,
            highlightthickness=2, highlightbackground=colors["window"],
            highlightcolor=colors["text"]
        )

    def create_list(self, root, changes):
        tk, colors = self.tk, self.colors
        frame = tk.Frame(root, bg=colors["border"], padx=1, pady=1)
        frame.pack(fill="both", expand=True)
        canvas = tk.Canvas(frame, bg=colors["field"], highlightthickness=0)
        canvas.pack(side="left", fill="both", expand=True)
        inside = tk.Frame(canvas, bg=colors["field"], padx=14, pady=4)
        canvas.create_window(0, 0, anchor="nw", window=inside)

        for index, change in enumerate(changes):
            if index:
                tk.Frame(inside, bg=colors["border"], height=1).pack(fill="x")

            self.create_change(inside, index, change)

        inside.update_idletasks()
        height = inside.winfo_reqheight()
        limit = int(root.winfo_screenheight() * 0.42)
        canvas.configure(
            width=inside.winfo_reqwidth(), height=min(height, limit),
            scrollregion=(0, 0, inside.winfo_reqwidth(), height)
        )

        if height > limit:
            bar = tk.Scrollbar(frame, command=canvas.yview)
            bar.pack(side="right", fill="y")
            canvas.configure(yscrollcommand=bar.set)

            def scroll(event):
                up = event.num == 4 or event.delta > 0
                canvas.yview_scroll(-2 if up else 2, "units")

            for name in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
                root.bind_all(name, scroll)

    def create_change(self, parent, index, change):
        tk, colors = self.tk, self.colors
        row = tk.Frame(parent, bg=colors["field"], pady=10)
        row.pack(fill="x")
        box = tk.Checkbutton(
            row, text=change_title(change), variable=self.checked[index],
            command=self.update_button, bg=colors["field"], fg=colors["text"],
            activebackground=colors["field"], activeforeground=colors["text"],
            selectcolor=colors["field"], indicatoron=False,
            image=self.pictures[0], selectimage=self.pictures[1],
            compound="left", relief="flat", offrelief="flat", overrelief="",
            borderwidth=0, font=(UI_FONT, 11, "bold"),
            highlightthickness=1, highlightbackground=colors["field"],
            highlightcolor=colors["text"], anchor="w", padx=0
        )
        box.pack(anchor="w")
        self.boxes.append(box)

        lines = [
            (rules.hide_secrets(change["value"]), "text", True),
            (change["effect"], "text", False),
            *((f"Take care: {why}", "ask", False)
              for why in change["take_care"]),
        ]

        if "no_effect_yet" in change:
            lines.append((f"This alone changes nothing: "
                          f"{change['no_effect_yet']}", "ask", False))

        lines += [
            (f"The agent says: {change['reason']}", "muted", False),
            (f"{change['scope']} settings: {change['saved_in']}"
             + (" (will be created)" if change["creates_file"] else ""),
             "muted", False),
        ]

        for text, color, mono in lines:
            self.label(row, text, color, mono=mono, width=TEXT_WIDTH - 50) \
                .pack(anchor="w", padx=(24, 0), pady=(2, 0))

    def create_footer(self, footer, wait):
        until = time.strftime("%H:%M", time.localtime(time.time() + wait))
        self.label(
            footer, "Allowed changes stay until you remove them in Claude "
                    "Permission Manager. They are only certain to work after "
                    "a full restart of Claude.", "muted"
        ).pack(anchor="w", pady=(12, 12))

        self.allow = self.button(footer, "Allow checked", self.accept, True)
        self.allow.pack(side="right")
        self.refuse = self.button(footer, "Allow nothing", self.decline)
        self.refuse.pack(side="right", padx=8)
        self.label(footer, f"Closes at {until} without changes.", "muted",
                   width=260).pack(side="left")
        self.update_button()

    def update_button(self):
        ready = any(box.get() for box in self.checked)
        self.allow.configure(
            state="normal" if ready else "disabled",
            bg=self.colors["selected" if ready else "button"]
        )

    def accept(self):
        self.answer = [
            index for index, box in enumerate(self.checked) if box.get()
        ]
        self.close()

    def decline(self):
        self.answer = []
        self.close()

    def close(self):
        if self.root:
            self.root.after_cancel(self.timer)
            self.root.destroy()
            self.root = None


def ask_user(plan, wait):
    """Return the numbers of the allowed changes, or None without an answer."""

    try:
        window = ConsentWindow(plan, wait)
    except ImportError as error:
        raise NoWindow("Python's Tk is not installed.") from error

    window.root.mainloop()
    return window.answer


# --------------------------------------------------------------------- Command

def show(result):
    print(json.dumps(result, indent=1))


def load_plan(options):
    """Return a plan, or None after showing why there is none."""

    root = rules.project_folder(options.project)

    if not root:
        return None

    try:
        return Plan(root, read_request(options.file))
    except (OSError, ValueError, RecursionError) as error:
        show({"status": "refused", "problems": [one_line(str(error), 300)]})
        return None


def explain(options):
    plan = load_plan(options)

    if not plan:
        return 1

    show(plan.describe())
    return 1 if plan.problems else 0


def ask(options):
    plan = load_plan(options)

    if not plan:
        return 1

    def finish(status, message, code=0, **others):
        show({"status": status, "count_on_it_now": False, **others,
              "tell_the_caller": message})
        return code

    if plan.problems:
        return finish(
            "refused", "Nothing was asked or changed. Change the request.",
            1, problems=plan.problems
        )

    if not plan.changes:
        return finish(
            "nothing to change",
            "These permissions are already saved. If it still does not work, "
            "the user has to restart Claude fully, or something else is the "
            "cause.", already_set=plan.already
        )

    try:
        for change in plan.changes:
            check_destination(Path(change["saved_in"]))

        answer = ask_user(plan, options.wait)
    except (NoWindow, OSError, ValueError) as error:
        return finish(
            "could not ask", "Nothing was changed, because the user could "
            "not be asked. Don't try another way to get this access.", 1,
            problems=[one_line(str(error), 300)]
        )

    names = [change["value"] for change in plan.changes]

    if answer is None:
        return finish(
            "no answer", "The user did not answer, so nothing was changed. "
            "Don't use another way. Go on with work that does not need this, "
            "and ask again only when the user is back.", declined=names
        )

    if not answer:
        return finish(
            "declined", "The user did not allow this. Don't use another way "
            "to get the same result, and don't ask again. Go on without it, "
            "or tell the user what cannot be done.", declined=names
        )

    try:
        save(plan, answer)
    except (OSError, ValueError) as error:
        return finish(
            "not saved", "The user agreed, but nothing was saved.", 1,
            problems=[one_line(str(error), 300)]
        )

    declined = [name for index, name in enumerate(names)
                if index not in answer]
    blocked = {
        names[index]: why for index in answer
        if (why := plan.still_blocked(index, answer))
    }
    return finish(
        "partly approved" if declined else "approved",
        "The approved changes are saved. Don't count on them until the user "
        "has fully restarted Claude: end this work at a good point, and say "
        "what continues after the restart."
        + (" Don't use another way for what was declined." if declined
           else "")
        + (" Some changes still have no effect: see still_blocked."
           if blocked else ""),
        approved=[names[index] for index in answer], declined=declined,
        still_blocked=blocked,
        saved_in=sorted({plan.changes[index]["saved_in"]
                         for index in answer}),
        created=sorted({plan.changes[index]["saved_in"] for index in answer
                        if plan.changes[index]["creates_file"]})
    )


def why(options):
    """Say what decides about each need, and the smallest change for it."""

    root = rules.project_folder(options.folder)

    if not root:
        return 1

    files = rules.Review(root, None).files
    needs = [
        explain_path(root, files, need, path)
        for need in ("read", "edit") for path in getattr(options, need)
    ]
    needs += [
        explain_command(root, files, options.shell, command)
        for command in options.run
    ]
    show({"project": str(root), "needs": needs,
          "problems": [f"{file.scope} settings: {file.problem}"
                       for file in files if file.problem]})
    return 0


NOW = {"deny": "blocked", "ask": "asks first", "allow": "allowed"}


def by_rule(found):
    """Describe a deciding rule, and how to get past it."""

    state, rule, scope = found
    result = {"now": NOW[state], "scope": scope,
              "because": rules.hide_secrets(rule)}

    if state != "allow" and result["because"] == rule:
        result["smallest_change"] = {
            "change": "remove", "list": state, "value": rule, "scope": scope
        }

    return result


def explain_path(root, files, need, path):
    target = os.path.normpath(os.path.join(root, os.path.expanduser(path)))
    result = {"need": need, "what": path}
    probe = rules.slashed(target)
    folder = not rules.is_network(target) and os.path.isdir(target)
    found = rules.Review(root, None, files).access(
        need.capitalize(), f"{probe}/{rules.PROBE}" if folder else probe
    )

    if found:
        return {**result, **by_rule(found)}

    inside = rules.same_or_inside(target, root)
    listed = any(
        rules.same_or_inside(target, os.path.normpath(
            os.path.join(root, os.path.expanduser(name))
        )) for file in files for name in file.folders
    )

    if not inside and not listed:
        name = rules.BLOCK_READS if need == "read" \
            else "blockWritesOutsideWorkingDirectories"
        closed = any(file.general.get(name) is True for file in files)
        return {
            **result, "now": "blocked" if closed else "asks first",
            "because": name if closed else "It is outside the project.",
            "smallest_change": {
                "change": "add", "list": rules.FOLDERS,
                "value": path if folder else os.path.dirname(target)
            }
        }

    if need == "read":
        return {**result, "now": "allowed",
                "because": "Claude can read here without a rule."}

    result.update(now="asks first", because="Claude asks before changes.")
    place = target[len(str(root)):].replace("\\", "/") if inside \
        else "/" + probe

    if rules.usable_in_rule(place):
        result["smallest_change"] = {
            "change": "add", "list": "allow",
            "value": f"Edit({place}{'/**' if folder else ''})"
        }

    return result


def explain_command(root, files, shell, command):
    result = {"need": "run", "what": rules.hide_secrets(command)}

    if SECOND_COMMAND.search(command):
        return {**result, "now": "unknown",
                "because": "It holds several commands. Ask about each one."}

    found = strongest_rule(files, root, shell, command, root)

    if found:
        return {**result, **by_rule(found)}

    return {
        **result, "now": "asks first",
        "because": "Claude asks before commands that no rule allows.",
        "smallest_change": {"change": "add", "list": "allow",
                            "value": f"{shell}({command})"}
    }


def main(arguments=None):
    parser = argparse.ArgumentParser(
        description=__doc__.splitlines()[0], allow_abbrev=False
    )
    commands = parser.add_subparsers(dest="command", required=True)

    command = commands.add_parser(
        "why", help="say why something is blocked or asks first"
    )
    command.add_argument("folder")

    for name in ("read", "edit", "run"):
        command.add_argument(f"--{name}", action="append", default=[])

    command.add_argument("--shell", choices=("Bash", "PowerShell"),
                         default="Bash")

    for name, text in (
        ("explain", "check a request and show what it means"),
        ("ask", "let the user decide in a window, then save")
    ):
        command = commands.add_parser(name, help=text, allow_abbrev=False)
        command.add_argument("file")
        command.add_argument("--project", required=True)

        if name == "ask":
            command.add_argument("--wait", type=float, default=WAIT,
                                 help="seconds until the window closes")

    options = parser.parse_args(arguments)
    return {"why": why, "explain": explain, "ask": ask}[options.command](
        options
    )


if __name__ == "__main__":
    sys.exit(main())
