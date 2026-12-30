"""Permission rule logic, independent of the user interface."""

import copy
import os
import re

from collections import namedtuple
from fnmatch import fnmatchcase


# Strongest first: Claude Code checks deny, then ask, then allow.
RULE_TYPES = ("deny", "ask", "allow")

# Characters with special meaning in patterns. Parentheses are literal.
SPECIAL_CHARACTERS = "*?[]!\\\r\n"

# One settings file. "base" is the folder its /path rules start from.
Source = namedtuple("Source", "label permissions base")

Conflict = namedtuple(
    "Conflict", "label action rule by_label by_action by_rule"
)


def check_literal(text):
    """Reject path text that would act as a wildcard inside a rule."""

    if any(char in text for char in SPECIAL_CHARACTERS):
        raise ValueError(f"Unsupported pattern characters in: {text}")

    return text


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

    path = start + [part for part in rest.split("/") if part]

    if os.name == "nt":
        path = [part.casefold() for part in path]

    # Matching a folder covers its contents, so a final * and ** are equal.
    if path and path[-1] == "**":
        path[-1] = "*"

    return tool, path or ["*"]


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
