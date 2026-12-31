"""Typed paths with wildcards: checks, corrections, words and examples.

Claude Code reads paths in rules like .gitignore files do: * stands for any
text in one name, ? for one character, and ** for any number of folders.
"""

import os
import re
import threading
import time

from collections import deque
from pathlib import PurePosixPath, PureWindowsPath


# How long a search for examples may take, and how much it may look at.
MAX_SECONDS = 3
MAX_ENTRIES = 50_000
MAX_FOUND = 200


class PatternError(ValueError):
    """Says what is wrong. "correction" is a path that works, or None."""

    def __init__(self, message, correction=None):
        super().__init__(message)
        self.correction = correction


def has_wildcard(text):
    return any(char in str(text) for char in "*?")


# ---------------------------------------------------------------- Check a path

def read_path(text, folder, home, base=None, windows=os.name == "nt"):
    """Return (path, whether it is a folder), or raise a PatternError.

    base is the open project. It helps to correct names without a full path.
    """

    kind = PureWindowsPath if windows else PurePosixPath
    problems = []
    text = text.strip().strip('"').strip()

    if not text:
        raise PatternError("Type a full path.")

    rule = re.fullmatch(r"(?:Read|Edit)\((.*)\)", text)

    if rule:
        text = rule[1]
        problems.append("Type only the path, without Read(...) or Edit(...).")

    text, root = _find_root(text, home, base, windows, problems)
    names = re.split(r"[\\/]" if windows else "/", text)
    names = _correct_names(names, windows, problems)

    if problems:
        correction = names and str(kind(root, *names))
        raise PatternError(" ".join(dict.fromkeys(problems)),
                           correction or None)

    if names and names[-1] == "**":
        # Everything in a folder is what a rule for the folder covers anyway.
        names.pop()
        folder = True
    elif names and has_wildcard(names[-1]):
        folder = False

    return kind(root, *names), folder or not names


def _find_root(text, home, base, windows, problems):
    """Return (the rest of the path, where it starts)."""

    if re.match(r"~(?=[\\/]|$)" if windows else r"~(?=/|$)", text):
        problems.append("~ is short for your user folder. Type the full path.")
        text = str(home) + text[1:]

    if not windows:
        if text.startswith("/"):
            return text, "/"

        if base and not text.startswith("~"):
            problems.append("This is not a full path. It could be in the "
                            "open project.")
            return f"{base}/{text}", "/"

        raise PatternError(
            "Type a full path that starts with /, such as /mnt/usb."
        )

    if text.startswith("\\\\") or re.match(r"//[^/]{2,}", text):
        raise PatternError(
            "Network folders work only through a drive letter. Connect the "
            "folder as a drive first."
        )

    slashes = re.fullmatch(r"//?([A-Za-z])(/.*)?", text)

    if slashes:
        problems.append("Start with the drive letter.")
        text = f"{slashes[1]}:{slashes[2] or '/'}"

    drive = re.fullmatch(r"([A-Za-z]):(.*)", text, re.DOTALL)

    if not drive and base and text[0] not in "\\/" and ":" not in text:
        problems.append("This is not a full path. It could be in the open "
                        "project.")
        drive = re.fullmatch(r"([A-Za-z]):(.*)", f"{base}\\{text}", re.DOTALL)

    if not drive:
        raise PatternError(
            "Type a full path that starts with a drive letter, such as "
            "Y:\\Photos."
        )

    if drive[2] and drive[2][0] not in "\\/":
        problems.append("A \\ is missing after the drive letter.")

    return drive[2], f"{drive[1].upper()}:\\"


def _correct_names(names, windows, problems):
    """Return names that work. Empty if there is no good guess."""

    result = []

    for name in names:
        if name in ("", "."):
            continue

        if name == "..":
            problems.append('Type the path without "..".')

            if not result:
                return []

            result.pop()
            continue

        allowed = "".join(
            char for char in name if char.isprintable()
            and not (windows and char in '<>:"|') and char != "\\"
        )

        if allowed != name:
            problems.append("A name cannot hold these characters: "
                            + " ".join(sorted(
                                char for char in set(name) - set(allowed)
                                if char.isprintable()
                            )))

        if re.search(r"[\[\]!]", allowed):
            problems.append("[ ] and ! have a special meaning in rules. A ? "
                            "stands for any one character instead.")
            allowed = re.sub(r"[\[\]!]", "?", allowed)

        if "**" in allowed and allowed != "**":
            problems.append("** stands for folders, so it must be on its own "
                            "between two slashes.")
            start, _, rest = allowed.partition("**")
            rest = rest.lstrip("*")

            if not start:
                result.append("**")

            allowed = re.sub(r"\*+", "*", f"{start}*{rest}") \
                if start or rest else "**"

        if allowed == "**" and result and result[-1] == "**":
            if name == "**":
                problems.append("One ** is enough.")

            continue

        if allowed:
            result.append(allowed)

    return result


def widen(path):
    """Return a path that covers any depth instead of one level, or None."""

    root, *names = path.parts

    if "*" not in names[:-1]:
        return None

    wide = []

    for index, name in enumerate(names):
        name = "**" if name == "*" and index < len(names) - 1 else name

        if name != "**" or not wide or wide[-1] != "**":
            wide.append(name)

    return type(path)(root, *wide)


# ----------------------------------------------------------------------- Words

def split_pattern(path):
    """Return (the fixed start, names in between, the last name)."""

    root, *names = path.parts
    fixed = 0

    while fixed < len(names) - 1 and not has_wildcard(names[fixed]):
        fixed += 1

    return type(path)(root, *names[:fixed]), names[fixed:-1], names[-1]


def describe(path, folder):
    """Say in plain words what a rule for this path covers."""

    if len(path.parts) == 1:
        return f"This covers everything on {path}"

    if not has_wildcard(path):
        return (
            f"This covers the folder {path} and everything in it."
            if folder else f"This covers one file: {path}"
        )

    start, between, name = split_pattern(path)

    if name == "*" and not between:
        return f"This covers everything in {start}, including its subfolders."

    thing = "folders" if folder else "files"
    text = f"This covers all {thing} {_describe_name(name)}"
    text += ", and everything in them, " if folder else " "

    if not between:
        text += f"directly in {start}, but not in its subfolders."
    elif between == ["**"]:
        text += f"in {start} and all its subfolders, at any depth."
    elif between == ["*"]:
        text += (f"in folders exactly one level below {start}, so not in "
                 f"{start} itself and not deeper down.")
    else:
        text += f"in places like {start.joinpath(*between)}."

        if "*" in "".join(between).replace("**", ""):
            text += " * stands for any text in one folder name."
        if "**" in between:
            text += " ** stands for any number of folders, or none."

    if "?" in "".join((*between, name)):
        text += " ? stands for one character."

    return text


def _describe_name(name):
    if not has_wildcard(name):
        return f"named {name}"
    if name == "*":
        return "with any name"

    start, star, end = name.partition("*")

    if star and not has_wildcard(start + end):
        if not start:
            return f"whose name ends in {end}"
        if not end:
            return f"whose name starts with {start}"

        return f"whose name starts with {start} and ends in {end}"

    return f"with names like {name}"


def made_up_examples(path):
    """Return ([paths that match], [similar paths that do not])."""

    start, between, name = split_pattern(path)
    name = name.replace("*", "example").replace("?", "a")

    def fill(any_depth, one):
        names = []

        for part in between:
            names += any_depth if part == "**" else [
                one if part == "*" else
                part.replace("*", "example").replace("?", "a")
            ]

        return start.joinpath(*names, name)

    if "**" in between:
        found = [fill(folders, "dir1")
                 for folders in ([], ["dir1"], ["dir1", "dir2"])]
        return found, []

    if "*" in between:
        other = []

        if between == ["*"]:
            other = [start / name, start / "dir1" / "dir2" / name]

        return [fill([], "dir1"), fill([], "dir2")], other

    return [fill([], "")], [] if between or path.name == "*" else [
        start / "dir1" / name
    ]


# -------------------------------------------------------------------- Examples

class ExampleSearch(threading.Thread):
    """Finds what a path covers now. It reads names only, never contents.

    folder is True for folders only, and False or None for both.
    """

    def __init__(self, path, folder, max_seconds=MAX_SECONDS,
                 max_entries=MAX_ENTRIES):
        super().__init__(daemon=True)
        self.path = path
        self.folder = folder
        self.max_seconds = max_seconds
        self.max_entries = max_entries
        self.found = []             # (path, whether it is a folder)
        self.complete = False
        self.stopped = threading.Event()

    def stop(self):
        self.stopped.set()

    def run(self):
        root, *names = self.path.parts
        stop_at = time.monotonic() + self.max_seconds
        waiting = deque([(type(self.path)(root), 0)])
        seen = set()
        entries = 0

        while waiting:
            folder, index = waiting.popleft()
            last = index == len(names) - 1

            if index >= len(names):
                self.add(folder, True, seen)
                continue

            name = names[index]

            if not has_wildcard(name):
                if not last:
                    waiting.append((folder / name, index + 1))
                elif os.path.lexists(folder / name):
                    self.add(folder / name, os.path.isdir(folder / name), seen)

                if time.monotonic() >= stop_at:
                    return

                continue

            if name == "**":
                waiting.append((folder, index + 1))

            pattern = None if name == "**" else _name_pattern(name)

            for item in self.list_folder(folder):
                entries += 1

                if (
                    self.stopped.is_set() or entries > self.max_entries
                    or time.monotonic() >= stop_at
                    or len(self.found) >= MAX_FOUND
                ):
                    return

                path, is_folder, linked = item

                if pattern and not pattern.fullmatch(path.name):
                    continue

                if pattern and last:
                    self.add(path, is_folder, seen)
                elif is_folder and not linked:
                    waiting.append((path, index + (pattern is not None)))

        self.complete = True

    @staticmethod
    def list_folder(folder):
        try:
            with os.scandir(folder) as items:
                for item in items:
                    linked = item.is_symlink() or item.is_junction()

                    try:
                        is_folder = item.is_dir()
                    except OSError:
                        is_folder = False

                    yield folder / item.name, is_folder, linked
        except OSError:
            return

    def add(self, path, is_folder, seen):
        if path not in seen and (is_folder or not self.folder):
            seen.add(path)
            self.found.append((path, is_folder))


def _name_pattern(name):
    return re.compile("".join(
        {"*": ".*", "?": "."}.get(char, re.escape(char)) for char in name
    ), re.DOTALL | (re.I if os.name == "nt" else 0))
