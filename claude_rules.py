"""Permission rule logic, independent of the user interface."""

import copy
import os
import re

from collections import namedtuple
from fnmatch import fnmatchcase
from pathlib import Path, PurePosixPath, PureWindowsPath


# Strongest first: Claude Code checks deny, then ask, then allow.
RULE_TYPES = ("deny", "ask", "allow")

# Refuses file reads outside the project, except files Claude Code needs.
BLOCK_READS = "blockReadsOutsideWorkingDirectories"
BLOCK_WRITES = "blockWritesOutsideWorkingDirectories"

# Folders outside the project that Claude may use like the project.
DIRECTORIES = "additionalDirectories"

# The permission mode that new sessions start in.
MODE = "defaultMode"

# General settings that are on or off: the value that turns each one on, and
# where it can be stored. New values go to the first place.
SWITCHES = {
    BLOCK_READS: (True, (("permissions", BLOCK_READS),)),
    BLOCK_WRITES: (True, (("permissions", BLOCK_WRITES),)),
    "disableBypassPermissionsMode": (
        "disable", (("permissions", "disableBypassPermissionsMode"),)
    ),
    "disableAutoMode": (
        "disable", (("disableAutoMode",), ("permissions", "disableAutoMode"))
    ),
    "sandbox.enabled": (True, (("sandbox", "enabled"),)),
}

# Commands that show private Windows records: event logs, reliability history
# and crash dumps. Windows lets every program of the user read most of them,
# whatever the rules for files say.
RECORD_WORDS = (
    "Get-WinEvent", "EventLog", "wevtutil", "NTLogEvent",
    "ReliabilityRecords", "Minidump"
)
RECORD_RULES = tuple(
    f"{shell}(*{word}*)" for word in RECORD_WORDS
    for shell in ("PowerShell", "Bash")
)

# The same in words, for the model that checks actions in auto mode. It can
# also recognize commands that the rules above miss.
RECORDS = "autoMode: private Windows records"
RECORDS_TEXT = (
    "Never read Windows event logs, crash dumps, reliability history or "
    "other private system records, with any command or script, unless the "
    "user asked for it in this conversation"
)
AUTO_RULES = ("autoMode", "soft_deny")

# Stands for Claude Code's own rules. A list without it replaces them.
AUTO_DEFAULTS = "$defaults"

# What Claude opens in its own folder with its file tools, as
# (name, tools, paths). Settings and skills themselves load without rules.
CLAUDE_NEEDS = (
    ("skills and other instructions", ("Read",), (
        "skills/*", "agents/*", "commands/*", "rules/*", "plugins/*",
        "CLAUDE.md"
    )),
    ("memory", ("Read", "Edit"), ("projects/*/memory/*",)),
    ("plans", ("Read", "Edit"), ("plans/*",)),
    ("saved tool results", ("Read",), ("projects/*/*/tool-results/*",)),
)

# Characters with special meaning in patterns. Parentheses are literal, and
# so is ! unless a pattern starts with it: see below_root().
SPECIAL_CHARACTERS = "*?[]\\\r\n"

# One settings file. "base" is the folder its /path rules start from.
Source = namedtuple("Source", "label permissions base")

Conflict = namedtuple(
    "Conflict", "label action rule by_label by_action by_rule"
)

# Native description of a rule: "C:\\" groups "C:\\Users\\", for example.
Described = namedtuple("Described", "tool group path")

Match = namedtuple("Match", "label action rule base")

# "read" and "edit" hold the deciding Match for the whole path, or None.
# "inside" lists rules that apply to only part of a folder, and "related"
# lists every rule that affects the path.
Access = namedtuple("Access", "read edit inside related")

# How one rule or general setting changes. "before" and "after" name the
# lists that contain a rule, such as ("deny",), or what a setting does, such
# as ("setting",) or ("mode:plan",). They are empty when nothing does.
Change = namedtuple("Change", "rule before after")

# Groups for rules that do not belong to one drive.
ALL_DRIVES = "All drives"
RELATIVE = "Current folder"
OTHER = "Other tools"
SETTINGS_GROUP = "General settings"


def user_folder():
    """Return the folder with Claude Code's global settings."""

    override = os.environ.get("CLAUDE_CONFIG_DIR")
    return Path(override).resolve() if override else Path.home() / ".claude"


def directory_key(directory):
    """Name an additional folder as a general setting."""

    return f"{DIRECTORIES}: {directory}"


def directory_of(name):
    """Return the folder in a name from directory_key, or None."""

    prefix = directory_key("")
    return name.removeprefix(prefix) if name.startswith(prefix) else None


def is_setting(name):
    return (
        name in SWITCHES or name in (MODE, RECORDS)
        or directory_of(name) is not None
    )


def _places(name):
    if name == RECORDS:
        return (AUTO_RULES,)

    return (("permissions", MODE),) if name == MODE else SWITCHES[name][1]


def _stored(data, place):
    for key in place:
        if not isinstance(data, dict) or key not in data:
            return None

        data = data[key]

    return data


def _store(data, place, value):
    """Set a value in place, or remove it and an emptied parent if None."""

    *parents, key = place
    folder = data

    for parent in parents:
        if value is None and parent not in folder:
            return

        folder = folder.setdefault(parent, {})

        if not isinstance(folder, dict):
            raise ValueError(f"Invalid {parent} settings.")

    if value is not None:
        folder[key] = value
    elif folder.pop(key, None) is not None and not folder and parents:
        del data[parents[0]]


def general_settings(data):
    """Return the general settings in use, as {name: True or the mode}."""

    found = {
        name: True for name, (value, places) in SWITCHES.items()
        if any(_stored(data, place) == value for place in places)
    }
    mode = _stored(data, ("permissions", MODE))

    if isinstance(mode, str):
        # Claude Code accepts both names for the same mode.
        found[MODE] = "default" if mode == "manual" else mode

    for directory in additional_directories(data):
        found[directory_key(directory)] = True

    rules = _stored(data, AUTO_RULES)

    if isinstance(rules, list) and RECORDS_TEXT in rules:
        found[RECORDS] = True

    return found


def additional_directories(data):
    directories = _stored(data, ("permissions", DIRECTORIES))

    if not isinstance(directories, list):
        return []

    return [folder for folder in directories if isinstance(folder, str)]


def change_setting(data, name, value):
    """Return a copy with a general setting changed. None removes it."""

    updated = copy.deepcopy(data)
    directory = directory_of(name)

    if directory is not None:
        directories = additional_directories(data)

        if value and directory not in directories:
            directories.append(directory)
        elif not value:
            directories = [item for item in directories if item != directory]

        _store(updated, ("permissions", DIRECTORIES), directories or None)
        return updated

    if name == RECORDS:
        _store(updated, AUTO_RULES, _auto_rules(data, value))
        return updated

    for place in _places(name):
        _store(updated, place, None)

    if value:
        _store(
            updated, _places(name)[0],
            value if name == MODE else SWITCHES[name][0]
        )

    return updated


def _auto_rules(data, protect):
    """Return the auto mode rules with or without the one for records."""

    rules = _stored(data, AUTO_RULES)

    if rules is None:
        rules = [AUTO_DEFAULTS]
    elif not isinstance(rules, list):
        raise ValueError("Invalid autoMode settings.")

    rules = [rule for rule in rules if rule != RECORDS_TEXT]

    if protect:
        return [*rules, RECORDS_TEXT]

    # Only the defaults is the same as no list.
    return None if rules in ([], [AUTO_DEFAULTS]) else rules


def _stops(permissions, rule):
    """Tell whether a rule, or one for its whole tool, asks or blocks."""

    tool = rule.partition("(")[0]
    return any(
        name in permissions.get(state, []) for state in ("deny", "ask")
        for name in (rule, tool, f"{tool}(*)")
    )


def records_protected(permissions):
    """Tell whether Claude has to ask before it reads private records."""

    return all(_stops(permissions, rule) for rule in RECORD_RULES)


def protect_records(data):
    """Return a copy in which Claude asks before it reads them."""

    permissions = data.get("permissions", {})
    updated = apply_changes(data, [
        ("ask", rule) for rule in RECORD_RULES
        if rule not in permissions.get("deny", [])
        and rule not in permissions.get("ask", [])
    ])
    return change_setting(updated, RECORDS, True)


def check_literal(text):
    """Reject path text that would act as a wildcard inside a rule."""

    if any(char in text for char in SPECIAL_CHARACTERS):
        raise ValueError(f"Unsupported pattern characters in: {text}")

    return text


def below_root(relative):
    """Return the rule path for a place directly below where rules start.

    A pattern that starts with ! makes an exception. In case the slash before
    it does not count, ? stands for that first character.
    """

    return "/" + re.sub(r"^!", "?", relative)


def apply_changes(data, changes):
    """Return a copy of the settings with (action, rule) changes applied."""

    updated = copy.deepcopy(data)
    permissions = updated.setdefault("permissions", {})

    for action, rule in changes:
        for key in RULE_TYPES:
            if key in permissions:
                permissions[key] = [
                    existing
                    for existing in permissions[key]
                    if existing != rule
                ]

        if action != "default":
            permissions.setdefault(action, []).append(rule)

    if not permissions and "permissions" not in data:
        del updated["permissions"]

    return updated


def remove_rules(data, rules):
    """Return a copy of the settings without some (action, rule) pairs.

    ("setting", name) removes a general setting instead of a rule.
    """

    updated = copy.deepcopy(data)
    permissions = updated.get("permissions", {})

    for key in RULE_TYPES:
        if key in permissions:
            permissions[key] = [
                rule for rule in permissions[key] if (key, rule) not in rules
            ]

    for action, name in rules:
        if action == "setting":
            updated = change_setting(updated, name, None)

    return updated


def diff_rules(before, after):
    """List the differences as ("-" or "+", action, rule)."""

    changes = []

    for key in RULE_TYPES:
        old = set(before.get("permissions", {}).get(key, []))
        new = set(after.get("permissions", {}).get(key, []))

        changes += [("-", key, rule) for rule in sorted(old - new)]
        changes += [("+", key, rule) for rule in sorted(new - old)]

    old, new = general_settings(before), general_settings(after)

    for name in dict.fromkeys((*old, *new)):
        if old.get(name) != new.get(name):
            changes += [("-", "setting", name)] if name in old else []
            changes += [("+", "setting", name)] if name in new else []

    return changes


def needs_restart(before, after):
    """Tell whether running sessions miss a part of this change.

    Claude Code picks up other changes while it runs, but it keeps a block
    that was lifted, and uses the permission mode only for new sessions.
    """

    return any(
        name == MODE or sign == "-" and name in (BLOCK_READS, BLOCK_WRITES)
        for sign, _, name in diff_rules(before, after)
    )


def list_changes(before, after):
    """List each changed rule once, as a Change."""

    def places(data, rule):
        if is_setting(rule):
            value = general_settings(data).get(rule)
            return (_effect(rule, value),) if value else ()

        permissions = data.get("permissions", {})
        return tuple(
            key for key in RULE_TYPES if rule in permissions.get(key, [])
        )

    return [
        Change(rule, places(before, rule), places(after, rule))
        for rule in dict.fromkeys(
            rule for _, _, rule in diff_rules(before, after)
        )
    ]


def _effect(name, value):
    if name == MODE:
        return f"mode:{value}"

    if name == RECORDS:
        return "ask"

    if directory_of(name) is not None:
        return "directory"

    return "sandbox" if name == "sandbox.enabled" else "setting"


def keep_original(before, after, rules):
    """Return a copy of after in which some rules stay as in before."""

    updated = copy.deepcopy(after)

    if not rules:
        return updated

    old = before.get("permissions", {})
    new = updated.setdefault("permissions", {})
    folders = {directory_of(rule) for rule in rules} - {None}

    for key, kept in (
        *((key, rules) for key in RULE_TYPES), (DIRECTORIES, folders)
    ):
        if key not in old and key not in new:
            continue

        originals, wanted = old.get(key, []), new.get(key, [])

        # The order matters for rules that start with "!".
        new[key] = [
            rule for rule in originals if rule in kept or rule in wanted
        ] + [
            rule for rule in wanted
            if rule not in kept and rule not in originals
        ]

        if not new[key] and key not in old:
            del new[key]

    for name in rules:
        if name in SWITCHES or name in (MODE, RECORDS):
            for place in _places(name):
                _store(updated, place, _stored(before, place))

    return updated


def project_only(data):
    """Return the tools that a setting keeps inside the project."""

    settings = general_settings(data)
    return {
        tool for tool, name in (("Read", BLOCK_READS), ("Edit", BLOCK_WRITES))
        if name in settings
    }


def blocked_needs(source, home, cwd, folder):
    """List denials that stop Claude from using its own folder.

    Returns (rule, names of what stops working). Rules that cover only
    part of a need, such as a single skill, are left alone.
    """

    blocked = []

    for rule in source.permissions.get("deny", []):
        parsed = _parse(rule, source.base, home, cwd)

        if not parsed:
            continue

        tool, pattern = parsed
        needs = [
            name for name, tools, paths in CLAUDE_NEEDS
            if tool in tools and any(
                _covers(pattern, _fold(_segments(folder) + path.split("/")))
                for path in paths
            )
        ]

        if needs:
            blocked.append((rule, needs))

    return blocked


def recommended_access(data, blocking, home, folder):
    """Replace blocking denials with a setting that spares Claude's files.

    The login, account details and SSH keys stay denied by name.
    """

    if folder == home / ".claude":
        private = ["~/.claude/.credentials.json", "~/.claude.json"]
    else:
        location = absolute_location(folder)
        private = [f"{location}/.credentials.json", f"{location}/.claude.json"]

    updated = remove_rules(data, {("deny", rule) for rule in blocking})
    denied = updated.get("permissions", {}).get("deny", [])

    updated = apply_changes(updated, [
        ("deny", rule)
        for rule in (f"Read({path})" for path in (*private, "~/.ssh/**"))
        if rule not in denied
    ])

    return change_setting(updated, BLOCK_READS, True)


def find_conflicts(sources, home, cwd):
    """List rules that never apply because a stronger rule covers them.

    Only complete overrides are reported. A broad allow with a narrower
    deny inside it is normal and is left alone. Patterns that cannot be
    compared are skipped, so an empty result is not a guarantee.
    """

    parsed = []

    for source in sources:
        for rank, action in enumerate(RULE_TYPES):
            for rule in source.permissions.get(action, []):
                parts = _parse(rule, source.base, home, cwd)

                if parts:
                    parsed.append((rank, action, rule, source.label, *parts))

    conflicts = []

    for rank, action, rule, label, tool, path in parsed:
        for by_rank, by_action, by_rule, by_label, by_tool, by_path in parsed:
            same_tool = tool == by_tool

            # A read denial also blocks editing the same path.
            if by_action == "deny" and by_tool == "Read":
                same_tool = True

            if by_rank < rank and same_tool and _covers(by_path, path):
                conflicts.append(Conflict(
                    label, action, rule, by_label, by_action, by_rule
                ))
                break

    return conflicts


def _parse(rule, base, home, cwd):
    """Return (tool, absolute path segments), or None if not comparable."""

    match = re.fullmatch(r"(Read|Edit)(?:\((.+)\))?", rule, re.DOTALL)

    if not match:
        return None

    tool, pattern = match.groups()

    if pattern is None:
        return tool, ["*"]

    if pattern.startswith("!"):
        return None

    if pattern.startswith("//"):
        start, rest = [], pattern[2:]
    elif pattern.startswith("~/"):
        start, rest = _segments(home), pattern[2:]
    elif pattern.startswith("/"):
        start, rest = _segments(base), pattern[1:]
    elif cwd is None:
        return None
    else:
        start, rest = _segments(cwd), pattern.removeprefix("./")

        # A bare name matches at any depth.
        if "/" not in pattern:
            start.append("**")

    path = _fold(start + [part for part in rest.split("/") if part])

    # Matching a folder covers its contents, so a final * and ** are equal.
    if path and path[-1] == "**":
        path[-1] = "*"

    return tool, path or ["*"]


def _fold(segments):
    """Ignore case where the file system does."""

    if os.name == "nt":
        return [part.casefold() for part in segments]

    return segments


def _segments(path):
    drive = path.drive.rstrip(":").lower()
    return ([drive] if drive else []) + list(path.parts[1:])


def _covers(strong, weak):
    """Check whether every path matched by weak is matched by strong."""

    if not strong:
        return True

    if strong[0] == "**":
        return _covers(strong[1:], weak) or (
            bool(weak) and _covers(strong, weak[1:])
        )

    return (
        bool(weak)
        and _segment_covers(strong[0], weak[0])
        and _covers(strong[1:], weak[1:])
    )


def _segment_covers(strong, weak):
    if strong == weak:
        return True

    if weak == "**":
        return False

    # Comparing two wildcard segments is only safe when strong uses just *.
    if any(char in weak for char in "*?[") and any(
        char in strong for char in "?["
    ):
        return False

    return fnmatchcase(weak, strong)


def _reaches_into(pattern, folder):
    """Check whether pattern could match something inside a folder."""

    if not folder or not pattern or pattern[0] == "**":
        return True

    return fnmatchcase(folder[0], pattern[0]) and _reaches_into(
        pattern[1:], folder[1:]
    )


def folder_access(sources, home, cwd, path, is_folder):
    """Summarize which rules decide access to a path."""

    segments = _fold(_segments(path))

    # Asking about a folder means asking about everything in it.
    target = segments + ["*"] if is_folder else segments

    deciding = {"Read": None, "Edit": None}
    inside = []
    related = []

    for action in RULE_TYPES:
        for source in sources:
            for rule in source.permissions.get(action, []):
                parsed = _parse(rule, source.base, home, cwd)

                if not parsed:
                    continue

                tool, pattern = parsed
                match = Match(source.label, action, rule, source.base)

                if _covers(pattern, target):
                    related.append(match)
                    deciding[tool] = deciding[tool] or match

                    # A read denial also blocks editing.
                    if tool == "Read" and action == "deny":
                        deciding["Edit"] = deciding["Edit"] or match

                elif is_folder and _reaches_into(pattern, segments):
                    related.append(match)
                    inside.append(match)

    return Access(deciding["Read"], deciding["Edit"], inside, related)


def absolute_location(path, wildcards=False):
    """Return the absolute rule path for a file, folder or drive.

    With wildcards, the user typed * and ? to stand for other text.
    """

    if isinstance(path, PureWindowsPath):
        drive = path.drive

        if len(drive) != 2 or drive[1] != ":":
            raise ValueError("Only drive-letter paths are supported.")

        root = f"//{drive[0].lower()}"
    else:
        root = "/"

    relative = "/".join(path.parts[1:])
    check_literal(re.sub(r"[*?]", "", relative) if wildcards else relative)

    if not relative:
        return root

    return root + (below_root(relative) if root == "/" else f"/{relative}")


def parse_manual_path(text, windows=os.name == "nt"):
    """Validate a typed path without needing it to exist."""

    text = text.strip().strip('"').strip()

    if windows:
        match = re.fullmatch(r"([A-Za-z]):(?:[\\/](.*))?", text)

        if not match:
            raise ValueError(
                "Enter a full path that starts with a drive letter, "
                "such as Y:\\Photos."
            )

        letter, rest = match.groups()
        rest = check_literal((rest or "").replace("\\", "/"))

        if any(char in rest for char in '<>:"|'):
            raise ValueError(f"Windows does not allow this path: {text}")

        path = PureWindowsPath(f"{letter.upper()}:\\{rest}")
    else:
        if not text.startswith("/"):
            raise ValueError(
                "Enter a full path that starts with /, such as /mnt/usb."
            )

        path = PurePosixPath(check_literal(text))

    if ".." in path.parts:
        raise ValueError("Enter the path without '..'.")

    return path


def describe_rule(rule, base, home):
    """Describe a rule with a path in the style of the operating system."""

    match = re.fullmatch(r"([^()]+)(?:\((.*)\))?", rule, re.DOTALL)

    if not match:
        return Described("", OTHER, rule)

    tool, pattern = match.groups()

    if tool not in ("Read", "Edit"):
        return Described(tool, OTHER, pattern or "Any use")

    if pattern is None:
        return Described(tool, ALL_DRIVES, "All files")

    windows = isinstance(home, PureWindowsPath)
    separator = "\\" if windows else "/"

    if pattern.startswith("//"):
        start, rest = [], pattern[2:]
    elif pattern.startswith("~/"):
        start, rest = _segments(home), pattern[2:]
    elif pattern.startswith("/"):
        start, rest = _segments(base), pattern[1:]
    else:
        path = pattern.removeprefix("./").replace("/", separator)
        return Described(
            tool, RELATIVE, "All files in it" if path == "**" else path
        )

    parts = start + [part for part in rest.split("/") if part]

    if not windows:
        group = root = "/"
    elif not parts or any(char in parts[0] for char in "*?["):
        return Described(tool, ALL_DRIVES, separator.join(parts))
    elif len(parts[0]) == 1:
        group = root = f"{parts[0].upper()}:\\"
        parts = parts[1:]
    else:
        group, root = f"//{parts[0]}", "\\\\"

    # A folder and everything in it reads best as "C:\\Users\\".
    whole_folder = bool(parts) and parts[-1] == "**"

    if whole_folder:
        parts = parts[:-1]

    path = root + separator.join(parts)

    if whole_folder and parts:
        path += separator

    return Described(tool, group, path)
