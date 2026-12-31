"""The words for permissions, and Claude Code's general settings.

Every screen takes its wording from here, so the same thing always has the
same name.
"""

import os

from collections import namedtuple

from claude_rules import (
    BLOCK_READS, BLOCK_WRITES, RECORDS, Described, SETTINGS_GROUP,
    directory_of
)


DOCS = "https://code.claude.com/docs/en/"

# What a rule or setting does to a permission.
ACCESS = {
    "deny": "Blocked", "ask": "Asks first", "allow": "Allowed",
    "setting": "Blocked", "sandbox": "Sandboxed",
    "directory": "Same as project"
}

# What the user can choose, with the list each choice puts a rule in.
CHOICES = {
    "No change": "unchanged", "Default": "default", "Allow": "allow",
    "Ask first": "ask", "Block": "deny"
}

# Presets as (name, choice for reading, choice for editing).
PRESETS = (
    ("Block all", "Block", "Block"),
    ("Block edits", "No change", "Block"),
    ("Ask first", "Ask first", "Ask first"),
    ("Reset", "Default", "Default"),
)

# Tools in words that need no knowledge of Claude Code.
PERMISSIONS = {
    "Read": "Read files", "Edit": "Edit files", "Bash": "Run commands",
    "PowerShell": "Run PowerShell", "WebFetch": "Open web pages",
    "WebSearch": "Search the web"
}

# What applies where no rule decides.
DEFAULT = "Default"
PROJECT_ONLY = "Project only"

KEY = {
    DEFAULT: "no rule here, so other rules or Claude's permission mode "
             "decide.",
    PROJECT_ONLY: "file tools can use only the project and files Claude "
                  "needs.",
    ACCESS["directory"]: "Claude can use this folder like the project.",
}

Mode = namedtuple("Mode", "name text global_only")

# "bypassPermissions" is shown when set, but not offered.
MODES = {
    "default": Mode(
        "Manual", "Claude reads the project, and asks before it edits files "
        "or runs most commands.", False
    ),
    "acceptEdits": Mode(
        "Accept edits", "Claude reads and edits project files without "
        "asking. It asks before it runs most commands.", False
    ),
    "plan": Mode(
        "Plan", "Claude reads and plans, and changes files only after you "
        "approve the plan.", False
    ),
    "auto": Mode(
        "Auto", "Claude works without routine questions while a second model "
        "checks its actions.", True
    ),
    "dontAsk": Mode(
        "Don't ask", "Claude refuses anything it would have to ask about. "
        "Rules that allow something still apply.", False
    ),
    "bypassPermissions": Mode(
        "Bypass", "Claude skips nearly all permission checks. Use it only on "
        "an isolated machine.", True
    ),
}

# A general setting. "text" explains it in the settings window, "described"
# and "applies" fill its row in the lists, and "on" and "off" explain a
# change to it.
Option = namedtuple("Option", "name title text doc described applies on off")

REFERENCE = DOCS + "settings-reference#"
MODE_DOCS = DOCS + "permission-modes"
DIRECTORY_DOCS = REFERENCE + "permissions-additionaldirectories"
ALL_FILES = "Everything outside the project"
THEN = " Other rules or Claude's permission mode then decide."

OPTIONS = (
    Option(
        BLOCK_READS, "Block reading files outside the project",
        "Claude can still read files it needs, such as your skills. Does not "
        "fully cover shell commands. Needs Claude Code 2.1.257 or later.",
        REFERENCE + "permissions-blockreadsoutsideworkingdirectories",
        Described("Read", SETTINGS_GROUP, ALL_FILES),
        "Except files Claude needs",
        "Blocks Claude's file tools from reading anything outside the "
        "project, on every drive. This does not apply to files Claude Code "
        "needs, such as your skills, and does not fully cover shell "
        "commands.",
        "Stops blocking reads outside the project." + THEN
    ),
    Option(
        BLOCK_WRITES, "Block editing files outside the project",
        "Claude can still write its own plans and memory. Does not cover "
        "shell commands. Turns off Claude's worktree tools. Needs Claude "
        "Code 2.1.314 or later.",
        REFERENCE + "permissions-blockwritesoutsideworkingdirectories",
        Described("Edit", SETTINGS_GROUP, ALL_FILES),
        "Except files Claude needs",
        "Blocks Claude's file tools from editing or creating anything "
        "outside the project, on every drive. This does not apply to some of "
        "Claude's own files, such as plans, and does not cover shell "
        "commands. Claude can no longer switch to git worktrees itself.",
        "Stops blocking edits outside the project." + THEN
    ),
    Option(
        "disableBypassPermissionsMode", "Block the Bypass permission mode",
        "Nobody can start a session that skips the permission checks.",
        REFERENCE + "permissions-disablebypasspermissionsmode",
        Described("Permission mode", SETTINGS_GROUP, "Bypass mode"),
        "Every session",
        "Blocks the mode that skips nearly all permission checks. Sessions "
        "that ask for it start in another mode.",
        "Stops blocking the mode that skips nearly all permission checks."
    ),
    Option(
        "disableAutoMode", "Block the Auto permission mode",
        "Claude always asks you instead of letting a second model approve "
        "its actions. Sessions that would start in Auto start in Manual.",
        REFERENCE + "disableautomode",
        Described("Permission mode", SETTINGS_GROUP, "Auto mode"),
        "Every session",
        "Blocks the mode in which a second model approves actions for you. "
        "Sessions that would use it start in Manual mode.",
        "Stops blocking the mode in which a second model approves actions "
        "for you."
    ),
    Option(
        "sandbox.enabled", "Run Bash commands in a sandbox",
        "Limits which files and websites commands can reach. Works on Linux, "
        "macOS and WSL2, but not directly on Windows.",
        REFERENCE + "sandbox-enabled",
        Described("Bash", SETTINGS_GROUP, "All Bash commands"),
        "Every session",
        "Runs Bash commands in a sandbox that limits which files and websites "
        "they can reach. If the sandbox cannot start, commands run without "
        "it.",
        "Runs Bash commands without a sandbox." + THEN
    ),
)

# Not in the settings window, because it only works well together with rules
# for commands. Permissions > Ask before private Windows records adds both.
RECORDS_OPTION = Option(
    RECORDS, "Ask before reading private Windows records", "",
    REFERENCE + "automode",
    Described("Auto mode", SETTINGS_GROUP, "Private Windows records"),
    "Sessions in Auto mode",
    "Tells the second model in Auto mode to stop Claude from reading event "
    "logs, crash dumps and similar records unless you asked for it. This can "
    "also catch scripts that the rules for commands miss.",
    "The second model in Auto mode no longer checks for private Windows "
    "records."
)

# What the commands in RECORD_WORDS show, for the review of their rules.
RECORD_REASONS = {
    "Get-WinEvent": "This command shows the Windows event logs, such as "
                    "sign-ins, errors and crashes.",
    "EventLog": "Covers Get-EventLog and other names with EventLog, which "
                "show the Windows event logs.",
    "wevtutil": "This program shows, exports and clears Windows event logs.",
    "NTLogEvent": "Another way to ask Windows for its event logs.",
    "ReliabilityRecords": "Shows the history of crashes, failed updates and "
                          "installed programs.",
    "Minidump": "Crash dumps can hold parts of what was in memory.",
}

OPTION_NAMES = {
    option.name: option for option in (*OPTIONS, RECORDS_OPTION)
}


def permission_name(tool):
    return PERMISSIONS.get(tool, tool)


def access_name(place):
    """Name one entry of Change.before or Change.after."""

    if place.startswith("mode:"):
        mode = place.removeprefix("mode:")
        return MODES[mode].name if mode in MODES else mode

    return ACCESS[place]


def access_text(places, fallback=DEFAULT):
    return ", ".join(map(access_name, places)) or fallback


def describe_setting(name):
    """Describe a general setting like a rule."""

    if name in OPTION_NAMES:
        return OPTION_NAMES[name].described

    folder = directory_of(name)

    if folder is not None:
        return Described(
            "Read and edit", SETTINGS_GROUP, os.path.normpath(folder)
        )

    return Described("Permission mode", SETTINGS_GROUP, "New sessions")


def setting_reach(name):
    if name in OPTION_NAMES:
        return OPTION_NAMES[name].applies

    if directory_of(name) is not None:
        return "All subfolders and files"

    return "Every new session"


def explain_setting(change):
    """Explain a change to a general setting in full sentences."""

    if change.rule in OPTION_NAMES:
        option = OPTION_NAMES[change.rule]
        return option.on if change.after else option.off

    folder = directory_of(change.rule)

    if folder is not None:
        if change.after:
            return (
                f"Lets Claude use {folder} like the project: it can read "
                "everything there, and edits follow the permission mode. "
                "Rules that block something still apply."
            )

        return f"Claude no longer treats {folder} like the project." + THEN

    if not change.after:
        return "New sessions start in Claude Code's own default mode."

    mode = change.after[0].removeprefix("mode:")
    text = f"New sessions start in {access_name(change.after[0])} mode."

    return f"{text} {MODES[mode].text}" if mode in MODES else text
