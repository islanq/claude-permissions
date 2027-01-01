"""Finds links and junctions that lead around blocked or allowed places.

Claude Code checks the path that Claude asks for and the place it leads to.
Blocked wins if either is blocked, and a rule that allows something needs
both. So a block follows links into it. But a link that leads out of a
blocked folder leaves the real place open under its own path.
"""

import os
import threading
import time

from collections import deque, namedtuple
from pathlib import Path

from claude_rules import _covers, _fold, _parse, _segments, absolute_location


# How long the check may take, and how many names it may look at.
MAX_SECONDS = 3
MAX_ENTRIES = 50_000
MAX_FOUND = 100

# How many links are kept for the list of rules.
MAX_LINKS = 500

# "serious" findings leave something open that a rule seems to block.
# "fix" is (action, rule) for the real place, or None.
Finding = namedtuple(
    "Finding", "label action rule link target text serious fix"
)

# A link in a place that a rule covers, whether or not it matters.
Link = namedtuple("Link", "label action rule link target result serious")

# What a finding means for the link, in a few words.
COVERED = "Covered too"


def result_text(finding):
    return ("Still open" if finding.serious
            else "May still ask" if finding.fix else "Stays blocked")


# A rule for files. "start" has no wildcards, "rest" is what follows it.
FileRule = namedtuple("FileRule", "label action rule tool start rest")


def real_place(path):
    """Return where a path leads, or None if it leads nowhere else."""

    try:
        real = Path(os.path.realpath(path))
    except (OSError, ValueError):
        return None

    # A connected network drive leads to a server. Rules use its letter.
    if str(real).startswith("\\\\") or _same(real, path):
        return None

    return real


def _same(one, other):
    return _fold(_segments(one)) == _fold(_segments(other))


def _inside(path, folder):
    outer = _fold(_segments(folder))
    return _fold(_segments(path))[:len(outer)] == outer


def _is_wild(part):
    return any(char in part for char in "*?[")


def _read_rule(label, action, rule, base, home, cwd):
    """Return a FileRule, or None if the rule names no place to look at."""

    if not isinstance(rule, str) or not _parse(rule, base, home, cwd):
        return None

    tool, bracket, pattern = rule.partition("(")
    pattern = pattern[:-1]

    if not bracket:
        return None

    if pattern.startswith("//"):
        parts = [part for part in pattern[2:].split("/") if part]

        if os.name != "nt":
            start = Path("/")
        elif parts and len(parts[0]) == 1 and parts[0].isalpha():
            start = Path(f"{parts.pop(0).upper()}:\\")
        else:
            return None                     # On every drive.
    else:
        # A bare name, such as .env, could be anywhere in the folder.
        if not pattern.startswith(("~/", "/", "./")) and "/" not in pattern:
            return None

        start = home if pattern.startswith("~/") else \
            base if pattern.startswith("/") else cwd
        parts = [
            part for part in pattern.removeprefix("~").split("/")
            if part not in ("", ".")
        ]

    while parts and not _is_wild(parts[0]):
        start /= parts.pop(0)

    return FileRule(label, action, rule, tool, start, parts)


class LinkCheck(threading.Thread):
    """Checks rules in the background. It reads names only.

    only limits the check to these (label, action, rule).
    """

    def __init__(self, sources, home, cwd, only=None):
        super().__init__(daemon=True)
        self.findings = []
        self.links = []             # Every link, including harmless ones.
        self.complete = False
        self.stopped = threading.Event()
        self.rules = []

        # What is covered, as {action: [(tool, pattern)]}.
        self.patterns = {"deny": [], "ask": [], "allow": []}

        for source in sources:
            for action, patterns in self.patterns.items():
                for rule in source.permissions.get(action, []):
                    if not isinstance(rule, str):
                        continue

                    parsed = _parse(rule, source.base, home, cwd)

                    if parsed:
                        patterns.append(parsed)

                    if only is None or (source.label, action, rule) in only:
                        self.rules.append(_read_rule(
                            source.label, action, rule, source.base, home, cwd
                        ))

        self.rules = [rule for rule in self.rules if rule]

    def stop(self):
        self.stopped.set()

    def covered(self, action, tool, path):
        """Tell whether rules of this kind cover a whole place."""

        target = _fold(_segments(path))

        if path.is_dir():
            target.append("*")

        return any(
            (by_tool == tool or (action == "deny" and by_tool == "Read"))
            and _covers(pattern, target)
            for by_tool, pattern in self.patterns[action]
        )

    def run(self):
        folders = {}

        for rule in self.rules:
            if self.stopped.is_set():
                return

            self.check_start(rule)

            if rule.rest in ([], ["*"], ["**"]) and rule.start.is_dir():
                folders.setdefault(rule.start, []).append(rule)

        self.complete = self.check_inside(folders)

    def check_start(self, rule):
        """Look at links on the way to the place that a rule names."""

        real = real_place(rule.start)

        if real:
            # On Linux, Claude Code applies such a block to both places.
            finding = self.report(
                rule, rule.start, real, rule.rest
            ) if rule.action == "allow" or os.name == "nt" else None
            self.note_link(rule, rule.start, real, finding)

            return

        if rule.action == "deny" and not rule.rest:
            try:
                names = os.stat(rule.start).st_nlink \
                    if rule.start.is_file() else 1
            except OSError:
                return

            if names > 1:
                self.findings.append(Finding(
                    rule.label, rule.action, rule.rule, rule.start, None,
                    "This file has another name elsewhere (a hard link). It "
                    "is not blocked under that name.", True, None
                ))

    def check_inside(self, folders):
        """Look for links in whole folders. Returns whether it finished."""

        stop_at = time.monotonic() + MAX_SECONDS
        entries = 0
        real_starts = {start: real_place(start) or start for start in folders}

        # One folder of each rule in turn, so a full drive holds up nothing.
        waiting = deque(
            (start, deque([start]), rules) for start, rules in folders.items()
        )

        while waiting:
            start, places, rules = waiting.popleft()

            for path, linked in _subfolders(places.popleft()):
                entries += 1

                if (
                    self.stopped.is_set() or entries > MAX_ENTRIES
                    or time.monotonic() >= stop_at
                    or len(self.findings) >= MAX_FOUND
                ):
                    return False

                if not linked:
                    if path is not None:
                        places.append(path)

                    continue

                real = real_place(path)

                if not real:
                    continue

                if _inside(real, start) or _inside(real, real_starts[start]):
                    for rule in rules:
                        self.note_link(rule, path, real, None)
                else:
                    self.check_link(rules, path, real)

            if places:
                waiting.append((start, places, rules))

        return True

    def check_link(self, rules, link, real):
        whole = {(rule.action, rule.tool) for rule in rules}

        for rule in rules:
            # Blocked for reading is blocked for editing too.
            if rule.tool == "Edit" and (rule.action, "Read") in whole \
                    and rule.action == "deny":
                continue

            self.note_link(rule, link, real, self.report(
                rule, link, real, ["**"] if real.is_dir() else []
            ))

    def note_link(self, rule, link, real, finding):
        if len(self.links) < MAX_LINKS:
            self.links.append(Link(
                rule.label, rule.action, rule.rule, link, real,
                result_text(finding) if finding else COVERED,
                bool(finding and finding.serious)
            ))

    def report(self, rule, link, real, rest):
        """Add and return a finding, unless the real place is covered."""

        if self.covered(rule.action, rule.tool, real):
            return None

        # A stronger rule there leaves nothing open.
        if rule.action == "ask" and self.covered("deny", rule.tool, real):
            return None

        serious = rule.action != "allow"
        fix = None

        if serious:
            what = "blocked" if rule.action == "deny" else "asked about"
            text = (f"The real place is not {what} under its own path. "
                    "Claude can still get to it there.")
        elif self.covered("deny", rule.tool, real):
            text = "This leads to a blocked place, so it stays blocked."
        else:
            text = ("Claude may still ask here. A rule that allows something "
                    "has to cover the real place too.")

        if serious or "stays" not in text:
            try:
                location = absolute_location(real)
                fix = rule.action, f"{rule.tool}({'/'.join(
                    [location.rstrip('/') if rest else location, *rest]
                )})"
            except ValueError:
                pass            # Its name would act as a wildcard.

        finding = Finding(rule.label, rule.action, rule.rule, link, real,
                          text, serious, fix)

        if finding not in self.findings:
            self.findings.append(finding)

        return finding


def _subfolders(folder):
    """List (path, whether it is a link). Plain files have no path."""

    try:
        with os.scandir(folder) as items:
            for item in items:
                try:
                    if item.is_symlink() or item.is_junction():
                        yield folder / item.name, True
                    elif item.is_dir():
                        yield folder / item.name, False
                    else:
                        yield None, False
                except OSError:
                    continue
    except OSError:
        return
