"""Rules for common wishes, ready to review."""

import os

from collections import namedtuple
from pathlib import PureWindowsPath


# The skill's script that asks the user, in the .claude folder.
BROKER = "skills/project-permissions/scripts/permission_broker.py"

# "folder" names what to choose, or is None. "levels" are narrow to wide.
# build(folder as a rule path, level, global settings?, broker's path)
# returns [(action, rule)].
Recipe = namedtuple("Recipe", "title text care folder levels build")


def project_rules(everywhere):
    """Rules for everything in the project that Claude works in.

    In the global file, only a relative path means the current project.
    """

    path = "./**" if everywhere else "/**"
    return [f"Read({path})", f"Edit({path})"]


def broker_commands(script):
    """Allow this one script, in the ways Claude may write its path."""

    if not isinstance(script, PureWindowsPath):
        return [f'Bash(python3 "{script}" *)']

    paths = (script.as_posix(), str(script))
    return [
        f'{tool}(py -3 "{path}" *)'
        for tool in ("Bash", "PowerShell") for path in paths
    ]


def _broker(folder, level, everywhere, script):
    files = ["settings.local.json"] + ["settings.json"] * level
    return [("allow", rule) for rule in (
        *broker_commands(script),
        *(f"Read({folder}/**/.claude/{name})" for name in files)
    )]


def _push(folder, level, everywhere, script):
    tools = ("Bash", "PowerShell") if os.name == "nt" else ("Bash",)
    commands = ["git push *"] + ["gh pr create *", "gh pr merge *"] * level
    return [("ask", f"{tool}({command})")
            for tool in tools for command in commands]


def _secrets(folder, level, everywhere, script):
    names = [".env", ".env.*"] + [
        "*.pem", "*.key", "*.pfx", "id_rsa", "id_ed25519"
    ] * level
    return [("deny", f"Read(//**/{name})") for name in names]


RECIPES = (
    Recipe(
        "Let agents ask you for access",
        "Lets Claude open the window of the project-permissions skill, where "
        "you decide about each request, and read the permission settings of "
        "your projects.",
        "Claude still cannot approve anything itself: only your click in that "
        "window saves a change. A rule that lets Claude edit "
        "settings.local.json directly would not work, because Claude Code "
        "protects .claude folders whatever you allow. In auto mode, Claude "
        "Code may still review the command.",
        "Folder that holds your projects",
        ("Personal settings only (settings.local.json)",
         "Personal and shared settings"),
        _broker
    ),
    Recipe(
        "Work freely in the project folder",
        "Claude can read and change every file in the project it works in, "
        "without asking. In the global settings, this applies to every "
        "project.",
        "Claude Code still asks before it changes its own settings or git's "
        "files, and before most commands. Blocks still win.",
        None, (),
        lambda folder, level, everywhere, script: [
            ("allow", rule) for rule in project_rules(everywhere)
        ]
    ),
    Recipe(
        "Use a folder as reference only",
        "Claude can read everything in a folder without asking, but cannot "
        "change it.",
        "", "Folder to read", (),
        lambda folder, level, everywhere, script: [
            ("allow", f"Read({folder}/**)"), ("deny", f"Edit({folder}/**)")
        ]
    ),
    Recipe(
        "Keep a folder private",
        "Claude's file tools can neither read nor change anything in a "
        "folder.",
        "A program that Claude runs may still open these files.",
        "Folder to block", (),
        lambda folder, level, everywhere, script: [
            ("deny", f"Read({folder}/**)"), ("deny", f"Edit({folder}/**)")
        ]
    ),
    Recipe(
        "Hide passwords and keys",
        "Blocks files that usually hold passwords, on every drive.",
        "This also blocks examples such as .env.example.", None,
        ("Only .env files", "Also key and certificate files"),
        _secrets
    ),
    Recipe(
        "Ask before work is published",
        "Claude asks before it sends commits to a server, even where "
        "commands are allowed.",
        "A command that is written another way can get past this.", None,
        ("Only git push", "Also GitHub pull requests"),
        _push
    ),
)
