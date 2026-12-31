"""Writes the permissions of a project to a JSON summary.

The project-permissions skill compares the summary with the older
permissions in it, and tells the agent that works on the project.
"""

import json
import re

from claude_rules import (
    DIRECTORIES, RULE_TYPES, additional_directories, directory_of,
    general_settings
)


FORMAT = "claude-permission-manager/summary"
VERSION = 1
SIZE_LIMIT = 5_000_000

# Text in a command that is probably a password or key. The skill's script
# has the same pattern, because it must also work without this app.
SECRET_TEXT = re.compile(
    r"""((?:token|secret|passw(?:or)?d|api[_-]?key)["']?\s*[=:]\s*|"""
    r"""bearer\s+|basic\s+(?=\S{12}))["']?[^\s"')*]+|"""
    r"""\b(?:sk|ghp|gho|github_pat|glpat|xox[a-z]|AKIA)[-_A-Za-z0-9]{12,}""",
    re.I
)


def hide_secrets(text):
    return SECRET_TEXT.sub(lambda match: (match[1] or "") + "[hidden]", text)


def snapshot(scope, path, read):
    """Describe one settings file, with only its permissions.

    read(path) returns (raw bytes, data), as read_settings does.
    """

    data = {}
    problem = None

    try:
        raw, data = read(path)
        found = raw is not None
    except (OSError, ValueError) as error:
        found = True
        problem = str(error)

    permissions = data.get("permissions", {})
    entry = {
        "scope": scope, "file": str(path), "found": found,
        "permissions": {
            **{
                state: [hide_secrets(r) for r in permissions.get(state, [])]
                for state in RULE_TYPES
            },
            DIRECTORIES: additional_directories(data),
            "general": {
                name: value for name, value in general_settings(data).items()
                if directory_of(name) is None
            }
        }
    }

    if problem:
        entry["problem"] = problem

    return entry


def same_permissions(first, second):
    """Compare two states. Files that could not be read count as equal."""

    unreadable = {
        entry["scope"] for entry in [*first, *second] if "problem" in entry
    }

    def content(settings):
        return {
            entry["scope"]: entry["permissions"] for entry in settings
            if entry["scope"] not in unreadable
        }

    return content(first) == content(second)


def previous_state(settings, earlier, candidates):
    """Find the older permissions that a summary should compare with.

    earlier is the summary that the new one replaces, or None. candidates
    are other known states, best first.
    """

    if earlier:
        if same_permissions(earlier["settings"], settings):
            # Exported again without changes, so keep the comparison.
            return earlier.get("previous")

        return {
            "from": "earlier export", "time": earlier["exported"],
            "settings": earlier["settings"]
        }

    return next((
        state for state in candidates
        if state and not same_permissions(state["settings"], settings)
    ), None)


def build_summary(project, exported, settings, previous):
    return {
        "format": FORMAT,
        "version": VERSION,
        "exported": exported,
        "project": {"name": project.name, "folder": str(project)},
        "settings": settings,
        "previous": previous
    }


def read_summary(path):
    """Read an earlier summary. Raises ValueError if it is not one."""

    if path.stat().st_size > SIZE_LIMIT:
        raise ValueError("The file is too large.")

    try:
        data = json.loads(path.read_text("utf-8-sig"))
    except RecursionError:
        raise ValueError("The file is not valid.") from None

    if not isinstance(data, dict) or (
        data.get("format"), data.get("version")
    ) != (FORMAT, VERSION):
        raise ValueError("This is not a permissions summary.")

    previous = data.get("previous")

    if not (
        isinstance(data.get("exported"), str)
        and isinstance(data.get("project"), dict)
        and is_settings(data.get("settings"))
        and (previous is None or (
            isinstance(previous, dict) and is_settings(
                previous.get("settings")
            )
        ))
    ):
        raise ValueError("This permissions summary is damaged.")

    return data


def is_settings(settings):
    return isinstance(settings, list) and all(
        isinstance(entry, dict) and isinstance(entry.get("scope"), str)
        and isinstance(entry.get("permissions"), dict)
        for entry in settings
    )
