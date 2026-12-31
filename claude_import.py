"""Reads suggested permissions for a project from a JSON file.

The project-permissions skill writes these files. They can come from
anywhere, so only rules inside the project are accepted, and nothing in them
can allow commands or loosen an existing rule.
"""

import json
import os
import re

from collections import namedtuple

from claude_rules import (
    BLOCK_READS, DIRECTORIES, RULE_TYPES, apply_changes, change_setting,
    directory_key
)


FORMAT = "claude-permission-manager/project"
VERSION = 1
SIZE_LIMIT = 1_000_000

Import = namedtuple("Import", "project rules directories block_reads reasons")


def read_import(path):
    """Read and check a file. Raises ValueError with the reason."""

    raw = path.read_bytes()

    if len(raw) > SIZE_LIMIT:
        raise ValueError("The file is too large to be a permissions file.")

    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except (ValueError, RecursionError) as error:
        raise ValueError(f"The file is not valid JSON: {error}") from None

    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise ValueError(
            "This is not a project permissions file. It must contain "
            f'"format": "{FORMAT}".'
        )

    if type(data.get("version")) is not int or data["version"] != VERSION:
        raise ValueError("This version of the file format is not supported.")

    check_keys(
        data, ("format", "version", "project", "permissions", "reasons")
    )

    permissions = data.get("permissions")
    project = data.get("project", "")
    reasons = data.get("reasons", {})

    if not isinstance(permissions, dict):
        raise ValueError('"permissions" must be an object.')

    if not isinstance(project, str):
        raise ValueError('"project" must be text.')

    if not isinstance(reasons, dict) or not all(
        isinstance(reason, str) for reason in reasons.values()
    ):
        raise ValueError('"reasons" must contain only text.')

    check_keys(permissions, (*RULE_TYPES, DIRECTORIES, BLOCK_READS))

    rules = {}

    for action in RULE_TYPES:
        for rule in read_list(permissions, action):
            check_rule(action, rule)

            if rule in rules:
                raise ValueError(f"This rule is listed twice: {rule}")

            rules[rule] = action

    directories = read_list(permissions, DIRECTORIES)

    for directory in directories:
        check_directory(directory)

    block_reads = permissions.get(BLOCK_READS, False)

    if not isinstance(block_reads, bool):
        raise ValueError(f'"{BLOCK_READS}" must be true or false.')

    return Import(
        one_line(project),
        [(action, rule) for rule, action in rules.items()],
        directories,
        block_reads,
        {
            directory_key(name) if name in directories else name:
                one_line(reason)
            for name, reason in reasons.items()
        }
    )


def check_keys(data, known):
    unknown = [key for key in data if key not in known]

    if unknown:
        raise ValueError(f"Unknown entry in the file: {unknown[0]}")


def read_list(permissions, key):
    values = permissions.get(key, [])

    if not isinstance(values, list) or not all(
        isinstance(value, str) and value.strip() for value in values
    ):
        raise ValueError(f'"{key}" must be a list of text.')

    return values


def check_rule(action, rule):
    match = re.fullmatch(r"(Read|Edit)\((.+)\)", rule)

    if match:
        pattern = match.group(2)

        if (
            not pattern.startswith("/") or pattern.startswith("//")
            or "\\" in pattern or ".." in pattern.split("/")
        ):
            raise ValueError(
                f"Only paths inside the project can be imported: {rule}"
            )

        return

    if action == "allow":
        raise ValueError(
            "An import can allow only reading and editing project files: "
            f"{rule}"
        )

    # Claude Code ignores paths for these, so the rule would do nothing.
    if re.match(r"(Read|Edit|Write|Glob|Grep)\b", rule):
        raise ValueError(f"Use Read(/path) or Edit(/path): {rule}")


def check_directory(directory):
    if re.fullmatch(r"([A-Za-z]:)?[\\/]*|~[\\/]*", directory.strip()):
        raise ValueError(
            f"A whole drive or home folder cannot be imported: {directory}"
        )


def check_locations(directories, project, home):
    """Reject additional folders that contain the project or home folder."""

    for directory in directories:
        # Compare the text only, so no other drive or server is contacted.
        folder = os.path.normcase(os.path.normpath(
            os.path.join(project, os.path.expandvars(directory))
        ))

        for inner in (project, home):
            inner = os.path.normcase(os.path.normpath(inner))

            if inner == folder or inner.startswith(
                os.path.join(folder, "")
            ):
                raise ValueError(
                    "This additional folder is too broad, because it "
                    f"contains your project or user folder: {directory}"
                )


def one_line(text, limit=200):
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit - 1] + "…"


def merge_import(data, imported):
    """Return the settings with the import added, and the rules left alone.

    A rule that the user already made stricter stays as it is.
    """

    permissions = data.get("permissions", {})
    current = {
        rule: action for action in reversed(RULE_TYPES)
        for rule in permissions.get(action, [])
    }
    changes = []
    kept = []

    for action, rule in imported.rules:
        existing = current.get(rule)

        if existing is None or (
            RULE_TYPES.index(action) < RULE_TYPES.index(existing)
        ):
            changes.append((action, rule))
        elif existing != action:
            kept.append(rule)

    updated = apply_changes(data, changes)

    for directory in imported.directories:
        updated = change_setting(updated, directory_key(directory), True)

    if imported.block_reads:
        updated = change_setting(updated, BLOCK_READS, True)

    return updated, kept
