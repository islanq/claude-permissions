"""Gather evidence about a project, and review, check or compare permissions.

    python project_permissions.py scan <folder>
    python project_permissions.py review <folder>
    python project_permissions.py overview <folder with projects>
    python project_permissions.py check <file.json> --project <folder>
    python project_permissions.py compare <summary.json> --project <folder>

All of them only read. They name possible secret files but never open them.
"review", "overview" and "compare" also read the permissions in Claude Code's settings
files. "check" is for files that the app imports, "compare" for summaries that
it exports.
"""

import argparse
import json
import ntpath
import os
import posixpath
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import tomllib

from collections import Counter, deque
from difflib import SequenceMatcher
from fnmatch import fnmatchcase
from pathlib import Path


# ---------------------------------------------------------------- What to know

MAX_DEPTH = 8
MAX_FILE_SIZE = 512 * 1024
MAX_LISTED = 80
RECENT_COMMITS = 100

# Characters with special meaning in rules. Parentheses are literal, and so
# is ! unless a path starts with it.
SPECIAL_CHARACTERS = "*?[]\\\r\n"

STACKS = {
    "package.json": "Node.js", "tsconfig*.json": "TypeScript",
    "deno.json*": "Deno", "pyproject.toml": "Python", "setup.py": "Python",
    "setup.cfg": "Python", "requirements*.txt": "Python",
    "pipfile": "Python", "environment.yml": "Conda", "cargo.toml": "Rust",
    "go.mod": "Go", "go.work": "Go", "pom.xml": "Java",
    "build.gradle*": "Java or Kotlin", "settings.gradle*": "Java or Kotlin",
    "*.sln": ".NET", "*.slnx": ".NET", "*.csproj": ".NET",
    "*.fsproj": ".NET", "*.vbproj": ".NET", "composer.json": "PHP",
    "gemfile": "Ruby", "mix.exs": "Elixir", "pubspec.yaml": "Dart",
    "package.swift": "Swift", "cmakelists.txt": "CMake", "makefile": "Make",
    "dockerfile*": "Docker", "docker-compose*.y*ml": "Docker Compose",
    "compose*.y*ml": "Docker Compose", "*.tf": "Terraform",
    "mkdocs.y*ml": "MkDocs", "project.godot": "Godot",
    "*.uproject": "Unreal Engine", "*.code-workspace": "VS Code workspace",
}

# Files that say what a project is, for Claude to read next.
KEY_FILES = tuple(STACKS) + (
    "readme*", "claude.md", "agents.md", "contributing*", ".gitignore",
    "pnpm-workspace.yaml", "lerna.json",
)

# Text files searched line by line for ../ paths.
TEXT_FILES = (
    "go.mod", "go.work", "*.csproj", "*.fsproj", "*.vbproj", "*.sln",
    "*.slnx", "pom.xml", "*.gradle", "*.gradle.kts", "cmakelists.txt",
    "makefile", "requirements*.txt", "gemfile", "pubspec.yaml",
    "mkdocs.y*ml", "docker-compose*.y*ml", "compose*.y*ml",
    "pnpm-workspace.yaml", "*.config.js", "*.config.cjs", "*.config.mjs",
    "*.config.ts",
)
JSON_FILES = (
    "package.json", "tsconfig*.json", "jsconfig.json", "composer.json",
    "lerna.json", "deno.json*", "*.code-workspace",
)
TOML_FILES = ("pyproject.toml", "cargo.toml")
COMPOSE_FILES = ("docker-compose*.y*ml", "compose*.y*ml")

# Folders that are never opened.
NEVER_OPEN = {
    **dict.fromkeys((
        "node_modules", "bower_components", ".venv", "site-packages",
        "__pypackages__", ".pnpm-store", ".bundle",
    ), "dependencies"),
    **dict.fromkeys((
        "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache",
        ".cache", ".tox", ".nox", ".gradle", ".terraform", ".parcel-cache",
        ".turbo", ".ipynb_checkpoints", ".hypothesis", ".dart_tool",
        ".eggs", ".vs",
    ), "cache"),
    **dict.fromkeys((
        ".next", ".nuxt", ".output", ".svelte-kit", "htmlcov",
        ".nyc_output",
    ), "generated"),
    ".git": "git data", ".hg": "git data", ".svn": "git data",
    ".claude": "Claude settings",
}

# Folders whose names are only a hint: not opened unless git tracks them.
# Those with patterns also need such a file beside them.
SOMETIMES_OPEN = {
    "dist": ("generated", ()), "build": ("generated", ()),
    "out": ("generated", ()), "coverage": ("generated", ()),
    "target": ("generated", ("cargo.toml", "pom.xml", "build.sbt")),
    "bin": ("generated", ("*.csproj", "*.fsproj", "*.vbproj")),
    "obj": ("generated", ("*.csproj", "*.fsproj", "*.vbproj")),
    "vendor": ("dependencies", ("go.mod", "composer.json", "gemfile")),
    "pods": ("dependencies", ("podfile",)),
}

ROLE_NAMES = {
    "secrets": "secrets .secrets secret credentials private_keys .ssh .aws "
               ".gnupg",
    "ci": ".github .gitlab .circleci .buildkite",
    "hooks": ".husky .githooks hooks",
    "migrations": "migrations migrate alembic",
    "deployment": "deploy deployment deployments infra infrastructure "
                  "terraform k8s kubernetes helm ansible charts",
    "tests": "test tests __tests__ spec specs e2e testing fixtures cypress "
             "androidtest",
    "docs": "doc docs documentation wiki",
    "config": "config configs conf settings .vscode .idea .devcontainer "
              ".config",
    "data": "data datasets dataset samples",
    "assets": "assets public static images img media fonts",
    "scripts": "scripts tools",
    "generated": "output outputs generated logs log tmp temp",
    "source": "src source lib libs app apps packages pkg cmd internal server "
              "client backend frontend api components pages core crates "
              "modules services",
}
NAME_ROLES = {
    name: role for role, names in ROLE_NAMES.items() for name in names.split()
}

FILE_KINDS = {
    "source": ".py .pyi .js .jsx .mjs .cjs .ts .tsx .vue .svelte .go .rs "
              ".java .kt .kts .scala .cs .fs .vb .c .h .cc .cpp .hpp .m .mm "
              ".swift .rb .php .ex .exs .erl .dart .lua .r .jl .sh .ps1 "
              ".css .scss .sass .html .ipynb .gd .sql",
    "docs": ".md .mdx .rst .adoc .tex",
    "data": ".csv .tsv .parquet .jsonl .ndjson .feather .xlsx .sqlite .db "
            ".npy .npz .h5",
    "assets": ".png .jpg .jpeg .gif .svg .webp .ico .woff .woff2 .ttf .mp3 "
              ".mp4 .wav",
    "config": ".json .yml .yaml .toml .ini .cfg .conf",
}
KIND_BY_SUFFIX = {
    suffix: kind for kind, suffixes in FILE_KINDS.items()
    for suffix in suffixes.split()
}

# Name patterns, and whether such files nearly always hold secrets.
SECRET_FILES = (
    (".env", True), (".env.*", True), ("*.env", True), ("id_rsa", True),
    ("id_ed25519", True), ("id_ecdsa", True), ("id_dsa", True),
    ("*.p12", True), ("*.pfx", True), ("*.jks", True), ("*.keystore", True),
    ("*.kdbx", True), ("*.ppk", True), (".netrc", True), ("_netrc", True),
    (".pgpass", True), (".git-credentials", True), (".htpasswd", True),
    ("credentials", True), ("credentials.*", True), ("secret.*", True),
    ("secrets.*", True), ("client_secret*.json", True),
    ("service-account*.json", True), ("service_account*.json", True),
    ("*.tfvars", True), ("*.tfstate", True), ("*.tfstate.backup", True),
    ("local.settings.json", True), ("master.key", True), ("*.pem", False),
    ("*.key", False), (".npmrc", False), (".pypirc", False),
)
TEMPLATE_WORDS = {
    "example", "sample", "template", "tmpl", "dist", "defaults", "schema",
}

# Config keys that say what a folder is for. The last part of the key counts.
KEY_ROLES = {
    **dict.fromkeys(("outDir", "declarationDir", "distDir"), "generated"),
    **dict.fromkeys(("testpaths", "test", "tests"), "tests"),
    **dict.fromkeys((
        "rootDir", "where", "from", "include", "workspaces", "members",
        "package-dir", "packages",
    ), "source"),
    "doc": "docs", "docs_dir": "docs",
}

# Keys whose values are not places the project uses.
IGNORED_KEYS = {
    "description", "keywords", "version", "exclude", "extend-exclude",
    "ignore", "omit", "files.exclude", "authors", "license",
}

# Folders that hold passwords or keys on many computers.
SENSITIVE_OUTSIDE = {".ssh", ".aws", ".kube", ".gnupg", ".docker", ".azure"}


# ----------------------------------------------------------------------- Paths

def matches(name, patterns):
    return any(fnmatchcase(name.lower(), pattern) for pattern in patterns)


def usable_in_rule(path):
    return not path.lstrip("/").startswith("!") and not any(
        char in path for char in SPECIAL_CHARACTERS
    )


def is_network(path):
    return str(path).replace("\\", "/").startswith("//")


def looks_absolute(value):
    return bool(ntpath.splitdrive(value)[0]) or value.startswith(("/", "\\"))


def is_broad(path):
    """Tell whether a path is a whole drive or somebody's home folder."""

    path = path.replace("\\", "/")
    drive, rest = ntpath.splitdrive(path)
    rest = posixpath.normpath("/" + rest.lstrip("/")).lstrip("/")

    return not rest or bool(
        re.fullmatch(r"root|(?:home|users)/[^/]+|home|users", rest, re.I)
    )


def same_or_inside(path, folder):
    path, folder = (os.path.normcase(os.path.normpath(p))
                    for p in (path, folder))

    try:
        # On Linux, commonpath writes a leading // as /, so do so for both.
        return os.path.commonpath([path, folder]) == os.path.commonpath(
            [folder]
        )
    except ValueError:
        return False


def secret_kind(name):
    """Return True, False (only possible) or None (not a secret name)."""

    name = name.lower()

    if TEMPLATE_WORDS & set(re.split(r"[.\-_]", name)):
        return None

    # Code such as credentials.py handles secrets but should not hold them.
    if KIND_BY_SUFFIX.get(posixpath.splitext(name)[1]) in ("source", "docs"):
        return None

    return next(
        (sure for pattern, sure in SECRET_FILES if fnmatchcase(name, pattern)),
        None
    )


# ------------------------------------------------------------------------- Git

class Git:
    """Read-only questions to git, with the project's programs turned off."""

    def __init__(self, root, deadline):
        self.root = root
        self.deadline = deadline
        self.program = shutil.which("git")

        # Windows also looks in the current folder, which could be the
        # project: never start a program that the project brought along.
        if self.program and (
            not os.path.isabs(self.program)
            or same_or_inside(self.program, root)
        ):
            self.program = None

        self.active = self.run("rev-parse", "--is-inside-work-tree") == "true\n"
        self.tracked = self.tracked_folders() if self.active else set()

    def run(self, *arguments, text=None):
        """Return git's output, or an empty string if it fails."""

        remaining = min(15, self.deadline - time.monotonic())

        if not self.program or remaining <= 0:
            return ""

        environment = {
            name: value for name, value in os.environ.items()
            if not name.upper().startswith("GIT_")
        }
        environment.update(
            GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0",
            GIT_NO_LAZY_FETCH="1"
        )

        try:
            result = subprocess.run(
                [self.program, "--no-pager", "-c", "core.fsmonitor=false",
                 "-c", "core.hooksPath=", "-c", "core.quotePath=false",
                 "-c", "log.showSignature=false", *arguments],
                cwd=self.root, env=environment, timeout=remaining,
                input=os.fsencode(text or ""),
                capture_output=True
            )
        except (OSError, subprocess.TimeoutExpired):
            return ""

        return result.stdout.decode("utf-8", "surrogateescape")

    def tracked_folders(self):
        folders = set()

        for name in self.run("ls-files", "-z").split("\0"):
            while "/" in name:
                name = name.rpartition("/")[0]

                if name in folders:
                    break

                folders.add(name)

        return folders

    def ignored(self, paths):
        """Return the project-relative paths that git leaves out."""

        if not self.active or not paths:
            return set()

        output = self.run("check-ignore", "--stdin", "-z",
                          text="\0".join(paths) + "\0")
        return set(output.split("\0")) - {""}

    def commit_counts(self):
        """Count, for every folder, the recent commits that changed it."""

        counts = Counter()

        if not self.active:
            return counts

        output = self.run(
            "log", f"-{RECENT_COMMITS}", "--name-only", "--no-renames",
            "--relative", "--format=%x00"
        )

        for commit in output.split("\0"):
            folders = set()

            for name in commit.splitlines():
                while "/" in name:
                    name = name.rpartition("/")[0]
                    folders.add(name)

            counts.update(folders)

        return counts


# ------------------------------------------------------------ Reading manifests

def read_text(path):
    """Read a small ordinary file. Links and special files are refused."""

    information = os.lstat(path)

    if not stat.S_ISREG(information.st_mode):
        raise OSError("not an ordinary file")

    if information.st_size > MAX_FILE_SIZE:
        raise OSError("too large")

    return Path(path).read_text(encoding="utf-8-sig", errors="replace")


def strip_comments(text):
    """Turn JSON with comments and trailing commas into plain JSON."""

    string = r'"(?:\\.|[^"\\])*"'
    text = re.sub(
        rf"({string})|//[^\n]*|/\*.*?\*/", lambda m: m[1] or " ", text,
        flags=re.S
    )
    return re.sub(rf"({string})|,(?=\s*[\]}}])", lambda m: m[1] or "", text)


def strings(value, key=""):
    """Yield (key, text) for every string in nested data."""

    if isinstance(value, dict):
        for name, item in value.items():
            yield from strings(item, f"{key}.{name}" if key else name)

    elif isinstance(value, list):
        for item in value:
            yield from strings(item, key)

    elif isinstance(value, str):
        yield key, value


PARENT_PATH = re.compile(r"(?<![\w.\\/$})])\.\.[\\/](?:[\w.@+ -]*[\w@+-][\\/]?|"
                         r"\.\.[\\/])*")
VOLUME = re.compile(r"""^\s*-\s*["']?([A-Za-z]:[\\/][^"':\s]*|[^"':\s]+):/""")
LONG_VOLUME = re.compile(r"""^\s*-?\s*(?:source|context|build|path)\s*:\s*"""
                         r"""["']?([^"'\s#]+)""")
LIST_ITEM = re.compile(r"""^\s*-\s*["']?([^"'\s#!][^"'\s#]*)""")


def references(name, text):
    """Yield (place, key, path) for paths that one manifest mentions."""

    if matches(name, JSON_FILES + TOML_FILES):
        if matches(name, TOML_FILES):
            data = tomllib.loads(text)
        else:
            data = json.loads(strip_comments(text))

        for key, value in strings(data):
            if IGNORED_KEYS & {key, *key.split(".")}:
                continue

            command = key.startswith("scripts.")
            linked = re.search(r"\b(?:file|link|portal):(?://)?(\S+)", value)

            if linked:
                yield f"{name} ({key})", key, linked[1]
            elif command or " " in value:
                for match in PARENT_PATH.finditer(value):
                    yield f"{name} ({key})", key, match[0].split(" ")[0]
            elif not value.startswith("/") or not matches(
                name, ("package.json", "composer.json", "deno.json*")
            ):
                yield f"{name} ({key})", key, value

        return

    for number, line in enumerate(text.splitlines(), 1):
        place = f"{name} line {number}"
        found = [match[0].strip() for match in PARENT_PATH.finditer(line)]

        if matches(name, COMPOSE_FILES):
            match = VOLUME.match(line) or LONG_VOLUME.match(line)

            # A bare name is a Docker volume, not a folder.
            if match and match[1].startswith((".", "/", "~", "\\")):
                found = [match[1]]
            elif match and match[1][1:2] == ":":
                found = [match[1]]

        elif name.lower() == "pnpm-workspace.yaml":
            match = LIST_ITEM.match(line)
            found = [match[1]] if match else found

        for path in found:
            yield place, "packages" if name.startswith("pnpm") else "", path


# ------------------------------------------------------------------------ Scan

class Folder:
    """What the scan learned about one folder."""

    def __init__(self, path):
        self.path = path            # Relative to the project, "" for itself.
        self.name = posixpath.basename(path)
        self.files = []
        self.kinds = Counter()      # Counts files in subfolders too.
        self.role = None
        self.sure = False
        self.evidence = []

    def suggest(self, role, reason, sure=False):
        """Add evidence. Sure evidence replaces a role that was a guess."""

        if reason not in self.evidence and len(self.evidence) < 6:
            self.evidence.append(reason)

        if role and (not self.role or sure and not self.sure):
            self.role, self.sure = role, sure


class Scan:

    def __init__(self, root, max_entries, max_seconds):
        self.root = str(root)
        self.max_entries = max_entries
        self.max_seconds = max_seconds
        self.deadline = time.monotonic() + max_seconds
        self.entries = 0
        self.folders = {}
        self.closed = {}            # Path: (role, reason, sure)
        self.mentions = {}          # Closed path: where it is named
        self.manifests = []
        self.key_files = []
        self.secrets = {}
        self.outside = {}
        self.links = []
        self.unreadable = []
        self.nested_git = []
        self.limits = []

    def limit(self, message):
        if message not in self.limits:
            self.limits.append(message)

    def out_of_time(self):
        if time.monotonic() < self.deadline:
            return False

        self.limit(f"Stopped after the time limit of {self.max_seconds:g} "
                   "seconds. Some folders were not looked at.")
        return True

    def run(self):
        self.git = Git(self.root, self.deadline)
        self.walk()
        self.read_manifests()
        self.decide_roles()
        return self.result()

    # Walking

    def walk(self):
        """Visit folders level by level, so a limit cuts off deep ones."""

        waiting = deque([("", 0)])

        while waiting:
            if self.out_of_time():
                return

            path, depth = waiting.popleft()
            listing = self.list_folder(path)

            if listing is None:
                continue

            folder, children = listing
            self.folders[path] = folder

            for name in children:
                child = f"{path}/{name}" if path else name
                closed = self.closed_role(folder, child, name.lower())

                if closed:
                    self.closed[child] = closed
                elif depth < MAX_DEPTH:
                    waiting.append((child, depth + 1))
                else:
                    self.limit(f"Did not look deeper than {MAX_DEPTH} folders "
                               "down.")

            if self.entries >= self.max_entries:
                self.limit(f"Stopped after {self.max_entries} files and "
                           "folders. Some folders were not looked at.")
                return

    def list_folder(self, path):
        """Return (folder, names of subfolders), or None if not useful."""

        folder = Folder(path)
        children = []

        try:
            with os.scandir(os.path.join(self.root, path)) as entries:
                for entry in entries:
                    if self.entries >= self.max_entries:
                        break

                    self.entries += 1
                    child = f"{path}/{entry.name}" if path else entry.name

                    if entry.is_symlink() or entry.is_junction():
                        self.links.append("/" + child)
                    elif entry.is_dir(follow_symlinks=False):
                        children.append(entry.name)
                    elif entry.is_file(follow_symlinks=False):
                        folder.files.append(entry.name)

                        # In a linked work tree, .git is a file.
                        if entry.name == ".git" and path:
                            self.nested_git.append("/" + path)
        except OSError:
            self.unreadable.append("/" + path)
            return None

        # Python virtual environments can have any name.
        if path and "pyvenv.cfg" in folder.files:
            self.closed[path] = ("dependencies", "It is a Python virtual "
                                 "environment (pyvenv.cfg)", True)
            return None

        if path and ".git" in children:
            self.nested_git.append("/" + path)

        folder.files.sort()
        self.note_files(folder)
        return folder, sorted(children)

    def note_files(self, folder):
        prefix = f"{folder.path}/" if folder.path else ""
        kinds = Counter()

        for name in folder.files:
            sure = secret_kind(name)

            if sure is not None:
                self.secrets[prefix + name] = sure
                continue

            kind = KIND_BY_SUFFIX.get(posixpath.splitext(name)[1].lower())
            kinds[kind or "other"] += 1

            if matches(name, KEY_FILES):
                self.key_files.append(prefix + name)

            if matches(name, JSON_FILES + TOML_FILES + TEXT_FILES):
                self.manifests.append((folder.path, name))

        folder.kinds.update(kinds)
        parent = folder.path

        while parent:
            parent = parent.rpartition("/")[0]
            self.folders[parent].kinds.update(kinds)

    def closed_role(self, parent, path, name):
        """Return (role, reason, sure) for folders that stay closed."""

        if name in NEVER_OPEN:
            return NEVER_OPEN[name], f'Named "{name}"', True

        if name in SOMETIMES_OPEN and path not in self.git.tracked:
            role, beside = SOMETIMES_OPEN[name]
            found = [file for file in parent.files if matches(file, beside)]

            if found:
                return role, f'Named "{name}", next to {found[0]}', True
            if not beside:
                return role, f'Named "{name}"', False

        return None

    # Manifests

    def read_manifests(self):
        for folder, name in self.manifests:
            if self.out_of_time():
                return

            path = f"{folder}/{name}" if folder else name

            try:
                text = read_text(os.path.join(self.root, path))

                for place, key, value in references(name, text):
                    prefix = f"{folder}/" if folder else ""
                    self.note_reference(folder, prefix + place, key, value)
            except (OSError, ValueError, RecursionError):
                self.unreadable.append(f"/{path} (could not be understood)")

    def note_reference(self, folder, place, key, value):
        """Record one mentioned path, inside or outside the project."""

        # Cut "packages/*" down to "packages".
        value = re.split(r"[*?{\[]", value.strip(), maxsplit=1)[0]

        if (not value or "$" in value or "\0" in value or len(value) > 300
                or "://" in value):
            return

        home = value.startswith("~/")
        value = value.replace("\\", "/")

        if home:
            target = os.path.join(Path.home(), value[2:])
        else:
            target = os.path.join(self.root, folder, value)

        target = os.path.normpath(target)

        if not home and looks_absolute(value) and os.name != "nt" \
                and not value.startswith("/"):
            # A Windows path in a project that is now on another system.
            self.add_outside(value, place, None)
        elif same_or_inside(target, self.root):
            self.note_mention(folder, target, place, key)
        else:
            self.add_outside(target, place, self.probe(target))

    def note_mention(self, manifest_folder, target, place, key):
        path = os.path.relpath(target, self.root).replace(os.sep, "/")

        if path not in self.folders and path not in self.closed:
            # Perhaps a file, which tells something about its folder.
            path, _, name = path.rpartition("/")

            if path in self.folders and name not in self.folders[path].files:
                return

        if path in ("", ".", manifest_folder):
            return

        role = KEY_ROLES.get(key.rpartition(".")[2])
        reason = f"Named in {place}"

        if path in self.closed:
            old = self.closed[path]
            self.closed[path] = (old[0], old[1], True)
            self.mentions.setdefault(path, reason)
        elif path in self.folders:
            folder = self.folders[path]

            # "include" can list tests as well: a clear name wins.
            if role == "source" and NAME_ROLES.get(
                folder.name.lower(), "source"
            ) != "source":
                role = None

            folder.suggest(role, reason, sure=role is not None)

    def probe(self, target):
        """Return "folder", "file", "link", "missing", or None if unknown."""

        # Even asking about a network path can send the user's sign-in to
        # another computer, and other drives may be slow or off limits.
        if is_network(target) or (
            os.path.splitdrive(target)[0].lower()
            != os.path.splitdrive(self.root)[0].lower()
        ):
            return None

        try:
            information = os.lstat(target)
        except (OSError, ValueError):
            return "missing"

        if stat.S_ISLNK(information.st_mode) or os.path.isjunction(target):
            return "link"

        return "folder" if stat.S_ISDIR(information.st_mode) else "file"

    def add_outside(self, target, place, kind):
        suffix = posixpath.splitext(target.replace("\\", "/"))[1]

        # Only folders can be added, so use the folder of a file.
        if kind == "file" or kind in (None, "missing") and suffix:
            target = os.path.dirname(target)

        if same_or_inside(self.root, target) and same_or_inside(
            target, self.root
        ):
            return

        try:
            shown = os.path.relpath(target, self.root)
        except ValueError:
            shown = target

        # A long climb is harder to read than the full path.
        if shown.count("..") > 3 or is_network(target) or kind is None:
            shown = target

        shown = shown.replace("\\", "/")
        item = self.outside.setdefault(shown, {
            "folder": shown,
            "exists": None if kind is None else kind != "missing",
            "found_in": [],
        })

        if kind is None:
            item["note"] = "Not checked, because it is on another drive, " \
                           "computer or system."
        elif kind == "link":
            item["note"] = "This is a link to another place."

        if is_broad(target) or same_or_inside(Path.home(), target):
            item["warning"] = "Far too broad: a drive or home folder."
        elif same_or_inside(self.root, target):
            item["warning"] = "Too broad: it contains this project and " \
                              "everything next to it."
        elif SENSITIVE_OUTSIDE & set(target.replace("\\", "/").split("/")):
            item["warning"] = "Usually holds passwords or keys."

        if place not in item["found_in"] and len(item["found_in"]) < 5:
            item["found_in"].append(place)

    # Deciding

    def decide_roles(self):
        self.ignored = self.git.ignored(
            [*filter(None, self.folders), *self.closed, *self.secrets]
        )
        self.commits = self.git.commit_counts()

        for path, folder in self.folders.items():
            name = folder.name.lower()

            if not path:
                continue

            own = [file for file in folder.files if matches(file, STACKS)]

            if own:
                folder.suggest(None, f"Has its own {own[0]}")

            if name in NAME_ROLES:
                folder.suggest(NAME_ROLES[name], f'Named "{folder.name}"')

            if "__init__.py" in folder.files:
                folder.suggest("source", "Is a Python package")

            if path in self.ignored:
                # Secrets and data are often ignored too, but not built.
                role = None if folder.role in ("secrets", "data") \
                    else "generated"
                folder.suggest(role, "Files here are ignored by git", True)

            if name in SOMETIMES_OPEN and path in self.git.tracked:
                folder.suggest(None, "Its name suggests output, but its "
                               "files are kept in git")

            total = folder.kinds.total()

            if total:
                kind, count = folder.kinds.most_common(1)[0]

                if kind != "other":
                    folder.suggest(
                        kind if count * 2 > total else None,
                        f"{count} of {total} files are {kind}"
                    )

    def listed(self, path):
        """Tell whether a folder adds something its parent does not say."""

        if "/" not in path:
            return True

        parent = path.rpartition("/")[0]

        if path in self.closed:
            # Python makes a cache beside every module: one is enough.
            return self.closed[path][0] != "cache" and (
                parent in self.projects
            )

        folder = self.folders[path]
        named = any(item.startswith("Named in") for item in folder.evidence)
        different = folder.name.lower() in NAME_ROLES and (
            folder.role != self.folders[parent].role
        )
        return bool(
            path in self.projects or parent in self.projects or named
            or different
        )

    def describe(self, path):
        if path in self.closed:
            role, reason, sure = self.closed[path]
            evidence = [reason, "Not looked inside"]

            if path in self.mentions:
                evidence.append(self.mentions[path])

            if path in self.ignored:
                evidence.append("Files here are ignored by git")
                sure = True
        else:
            folder = self.folders[path]
            role, sure = folder.role or "unknown", folder.sure
            evidence = folder.evidence or [
                "No clear signs of its purpose"
            ]

        item = {"path": "/" + path, "role": role,
                "certainty": "strong" if sure else "weak",
                "evidence": evidence}

        if self.git.active and path in self.folders:
            item["recent_commits"] = self.commits[path]

        if not usable_in_rule(path):
            item["usable_in_rule"] = False

        return item

    def status(self, stacks):
        """Return (status, message) for the scanned folder as a whole."""

        top = self.folders.get("")

        if top is None:
            return "unreadable", "This folder could not be read."

        if not self.entries:
            return "empty", "This folder is empty, so nothing can be judged."

        root_stacks = [f for f in top.files if matches(f, STACKS)]
        git_here = ".git" in self.closed or ".git" in top.files
        children = {
            path.split("/")[1] for path in self.nested_git
        } | {path.split("/")[0] for path in self.projects}

        if not root_stacks and not git_here and len(children) > 1:
            return "several projects", (
                "This folder seems to hold several projects. Ask which one "
                "to use, and scan that one."
            )

        if stacks or git_here or top.kinds["source"]:
            return "project", "This looks like a project."

        return "not a project", (
            "Found no project files, git data or code. Ask what this folder "
            "is for before suggesting anything."
        )

    def result(self):
        stacks = {}
        self.projects = set()

        for path, folder in self.folders.items():
            for name in folder.files:
                for pattern, stack in STACKS.items():
                    if fnmatchcase(name.lower(), pattern):
                        places = stacks.setdefault(stack, [])

                        if len(places) < 5:
                            places.append(f"/{path}/{name}" if path
                                          else f"/{name}")
                        if path:
                            self.projects.add(path)

        status, message = self.status(stacks)
        paths = sorted(
            (path for path in {**self.folders, **self.closed}
             if path and self.listed(path)),
            key=lambda path: (path.count("/"), path)
        )
        self.shorten(paths, "folders")
        secrets = sorted(self.secrets, key=lambda path: not self.secrets[path])
        self.shorten(secrets, "possible secret files")

        return {
            "status": status,
            "message": message,
            "project": os.path.basename(self.root),
            "root": self.root.replace("\\", "/"),
            "git": self.git.active,
            "stacks": stacks,
            "folders": [self.describe(path) for path in paths],
            "files_at_top": self.shorten(
                [] if "" not in self.folders else
                list(self.folders[""].files), "files at the top"
            ),
            "read_next": self.shorten(
                sorted(self.key_files, key=lambda p: p.count("/")),
                "files to read", 25
            ),
            "possible_secrets": [self.describe_secret(p) for p in secrets],
            "outside": self.shorten(
                list(self.outside.values()), "outside folders"
            ),
            "nested_git_projects": self.shorten(
                sorted(self.nested_git), "nested git projects"
            ),
            "links_not_followed": self.shorten(sorted(self.links), "links"),
            "unreadable": self.shorten(
                self.unreadable, "unreadable places"
            ),
            "limits_hit": self.limits,
        }

    def shorten(self, items, what, maximum=MAX_LISTED):
        if len(items) > maximum:
            self.limit(f"Listed only {maximum} of {len(items)} {what}.")
            del items[maximum:]

        return items

    def describe_secret(self, path):
        why = "Its name nearly always means secrets" if self.secrets[path] \
            else "Its name can mean secrets, but not always"

        if path in self.ignored:
            why += "; ignored by git"

        item = {"path": "/" + path, "why": why + ". Not opened."}

        if not usable_in_rule(path):
            item["usable_in_rule"] = False

        return item


def show(result):
    """Print JSON with one list item per line: short, but still readable."""

    lines = []

    for key, value in result.items():
        if isinstance(value, list) and value and isinstance(value[0], dict):
            items = ",\n  ".join(json.dumps(item) for item in value)
            text = f"[\n  {items}\n ]"
        else:
            text = json.dumps(value)

        lines.append(f" {json.dumps(key)}: {text}")

    print("{\n" + ",\n".join(lines) + "\n}")


def project_folder(folder):
    """Return the full path, or explain why it cannot be used."""

    root = Path(folder).resolve()

    if not root.is_dir():
        print(f"ERROR: There is no such folder: {root}")
        return None

    if root == Path(root.anchor) or same_or_inside(Path.home(), root):
        print("ERROR: This is a whole drive or home folder, not a project. "
              "Choose one project folder.")
        return None

    return root


def scan(folder, max_entries, max_seconds):
    root = project_folder(folder)

    if not root:
        return 2

    show(Scan(root, max_entries, max_seconds).run())
    return 0


# ----------------------------------------------------------------------- Check

FORMAT = "claude-permission-manager/project"
STATES = ("allow", "ask", "deny")
FOLDERS = "additionalDirectories"
BLOCK_READS = "blockReadsOutsideWorkingDirectories"
OTHER_FILE_TOOLS = {
    "write": "Edit", "multiedit": "Edit", "notebookedit": "Edit",
    "glob": "Read", "grep": "Read",
}
SENSITIVE_NAMES = {
    ".git", ".claude", ".github", ".gitlab", ".circleci", ".husky",
    ".githooks",
}


def unique_keys(pairs):
    data = {}

    for key, value in pairs:
        if key in data:
            raise ValueError(f'the name "{key}" is used twice')
        data[key] = value

    return data


def rule_problem(rule, state):
    """Return why a rule cannot be used, or None."""

    match = re.fullmatch(r"([A-Za-z_][\w*-]*)(?:\((.+)\))?", rule)
    tool = match[1] if match else ""

    if state == "allow" and tool.lower() not in {
        "read", "edit", *OTHER_FILE_TOOLS
    }:
        return "only Read(...) and Edit(...) rules can be allowed"

    if not match:
        return "write it as Tool(details), such as Edit(/src/**)"

    if tool.lower() in OTHER_FILE_TOOLS:
        return f"use {OTHER_FILE_TOOLS[tool.lower()]}(...) instead of {tool}"

    if tool.lower() not in ("read", "edit"):
        return None

    if tool not in ("Read", "Edit"):
        return f"write the tool as {tool.capitalize()}"

    path = match[2]

    if not path:
        return f"add a path, such as {tool}(/src/**)"

    if "\\" in path or not path.isprintable():
        return "use forward slashes and ordinary characters"

    if not path.startswith("/") or path.startswith("//"):
        return "start the path with one /, which means the project folder"

    parts = path[1:].rstrip("/").split("/")

    if ".." in parts or "." in parts or "" in parts:
        return "the path has an empty, . or .. part"

    if re.match(r"[A-Za-z]:", parts[0]):
        return "the path must be inside the project, without a drive letter"

    return None


def folder_problem(folder, project):
    """Return why an outside folder cannot be used, or None."""

    if not folder.strip() or not folder.isprintable():
        return "it is empty or has unusual characters"

    if folder.startswith("~") or any(char in folder for char in "*?$%"):
        return "write the full path, without ~, wildcards or variables"

    drive, rest = ntpath.splitdrive(folder)

    if drive and not rest.startswith(("/", "\\")) and rest:
        return "write the full path after the drive letter"

    if looks_absolute(folder):
        if is_broad(folder):
            return "a whole drive or home folder is too broad"
    elif posixpath.normpath(folder.replace("\\", "/")).split("/")[0] != "..":
        return "it is inside the project, so it is not needed"

    if project:
        target = os.path.normpath(os.path.join(project, folder))

        if same_or_inside(Path.home(), target) or is_broad(target):
            return "a whole drive or home folder is too broad"
        if same_or_inside(target, project):
            return "it is inside the project, so it is not needed"

    return None


def rule_path(rule):
    """Return (tool, path without a final /**) for a Read or Edit rule."""

    match = re.fullmatch(r"(Read|Edit)\((/.*)\)", rule)
    return (match[1], re.sub(r"(/\*\*?|/)$", "", match[2])) if match else None


def covers(outer, inner):
    return not re.search(r"[*?\[]", outer) and (
        inner == outer or inner.startswith(outer + "/")
    )


def rule_warnings(rules, project):
    """Yield doubts about rules that are valid."""

    paths = [
        (state, rule, *rule_path(rule)) for state in STATES
        for rule in rules[state] if rule_path(rule)
    ]

    for state, rule, tool, path in paths:
        if state == "allow":
            names = path.lower().split("/")

            if tool == "Read":
                yield f"{rule}: not needed. Claude can already read files " \
                      "inside the project."
            if not path:
                yield f"{rule}: allows edits in the whole project."
            if SENSITIVE_NAMES & set(names) or secret_kind(names[-1]):
                yield f"{rule}: this place is sensitive. Leave it out of " \
                      "Allowed."

            for other, stronger, other_tool, outer in paths:
                if other != "allow" and covers(outer, path) and (
                    other_tool == tool
                    or other == "deny" and other_tool == "Read"
                ):
                    yield f"{rule}: has no effect, because {stronger} is " \
                          f"in {other}, which wins."

        if project and path and usable_in_rule(path) and not os.path.lexists(
            os.path.join(project, path[1:])
        ):
            yield f"{rule}: no such file or folder in the project: {path}"


def examine(data, project):
    """Return (errors, warnings) for the contents of a permissions file."""

    if not isinstance(data, dict):
        return ["The file must hold one JSON object: { ... }"], []

    errors, warnings = [], []

    for key in data.keys() - {
        "format", "version", "project", "permissions", "reasons"
    }:
        errors.append(f'"{key}" is not part of this format. Remove it.')

    if data.get("format") != FORMAT:
        errors.append(f'"format" must be "{FORMAT}".')

    if type(data.get("version")) is not int or data["version"] != 1:
        errors.append('"version" must be the whole number 1.')

    if "project" in data and (
        not isinstance(data["project"], str) or not data["project"].strip()
    ):
        errors.append('"project" must be a name in quotes.')

    permissions = data.get("permissions")

    if not isinstance(permissions, dict):
        errors.append('"permissions" is required and must be an object.')
        return errors, warnings

    for key in permissions.keys() - {*STATES, FOLDERS, BLOCK_READS}:
        errors.append(f'"{key}" cannot be used in "permissions". Remove it.')

    lists = {}

    for name in (*STATES, FOLDERS):
        value = permissions.get(name, [])
        lists[name] = []

        if not isinstance(value, list):
            errors.append(f'"{name}" must be a list: [ ... ]')
            continue

        for item in value:
            if not isinstance(item, str) or not item:
                errors.append(f"{name}: every entry must be text in quotes.")
                continue

            if item in lists[name]:
                errors.append(f"{name}: {item} is listed twice.")
                continue

            problem = folder_problem(item, project) if name == FOLDERS \
                else rule_problem(item, name)

            if problem:
                errors.append(f"{name}: {item}: {problem}.")

            lists[name].append(item)

    for index, first in enumerate(STATES):
        for second in STATES[index + 1:]:
            for rule in lists[first]:
                if rule in lists[second]:
                    errors.append(f"{rule} is in both {first} and {second}. "
                                  "Keep one.")

    used = [item for items in lists.values() for item in items]

    if BLOCK_READS in permissions:
        used.append(BLOCK_READS)

        if permissions[BLOCK_READS] is not True:
            errors.append(f'"{BLOCK_READS}" can only be true. Otherwise leave '
                          "it out.")

    reasons = data.get("reasons", {})

    if not isinstance(reasons, dict):
        errors.append('"reasons" must be an object: { ... }')
        reasons = {}

    for key, reason in reasons.items():
        if not isinstance(reason, str) or not reason.strip():
            errors.append(f"reasons: {key}: the reason must be text.")
        if key not in used:
            errors.append(f"reasons: {key} is not in the permissions.")

    if errors:
        return errors, warnings

    warnings += rule_warnings(lists, project)
    warnings += [f"{item}: has no reason." for item in used
                 if item not in reasons]

    for folder in lists[FOLDERS]:
        normal = posixpath.normpath(folder.replace("\\", "/"))

        if not looks_absolute(folder) and set(normal.split("/")) == {".."}:
            warnings.append(f"{folder}: gives access to every folder next to "
                            "the project.")

        target = os.path.normpath(os.path.join(project or "", folder))

        if project and not is_network(target) and not os.path.lexists(target):
            warnings.append(f"{folder}: no such folder on this computer.")

    if not used:
        warnings.append("The file suggests nothing.")

    return errors, warnings


def check(file, project):
    try:
        text = Path(file).read_bytes().decode("utf-8")

        if text.startswith("\ufeff"):
            raise ValueError("it starts with a byte order mark. Save it as "
                             "plain UTF-8")

        data = json.loads(text, object_pairs_hook=unique_keys)
    except OSError as error:
        print(f"ERROR: Could not read the file: {error}")
        return 1
    except (ValueError, RecursionError) as error:
        print(f"ERROR: This is not valid JSON for this format: {error}")
        return 1

    errors, warnings = examine(
        data, str(Path(project).resolve()) if project else None
    )

    for error in errors:
        print(f"ERROR: {error}")

    for warning in warnings:
        print(f"WARNING: {warning}")

    if errors:
        print("The file cannot be imported yet. Fix the errors above.")
        return 1

    print("OK: The file can be imported.")
    return 0


# ---------------------------------------------------------------------- Review

# A name that no real file has: a rule that matches it covers a whole folder.
PROBE = "any-name-~/any-name-~"

SHELLS = ("Bash", "PowerShell", "Monitor")

# Programs that run whatever text follows them.
RUNS_ANYTHING = (
    "bash", "sh", "zsh", "cmd", "powershell", "pwsh", "python", "python3",
    "py", "node", "deno", "bun", "ruby", "perl", "php", "npx", "bunx", "uvx",
    "env", "xargs", "eval", "exec", "ssh", "npm exec", "pnpm exec",
    "pnpm dlx", "yarn dlx", "uv run", "poetry run", "docker run",
    "docker exec", "devbox run", "mise exec", "direnv exec", "wsl",
)

# Programs whose every subcommand is allowed when only a * follows.
MANY_USES = (
    "git", "npm", "pnpm", "yarn", "pip", "cargo", "docker", "gh", "make",
    "kubectl", "terraform", "aws", "gcloud", "az",
)

# Commands that are hard to undo or that reach other people.
CONSEQUENCES = {
    "deletes files": ("rm", "del", "rmdir", "rd", "Remove-Item", "git clean",
                      "git reset"),
    "publishes your work": (
        "git push", "npm publish", "pnpm publish", "yarn publish",
        "cargo publish", "twine upload", "docker push", "gh release",
        "gh pr merge",
    ),
    "changes running systems": (
        "terraform apply", "terraform destroy", "kubectl apply",
        "kubectl delete", "helm install", "helm upgrade", "pulumi up",
        "cdk deploy",
    ),
    "can send files to any website": ("curl", "wget", "scp", "rsync"),
    "runs with full rights on this computer": ("sudo", "su", "runas"),
}

# Text in a command that is probably a password or key.
SECRET_TEXT = re.compile(
    r"""((?:token|secret|passw(?:or)?d|api[_-]?key)["']?\s*[=:]\s*|"""
    r"""bearer\s+|basic\s+(?=\S{12}))["']?[^\s"')*]+|"""
    r"""\b(?:sk|ghp|gho|github_pat|glpat|xox[a-z]|AKIA)[-_A-Za-z0-9]{12,}""",
    re.I
)

# Folders where a change has effects beyond the project's own code.
SENSITIVE_ROLES = {
    "ci": "automatic builds", "hooks": "programs that git starts by itself",
    "migrations": "the database", "deployment": "running systems",
    "secrets": "passwords or keys",
}

MODES_TOO_OPEN = {
    "bypassPermissions": "New sessions skip nearly all permission checks. "
                         "Only fit for an isolated computer without "
                         "anything valuable on it.",
}
MODES_TOO_STRICT = {
    "dontAsk": "Claude refuses everything that is not allowed beforehand, "
               "without asking you.",
    "plan": "Every session starts by planning only. Claude changes files "
            "after you approve a plan.",
}

GENERAL = (
    "defaultMode", BLOCK_READS, "blockWritesOutsideWorkingDirectories",
    "disableBypassPermissionsMode", "disableAutoMode", "sandbox.enabled"
)


class SettingsFile:
    """The parts of one settings file that decide permissions."""

    def __init__(self, scope, path, base):
        self.scope = scope
        self.path = path
        self.base = base            # Where rules that start with / begin.
        self.found = False
        self.problem = None
        self.rules = []             # (state, rule)
        self.folders = []
        self.general = {}
        self.read()

    def read(self):
        try:
            data = json.loads(self.path.read_bytes().decode("utf-8-sig"))
            self.found = True
        except FileNotFoundError:
            return
        except OSError as error:
            self.found = True
            self.problem = f"Could not read it: {error.strerror}"
            return
        except (ValueError, RecursionError):
            self.found = True
            self.problem = "It is not valid JSON, so Claude cannot use it."
            return

        permissions = data.get("permissions", {}) if isinstance(data, dict) \
            else None

        if not isinstance(permissions, dict):
            self.problem = "Its permissions are not in the right form."
            return

        for name in (*STATES, FOLDERS):
            values = permissions.get(name, [])

            if not isinstance(values, list) or not all(
                isinstance(value, str) for value in values
            ):
                self.problem = f'"{name}" must be a list of texts.'
            elif name == FOLDERS:
                self.folders = values
            else:
                self.rules += [(name, rule) for rule in values]

        for name in GENERAL[:-1]:
            value = permissions.get(name, data.get(name))

            if isinstance(value, (str, bool)):
                self.general[name] = value

        sandbox = data.get("sandbox")

        if isinstance(sandbox, dict) and "enabled" in sandbox:
            self.general["sandbox.enabled"] = sandbox["enabled"] is True

    def describe(self):
        result = {
            "scope": self.scope, "path": str(self.path).replace("\\", "/"),
            "found": self.found
        }

        if self.problem:
            result["problem"] = self.problem
        if self.general:
            result["general"] = self.general

        return result


def hide_secrets(rule):
    return SECRET_TEXT.sub(lambda match: (match[1] or "") + "[hidden]", rule)


def split_rule(rule):
    """Return (tool, details). Details are None for every use of a tool."""

    match = re.fullmatch(r"([^()]+)(?:\((.*)\))?", rule, re.DOTALL)

    if not match:
        return rule, None

    return match[1], None if match[2] in (None, "", "*") else match[2]


def slashed(path):
    """Write a path the way rules do: C:\\Users becomes /c/Users."""

    drive, rest = os.path.splitdrive(str(path))
    rest = rest.replace("\\", "/") if os.name == "nt" else rest
    return (f"/{drive[0].lower()}" if drive[1:] == ":" else drive) + rest


def segment_regex(name):
    """Return a pattern for one part of a path, where * and ? are special."""

    first, *others = [
        re.escape(text).replace(r"\?", "[^/]")
        for text in re.split(r"\*+", name)
    ]

    if not others:
        return first

    *middle, last = others
    return first + "".join(
        f"(?>[^/]*?{text})" for text in middle
    ) + "[^/]*" + last


def rule_regex(state, details, base, project):
    """Return a pattern for the paths that a Read or Edit rule matches."""

    if details is None:
        return re.compile(".*", re.DOTALL)

    if details.startswith("//"):
        start, rest = "", details[2:]
    elif details.startswith("~/") or details == "~":
        start, rest = slashed(Path.home()), details[2:]
    elif details.startswith("/"):
        start, rest = slashed(base), details[1:]
    else:
        start, rest = slashed(project), details.removeprefix("./")

        # A bare name matches at any depth. So does name/** when it blocks
        # or asks, but not when it allows.
        if "/" not in rest.rstrip("/") or (
            state != "allow" and re.fullmatch(r"[^/*?]+/\*\*", details)
        ):
            rest = "**/" + rest

    text = re.escape(start.rstrip("/"))
    groups = re.split(r"(?:^|/)\*\*(?=/|$)", "/" + rest.strip("/"))
    # Take the first match for all but the last group, and never go back:
    # any later match would do no better, and trying them all can take hours.
    for index, group in enumerate(groups):
        parts = "".join(
            "/" + segment_regex(part) for part in group.split("/") if part
        )

        if not index:
            text += parts
        elif index == len(groups) - 1:
            text += "(?:/[^/]+)*" + parts
        elif parts:
            text += f"(?>(?:/[^/]+)*?{parts}(?=/|$))"

    # What matches a folder also covers everything inside it.
    return re.compile(
        text + "(?:/.*)?", re.I if os.name == "nt" else re.NOFLAG
    )


WINDOWS = os.name == "nt"

# Commands that show event logs, crash dumps or reliability history. The app
# has the same list.
RECORD_WORDS = (
    "Get-WinEvent", "EventLog", "wevtutil", "NTLogEvent",
    "ReliabilityRecords", "Minidump"
)


class Review:
    """Compares the current permissions with what a project holds."""

    def __init__(self, project, found, files=None):
        self.project = Path(project)
        self.found = found          # The result of a scan.
        self.too_open = []
        self.too_strict = []
        self.no_effect = []
        self.not_checked = [
            "Rules that an organization manages, and rules given for one "
            "session only.",
            "Hooks, plugins and MCP servers, which can also allow or block."
        ]
        self.files = files or self.settings_files()
        self.patterns = []          # (state, rule, scope, tool, regex)

        for file in self.files:
            for state, rule in file.rules:
                tool, details = split_rule(rule)

                if (details or "").startswith("!"):
                    self.not_checked.append(
                        f"{file.scope}: {rule} makes an exception, which "
                        "this review does not take into account."
                    )
                elif tool in ("Read", "Edit"):
                    self.patterns.append((
                        state, rule, file.scope, tool,
                        rule_regex(state, details, file.base, self.project)
                    ))

    def settings_files(self):
        override = os.environ.get("CLAUDE_CONFIG_DIR")
        user = Path(override) if override else Path.home() / ".claude"
        local = Path(".claude", "settings.local.json")
        files = [
            SettingsFile("Global", user / "settings.json", user),
            SettingsFile(
                "Shared", self.project / ".claude" / "settings.json",
                self.project
            ),
            SettingsFile("Personal", self.project / local, self.project),
        ]

        # Claude Code keeps personal approvals at the top of the repository.
        top = next((
            folder for folder in (self.project, *self.project.parents)
            if (folder / ".git").exists()
        ), self.project)

        if top not in (self.project, Path.home()) and (top / local).exists():
            files.append(SettingsFile("Personal", top / local, self.project))

        return files

    def access(self, tool, path):
        """Return (state, rule, scope) for a path, or None without a rule."""

        for wanted in ("deny", "ask", "allow"):
            for state, rule, scope, rule_tool, regex in self.patterns:
                # Blocked reading also blocks editing.
                same = rule_tool == tool or (
                    state == "deny" and rule_tool == "Read"
                )

                if state == wanted and same and regex.fullmatch(path):
                    return state, rule, scope

        return None

    def note(self, findings, scope, what, why):
        item = {"scope": scope, "what": hide_secrets(what), "why": why}

        if item not in findings:
            findings.append(item)

    def run(self):
        for file in self.files:
            self.check_file(file)

        self.check_mode()
        self.check_secrets()
        self.check_records()
        self.check_project_folders()
        return self.result()

    def check_file(self, file):
        for state, rule in file.rules:
            if self.check_form(file, rule) or self.check_overridden(
                file, state, rule
            ):
                continue

            if state == "allow":
                self.check_allowed(file, rule)
            else:
                self.check_restricted(file, state, rule)

        self.check_folders(file)

    def check_form(self, file, rule):
        """Report rules that never match. Return whether this is one."""

        why = never_matches(file.scope, rule)

        if why:
            self.note(self.no_effect, file.scope, rule, why)

        return bool(why)

    def check_overridden(self, file, state, rule):
        """Report rules that a stronger one makes pointless.

        Return whether this is one.
        """

        tool, details = split_rule(rule)
        stronger = STATES[STATES.index(state) + 1:]

        for other in self.files:
            for other_state, other_rule in other.rules:
                if other_state in stronger and other_rule == rule:
                    self.note(
                        self.no_effect, file.scope, rule,
                        f"The same rule is also in {other_state} "
                        f"({other.scope}), which wins over {state}."
                    )
                    return True

        # Compare paths only for rules about one file or whole folder.
        if tool not in ("Read", "Edit") or not details or re.search(
            r"[*?\[]", re.sub(r"/\*\*?$", "", details)
        ) or not details.startswith(("/", "~/")):
            return False

        plain = re.sub(r"/\*\*?$", "", details)
        start = "" if plain.startswith("//") else (
            slashed(Path.home()) if plain.startswith("~")
            else slashed(file.base)
        )
        path = start + "/" + plain.lstrip("~/")

        if plain != details:
            path += "/" + PROBE

        winner = self.access(tool, path)

        if not winner or winner[0] not in stronger:
            return False

        self.note(
            self.no_effect, file.scope, rule,
            f"{winner[1]} is in {winner[0]} ({winner[2]}), which wins."
        )
        return True

    def reach(self, regex):
        """Name the widest place that a pattern covers completely."""

        for name, folder in (
            ("the whole drive", self.project.anchor),
            ("your whole user folder", Path.home()),
            ("the whole project", self.project)
        ):
            if regex.fullmatch(f"{slashed(folder).rstrip('/')}/{PROBE}"):
                return name

        return None

    def check_allowed(self, file, rule):
        tool, details = split_rule(rule)

        if SECRET_TEXT.search(rule):
            self.note(
                self.too_open, file.scope, rule,
                "The rule itself seems to hold a password or key. Remove "
                "the rule and replace that password or key."
            )
            return

        why = None

        if tool in SHELLS:
            why = command_risk(details)
        elif tool in ("Read", "Edit"):
            # Edit(*) stays inside the project, unlike Edit.
            where = "the whole project" if rule.endswith("(*)") else (
                self.reach(rule_regex(
                    "allow", details, file.base, self.project
                ))
            )

            # Claude can read the project without any rule.
            if where and (tool, where) != ("Read", "the whole project"):
                verb = "read" if tool == "Read" else "change"
                why = f"Claude can {verb} anything in {where} without asking."
        elif tool == "WebFetch" and details in (None, "domain:*"):
            why = "Claude can open any website without asking. A page can " \
                  "hold instructions meant to mislead Claude."
        elif tool.startswith("mcp__") and (
            tool.endswith("*") or tool.count("__") == 1
        ):
            why = "Allows every tool of this MCP server, including ones it " \
                  "adds later."

        if why:
            self.note(self.too_open, file.scope, rule, why)

    def check_restricted(self, file, state, rule):
        """Report restrictions that stop ordinary work in the project."""

        tool, details = split_rule(rule)

        if tool in ("Bash", "PowerShell") and details is None:
            self.note(
                self.too_strict, file.scope, rule,
                "Claude cannot run any command, so no tests or builds."
                if state == "deny" else
                "Claude asks before every command, even harmless ones."
            )

    def check_folders(self, file):
        for folder in file.folders:
            home, project = str(Path.home()), str(self.project)
            place = re.sub(r"^~(?=$|[/\\])", lambda _: home, folder)
            target = os.path.normpath(os.path.join(project, place))

            # A folder that holds the project also holds its neighbors.
            if (
                is_broad(target) or same_or_inside(home, target)
                or same_or_inside(project, target)
                and not same_or_inside(target, project)
            ):
                self.note(
                    self.too_open, file.scope, folder,
                    "This additional folder is very wide. Claude can use "
                    "everything in it like the project."
                )

    def check_mode(self):
        """Judge the mode that new sessions start in."""

        effective = None

        for file in reversed(self.files):
            mode = file.general.get("defaultMode")

            if not mode:
                continue

            if file.scope != "Global" and mode in ("bypassPermissions",
                                                    "auto"):
                self.note(
                    self.no_effect, file.scope, f"defaultMode: {mode}",
                    "Claude Code uses this mode only from the global settings."
                )
            elif not effective:
                effective = mode, file.scope

        if not effective:
            return

        mode, scope = effective

        for modes, findings in (
            (MODES_TOO_OPEN, self.too_open),
            (MODES_TOO_STRICT, self.too_strict)
        ):
            if mode in modes:
                self.note(findings, scope, f"defaultMode: {mode}", modes[mode])

    def check_secrets(self):
        for secret in self.found["possible_secrets"]:
            path = secret["path"]
            access = self.access("Read", slashed(self.project) + path)

            if secret_kind(posixpath.basename(path)) and (
                not access or access[0] == "allow"
            ):
                self.note(
                    self.too_open, "Project", path,
                    "Its name nearly always means passwords or keys, and no "
                    "rule stops Claude from reading it."
                )

    def check_records(self):
        """Check that Claude asks before it reads private Windows records."""

        if not WINDOWS:
            return

        restricted = {
            rule for file in self.files for state, rule in file.rules
            if state in ("deny", "ask")
        }

        if not all(
            restricted & {shell, f"{shell}(*)", f"{shell}(*{word}*)"}
            for shell in ("PowerShell", "Bash") for word in RECORD_WORDS
        ):
            self.note(
                self.too_open, "Every project", "Private Windows records",
                "Commands can read event logs and crash history, and no rule "
                "makes Claude ask first. Rules for files do not cover this. "
                "In Claude Permission Manager, use Permissions > Ask before "
                "private Windows records."
            )

    def check_project_folders(self):
        work = [("", "source")] if self.found["files_at_top"] else []
        work += [
            (folder["path"], folder["role"])
            for folder in self.found["folders"]
        ]

        for path, role in work:
            probe = f"{slashed(self.project)}{path}/{PROBE}"
            edit = self.access("Edit", probe)

            if not edit:
                continue

            state, rule, scope = edit

            if role in SENSITIVE_ROLES and state == "allow":
                self.note(
                    self.too_open, "Project", path,
                    f"{rule} ({scope}) lets Claude change it without asking. "
                    f"Changes there can affect {SENSITIVE_ROLES[role]}."
                )
            elif role in ("source", "tests", "docs") and state != "allow":
                self.note(
                    self.too_strict, scope, rule,
                    ("Blocks" if state == "deny" else "Always asks before")
                    + f" changes in {path or 'the project'}, where work "
                      f"on this project happens ({role})."
                )

    def result(self):
        rules = [
            {"scope": file.scope, "state": state, "rule": hide_secrets(rule)}
            for file in self.files for state, rule in file.rules
        ]

        if len(rules) > MAX_LISTED:
            self.not_checked.append(
                f"All {len(rules)} rules were checked, but only {MAX_LISTED} "
                "are listed."
            )

        return {
            "project": self.found["project"],
            "status": self.found["status"],
            "stacks": self.found["stacks"],
            "settings_files": [file.describe() for file in self.files],
            "rules": rules[:MAX_LISTED],
            "too_open": self.too_open,
            "too_strict": merge_findings(self.too_strict),
            "no_effect": self.no_effect,
            "not_checked": self.not_checked + self.found["limits_hit"],
        }


def never_matches(scope, rule):
    """Say why a rule never matches any file, or return None."""

    tool, details = split_rule(rule)
    better = OTHER_FILE_TOOLS.get(tool.lower())

    if details and better and tool not in ("Read", "Edit"):
        return f"{tool} rules with a path never match. Use {better}(...)."

    if tool in ("Read", "Edit") and details:
        if "\\" in details or re.match(r"[A-Za-z]:", details):
            return "Windows paths do not match. Write C:\\Folder as " \
                   "//c/Folder/**."

        if scope == "Global" and details.startswith("/") \
                and not details.startswith("//"):
            return "In the global settings, a path that starts with one / " \
                   "is inside Claude's own settings folder, not a project."

    return None


def merge_findings(findings):
    """Keep one entry for each rule, with the first reason."""

    merged = {}

    for item in findings:
        merged.setdefault((item["scope"], item["what"]), item)

    return list(merged.values())


def command_risk(details):
    """Say why always allowing a command is risky, or return None."""

    if details is None:
        return "Claude can run any command without asking."

    # "git:*" is another way to write "git *".
    words = re.sub(r":\*$", " *", details).split()
    names = [word.lower() for word in words]
    names[0] = re.sub(r"\.exe$", "", names[0])

    if "*" in names[0]:
        return "The * stands for any program, so this allows any command."

    def starts_with(command):
        parts = command.lower().split()
        return names[:len(parts)] == parts and names[len(parts):]

    for effect, commands in CONSEQUENCES.items():
        for command in commands:
            if names[:len(command.split())] == command.lower().split():
                return f"This {effect} without asking."

    for command in RUNS_ANYTHING:
        rest = starts_with(command)

        if rest and rest[0].startswith("*"):
            return f"{command} runs whatever follows it, so this allows " \
                   "almost any command."

    if names[0] in MANY_USES and len(names) > 1 and names[1].startswith("*"):
        return f"Allows every {names[0]} command, including ones that " \
               "publish, delete or run other programs."

    return None


def review(folder, max_entries, max_seconds):
    root = project_folder(folder)

    if not root:
        return 2

    found = Scan(root, max_entries, max_seconds).run()
    show(Review(root, found).run())
    return 0


# -------------------------------------------------------------------- Overview

MAX_POINTS = 5
MAX_NAMES = 10


def quoted(text, maximum=100):
    """Write text from a file so that it cannot change the report's layout."""

    text = " ".join(hide_secrets(str(text)).split()).replace("`", "'")
    text = text if len(text) <= maximum else text[:maximum] + "..."
    return f"`{text}`"


def plain(text):
    """Write a folder name so that it fits in a table."""

    return re.sub(r"([|`*_<\[\]])", r"\\\1", " ".join(text.split()))


def some(names):
    """List the first names, and say how many more there are."""

    more = len(names) - MAX_NAMES
    return ", ".join(names[:MAX_NAMES]) + (f" and {more} more" * (more > 0))


def count(number, noun):
    return f"{number} {noun}{'' if number == 1 else 's'}"


class ProjectOverview:
    """The permissions in one project's own settings files."""

    def __init__(self, name, folder, user_file):
        self.name = name
        self.personal, self.shared = [
            SettingsFile(scope, folder / ".claude" / file, folder)
            for scope, file in (("Personal", "settings.local.json"),
                                ("Shared", "settings.json"))
        ]
        self.files = [self.personal, self.shared]

        # Global rules can win over these, but have their own section.
        review = Review(folder, None, [user_file, self.shared, self.personal])

        for file in self.files:
            review.check_file(file)

        review.check_mode()
        self.points = [
            f"{file.scope} settings: {file.problem}"
            for file in self.files if file.problem
        ] + points(review, ("Personal", "Shared"))

    def row(self):
        cells = [plain(self.name)]
        cells += [
            "/".join(f" {number} " for number in state_counts(file)).strip()
            if file.found else "-" for file in self.files
        ]
        cells += [sum(len(file.folders) for file in self.files),
                  len(self.points)]
        return f"| {' | '.join(map(str, cells))} |"

    def details(self):
        lines = [f"### {plain(self.name)}", ""]
        rules = [pair for file in self.files for pair in file.rules]
        tools = Counter(
            split_rule(rule)[0] for state, rule in rules if state == "allow"
        )

        if tools:
            lines.append("- Allowed: " + some([
                f"{number} {plain(hide_secrets(tool)[:60])}"
                for tool, number in tools.most_common()
            ]))

        for state, label in (("ask", "Asks first"), ("deny", "Blocked")):
            names = [quoted(rule) for kind, rule in rules if kind == state]

            if names:
                lines.append(f"- {label}: {some(names)}")

        folders = [quoted(name) for file in self.files
                   for name in file.folders]

        if folders:
            lines.append(f"- Extra folders: {some(folders)}")

        general = {
            name: value for file in reversed(self.files)
            for name, value in file.general.items()
        }

        if general:
            lines.append("- Other settings: " + some([
                quoted(f"{name}: {json.dumps(value)}")
                for name, value in general.items()
            ]))

        return lines + point_lines(self.points) + [""]


def state_counts(file):
    states = Counter(state for state, _ in file.rules)
    return [states[state] for state in ("allow", "ask", "deny")]


def points(review, scopes):
    """Describe what a review found in these settings files."""

    return [
        f"{label}, {item['scope'].lower()}: {quoted(item['what'])}. "
        f"{item['why']}"
        for label, findings in (
            ("Too open", review.too_open),
            ("No effect", review.no_effect),
            ("Too strict", review.too_strict),
        )
        for item in merge_findings(findings) if item["scope"] in scopes
    ]


def point_lines(found):
    lines = [f"- Check: {point}" for point in found[:MAX_POINTS]]

    if len(found) > MAX_POINTS:
        lines.append(f"- {len(found) - MAX_POINTS} more to check. Review "
                     "this project to see them.")

    return lines


class ProjectSearch:
    """Finds folders with Claude Code settings, without opening other files."""

    def __init__(self, root, depth, max_entries, max_seconds):
        self.root = root
        self.depth = depth
        self.max_entries = max_entries
        self.stop_at = time.monotonic() + max_seconds
        self.projects = []          # (name, folder)
        self.without = []           # Names of projects without settings.
        self.skipped = 0            # Folders that Claude may not read.
        self.unreadable = 0
        self.limits = []

        override = os.environ.get("CLAUDE_CONFIG_DIR")
        self.user = Path(override) if override else Path.home() / ".claude"
        self.user_file = SettingsFile(
            "Global", self.user / "settings.json", self.user
        )

    def is_blocked(self, path, folder):
        """Tell whether the global settings stop Claude from reading this."""

        return any(
            rule_regex(state, split_rule(rule)[1], self.user, folder)
            .fullmatch(slashed(path))
            for state, rule in self.user_file.rules
            if state == "deny" and split_rule(rule)[0] == "Read"
            and not (split_rule(rule)[1] or "").startswith("!")
        )

    def run(self):
        waiting = deque([(self.root, 0, False)])
        entries = 0
        deeper = False

        while waiting:
            folder, depth, inside = waiting.popleft()

            if self.is_blocked(folder / PROBE, folder):
                self.skipped += 1
                continue

            try:
                with os.scandir(folder) as found:
                    items = sorted(found, key=lambda item: item.name.lower())
            except OSError:
                self.unreadable += 1
                continue

            entries += len(items)
            known = self.look_at(folder, items, inside)
            children = [
                folder / item.name for item in items
                if not item.name.startswith(".")
                and item.name.lower() not in NEVER_OPEN
                and not item.is_symlink() and not item.is_junction()
                and item.is_dir(follow_symlinks=False)
            ]

            if depth < self.depth:
                waiting += [(child, depth + 1, known) for child in children]
            elif children:
                deeper = True

            if entries >= self.max_entries or time.monotonic() > self.stop_at:
                if waiting:
                    self.limits.append(
                        f"Stopped after {entries} files and folders, so some "
                        "projects may be missing."
                    )
                break

        if deeper:
            self.limits.append(
                f"Looked {count(self.depth, 'folder')} down. Use --depth to "
                "look deeper."
            )

    def look_at(self, folder, items, inside):
        """Note a project. Return whether this folder belongs to one."""

        claude = folder / ".claude"
        files = [
            claude / name for name in ("settings.local.json", "settings.json")
        ]
        name = folder.relative_to(self.root).as_posix()
        name = folder.name if name == "." else name

        if claude != self.user and not is_junction_or_link(claude) and any(
            file.is_file() for file in files
        ):
            if any(self.is_blocked(file, folder) for file in files
                   if file.is_file()):
                self.skipped += 1
            else:
                self.projects.append((name, folder))

            return True

        if not inside and any(
            item.name == ".git" or matches(item.name, STACKS)
            for item in items
        ):
            self.without.append(name)
            return True

        return inside


def is_junction_or_link(path):
    return path.is_symlink() or path.is_junction()


def overview(folder, depth, max_entries, max_seconds):
    """Print a short report about the permissions of every project."""

    root = project_folder(folder)

    if not root:
        return 2

    search = ProjectSearch(root, depth, max_entries, max_seconds)
    search.run()
    user_file = search.user_file
    projects = [
        ProjectOverview(name, path, user_file)
        for name, path in search.projects
    ]
    projects.sort(key=lambda project: (-len(project.points),
                                       project.name.lower()))

    lines = [f"# Permissions of {count(len(projects), 'project')}"
             if projects else "# No projects with their own permissions", "",
             f"Looked in {quoted(root, 300)}.", ""]

    if projects:
        lines += [
            "Numbers are rules: allowed / asks first / blocked.", "",
            "| Project | Personal | Shared | Extra folders | To check |",
            "| - | - | - | - | - |", *(item.row() for item in projects), ""
        ]

    lines += ["## Global settings, for every project", ""]

    if user_file.found and not user_file.problem:
        lines.append("- Rules: " + " / ".join(
            map(str, state_counts(user_file))
        ))
    else:
        lines.append(f"- {user_file.problem or 'There are none.'}")

    review = Review(root, None, [user_file])
    review.check_file(user_file)
    review.check_mode()
    review.check_records()
    lines += point_lines(points(review, ("Global", "Every project")))
    lines.append("")

    if projects:
        lines += ["## Each project", ""]

        for project in projects:
            lines += project.details()

    lines += ["## Not in this report", ""]

    if search.without:
        lines.append("- Projects without settings of their own: "
                     + some([plain(name) for name in search.without]))
    if search.skipped:
        verb = "was" if search.skipped == 1 else "were"
        lines.append(f"- {count(search.skipped, 'folder')} {verb} skipped, "
                     "because your global settings block reading there.")
    if search.unreadable:
        lines.append(f"- {count(search.unreadable, 'folder')} could not be "
                     "opened.")

    lines += [f"- {limit}" for limit in search.limits]
    lines.append("- Links, hidden folders, rules that an organization "
                 "manages, hooks, plugins and MCP servers.")
    print("\n".join(lines))
    return 0


# --------------------------------------------------------------------- Compare

# Written by the app. FORMAT above is the other way around: written by this
# skill, imported by the app.
SUMMARY_FORMAT = "claude-permission-manager/summary"
MAX_SUMMARY_SIZE = 5_000_000
MAX_RULES = 3000
MAX_RULE_LENGTH = 2000
MAX_PLACES = 300
MAX_TEXT_FILES = 4000
MAX_COUNTED = 1000
SCOPES = ("Global", "Shared", "Personal")

BLOCKS = {
    "Read": BLOCK_READS, "Edit": "blockWritesOutsideWorkingDirectories"
}

# What Claude can do in a place, from least to most.
BLOCKED, ASKS, MODE, ALLOWED = LEVELS = (
    "blocked", "asks first", "mode decides", "allowed"
)

# Stands for places that no rule or folder names.
EVERYWHERE = os.sep
EVERYWHERE_ELSE = "everywhere else outside the project"

PURPOSES = {
    "temporary files": "tmp temp temporary scratch scratchpad",
    "caches": "cache caches",
    "logs": "log logs",
    "output": "out output outputs build builds dist result results export "
              "exports artifact artifacts generated",
    "data": "data dataset datasets",
    "downloads": "download downloads",
}
WORD_PURPOSES = {
    word: purpose for purpose, words in PURPOSES.items()
    for word in words.split()
}

# Ways to use the system's folder for temporary files without its path.
TEMP_START = (
    r"(?:%(?:TEMP|TMP)%|\$env:(?:TEMP|TMP)|\$\{?(?:TMPDIR|TEMP|TMP)\}?)"
)
TEMP_WORDS = (
    r"%(?:TEMP|TMP)%|\$env:(?:TEMP|TMP)\b|\$\{?(?:TMPDIR|TEMP|TMP)\b|"
    r"\bprocess\.env\.(?:TMPDIR|TEMP|TMP)\b|"
    r"\b(?:tempfile|gettempdir|mkdtemp|mkstemp|mktemp|tmpdir\(|GetTempPath)"
)

NOT_BEFORE = r"(?<![\w.~}%/-])"
NOT_AFTER = r"(?![\w-])(?!\.\w)"

# Git Bash on Windows uses /tmp for the same folder. Elsewhere /tmp is an
# ordinary path, which may or may not be the system's temporary folder.
if os.name == "nt":
    TEMP_START = rf"(?:{TEMP_START}|{NOT_BEFORE}/tmp)"
    TEMP_WORDS += rf"|{NOT_BEFORE}/tmp{NOT_AFTER}"

SEARCHED_FILES = (
    "*.txt", "*.bat", "*.cmd", "*.bash", "*.zsh", "*.fish", "*.psm1",
    "*.properties", "*.mk", "*.gradle", "makefile", "dockerfile*", "justfile",
    "procfile", "rakefile", "gemfile", "jenkinsfile", ".*ignore",
    ".gitattributes", ".editorconfig", "*.code-workspace",
)

# Lock files are long and written by programs. The others can hold keys.
UNSEARCHED_FILES = (
    "*.lock", "*-lock.json", "*-lock.yaml", ".mcp.json", "settings*.json",
    "*.permissions-summary.json", "*.permissions.json",
)
UNSEARCHED_CLAUDE_FOLDERS = {"worktrees", "projects", *NEVER_OPEN}


class SavedSettings:
    """One settings file as a summary describes it, like SettingsFile."""

    def __init__(self, scope, file, base):
        self.scope = scope
        self.file = file
        self.base = base
        self.problem = None
        self.rules = []
        self.folders = []
        self.general = {}


def tidy_general(general):
    """Give general settings with the same meaning the same value."""

    names = {"manual": "default"}
    return {
        name: names.get(value, value) if name == "defaultMode"
        else True if value == "disable" else value
        for name, value in general.items() if value not in (None, False)
    }


def saved_settings(value, place, project):
    """Check the settings of a summary and return SavedSettings."""

    def expect(correct, message):
        if not correct:
            raise ValueError(f"{place}: {message}")

    expect(isinstance(value, list) and value and all(
        isinstance(entry, dict) for entry in value
    ), '"settings" must be a list of settings files')

    result = []

    for entry in value:
        scope, file = entry.get("scope"), entry.get("file")
        permissions = entry.get("permissions")
        expect(scope in SCOPES, 'every "scope" must be one of '
                                + ", ".join(SCOPES))
        expect(isinstance(file, str) and "\0" not in file,
               f'{scope}: "file" must be text')
        expect(isinstance(permissions, dict),
               f'{scope}: "permissions" must be an object')
        saved = SavedSettings(
            scope, file, os.path.dirname(file) if scope == "Global"
            else project
        )

        for name in (*STATES, FOLDERS):
            items = permissions.get(name, [])
            expect(isinstance(items, list) and all(
                isinstance(item, str) and item and "\0" not in item
                and len(item) <= MAX_RULE_LENGTH for item in items
            ), f'{scope}: "{name}" must be a list of short texts')

            if name == FOLDERS:
                saved.folders = items
            else:
                saved.rules += [(name, rule) for rule in items]

        general = permissions.get("general", {})
        expect(isinstance(general, dict) and all(
            isinstance(item, (str, bool, type(None)))
            for item in general.values()
        ), f'{scope}: "general" must hold only true, false or names')
        saved.general = tidy_general(general)

        problem = entry.get("problem")
        expect(isinstance(problem, (str, type(None))),
               f'{scope}: "problem" must be text')
        saved.problem = problem
        result.append(saved)

    expect(sum(len(saved.rules) + len(saved.folders) for saved in result)
           <= MAX_RULES, f"more than {MAX_RULES} rules")
    return result


def read_summary(file):
    """Read an exported summary. Raises OSError or ValueError."""

    information = os.stat(file)

    if not stat.S_ISREG(information.st_mode):
        raise ValueError("it is not an ordinary file")

    if information.st_size > MAX_SUMMARY_SIZE:
        raise ValueError("it is too large for a permissions summary")

    try:
        data = json.loads(
            Path(file).read_bytes().decode("utf-8-sig"),
            object_pairs_hook=unique_keys
        )
    except (ValueError, RecursionError) as error:
        raise ValueError(f"it is not valid JSON: {error}") from None

    if not isinstance(data, dict):
        raise ValueError("it must hold one JSON object")

    if data.get("format") == FORMAT:
        raise ValueError('it is a file to import into the app. Use "check" '
                         "for that. This command needs an exported summary")

    if data.get("format") != SUMMARY_FORMAT:
        raise ValueError(f'"format" must be "{SUMMARY_FORMAT}"')

    if type(data.get("version")) is not int or data["version"] != 1:
        raise ValueError('"version" must be 1. A newer app may need a newer '
                         "skill")

    project = data.get("project")

    if not isinstance(project, dict) or not all(
        isinstance(project.get(key), str) and project[key].strip()
        and "\0" not in project[key] for key in ("name", "folder")
    ):
        raise ValueError('"project" must have a name and a folder')

    if not looks_absolute(project["folder"]):
        raise ValueError("the project's folder must be a full path")

    previous = data.get("previous")

    if not isinstance(previous, (dict, type(None))):
        raise ValueError('"previous" must be an object or null')

    data["settings"] = saved_settings(
        data.get("settings"), "settings", project["folder"]
    )

    if previous:
        previous["settings"] = saved_settings(
            previous.get("settings"), "previous", project["folder"]
        )

    return data


def clip(text, maximum=300):
    """Make text from a summary short, without passwords or keys."""

    text = hide_secrets(str(text))
    return text if len(text) <= maximum else text[:maximum] + "..."


def file_rule_regex(state, rule, base, project):
    """Return a pattern for the paths that a Read or Edit rule matches."""

    # Edit(*) stays inside the project, unlike Edit.
    if rule.endswith("(*)"):
        return rule_regex(state, "/**", project, project)

    return rule_regex(state, split_rule(rule)[1], base, project)


def rule_meaning(state, rule, base, project):
    """Return a key that is the same for rules that do the same."""

    rule = hide_secrets(rule)
    tool, details = split_rule(rule)

    if tool in ("Read", "Edit") and not (details or "").startswith("!"):
        pattern = file_rule_regex(state, rule, base, project).pattern
        # A folder's name covers its contents, with or without /** after it.
        pattern = re.sub(
            r"(?:/\[\^/\]\*|\(\?:/\[\^/\]\+\)\*)\(\?:/\.\*\)\?$",
            lambda _: "(?:/.*)?", pattern
        )
        return tool, pattern.lower() if os.name == "nt" else pattern

    if tool in SHELLS and details:
        details = re.sub(r":\*$", " *", details)

    if tool.startswith("mcp__"):
        tool = tool.removesuffix("__*")

    return tool, details


def folder_place(folder, project):
    """Return the full path of an additional folder."""

    home = str(Path.home())
    folder = re.sub(r"^~(?=$|[/\\])", lambda _: home, folder)
    return os.path.normpath(os.path.join(project, folder))


def rule_place(rule, base, project):
    """Return the place that a Read or Edit rule names, or None.

    A rule with other wildcards than a final * or ** names no single place.
    """

    tool, details = split_rule(rule)

    if tool not in ("Read", "Edit"):
        return None

    if details is None:
        return project if rule.endswith("(*)") else EVERYWHERE

    plain = re.sub(r"/\*\*?$|(?<=[^/])/$", "", details)

    if re.search(r"[*?\[\\]|^!|^[A-Za-z]:", plain):
        return None

    if details.startswith("//"):
        rest = details[2:].removesuffix("**").removesuffix("*").rstrip("/")

        if not rest:
            return EVERYWHERE

        if os.name == "nt":
            drive, _, rest = rest.partition("/")

            if not re.fullmatch("[A-Za-z]", drive):
                return None

            return os.path.normpath(f"{drive.upper()}:\\{rest}")

        return os.path.normpath("/" + rest)

    if plain.startswith("~"):
        return folder_place(plain, project)

    if details.startswith("/"):
        return os.path.normpath(os.path.join(base, plain.lstrip("/") or "."))

    # A bare name matches at any depth.
    if "/" not in details.rstrip("/"):
        return None

    return os.path.normpath(os.path.join(project, plain))


def strictly_inside(path, folder):
    return same_or_inside(path, folder) and not same_or_inside(folder, path)


class Access:
    """What Claude's file tools may do, with all settings files together."""

    def __init__(self, settings, project, trusted=("Global",)):
        self.project = project
        self.trusted = trusted      # Scopes whose folders lift the blocks.
        self.patterns = []          # (state, rule, scope, tool, regex)
        self.folders = []           # (folder, scope)
        self.blocks = {}            # Tool: scope

        for file in settings:
            for state, rule in file.rules:
                tool, details = split_rule(rule)

                if tool in ("Read", "Edit") and not (
                    details or ""
                ).startswith("!"):
                    self.patterns.append((
                        state, rule, file.scope, tool,
                        file_rule_regex(state, rule, file.base, project)
                    ))

            self.folders += [
                (folder_place(folder, project), file.scope)
                for folder in file.folders
            ]

            for tool, name in BLOCKS.items():
                if file.general.get(name) is True:
                    self.blocks.setdefault(tool, file.scope)

    def rule_for(self, state, tool, path):
        for other, rule, scope, rule_tool, regex in self.patterns:
            # Blocked reading also blocks editing.
            same = rule_tool == tool or (
                state == "deny" and rule_tool == "Read"
            )

            if other == state and same and regex.fullmatch(path):
                return f"{clip(rule)} is in {state} ({scope})"

        return None

    def decide(self, tool, path, whole_folder=True):
        """Return (level, reason) for a path, or for all of a folder."""

        probe = slashed(path)

        if whole_folder:
            probe = f"{probe.rstrip('/')}/{PROBE}"

        rule = self.rule_for("deny", tool, probe)

        if rule:
            return BLOCKED, rule

        in_project = same_or_inside(path, self.project)
        scopes = [scope for folder, scope in self.folders
                  if same_or_inside(path, folder)]

        if tool in self.blocks and not in_project and not (
            set(scopes) & set(self.trusted)
        ):
            reason = f"{BLOCKS[tool]} is on ({self.blocks[tool]})"

            if scopes:
                reason += ". An additional folder lifts it only from the " \
                          "global settings, or from the personal ones if " \
                          "git does not track that file. This one is in " \
                          + scopes[0]

            return BLOCKED, reason

        for state, level in (("ask", ASKS), ("allow", ALLOWED)):
            rule = self.rule_for(state, tool, probe)

            if rule:
                return level, rule

        if not in_project and not scopes:
            return ASKS, "outside the project, and no rule or folder opens it"

        return ALLOWED if tool == "Read" else MODE, (
            "inside the project" if in_project
            else f"in an additional folder ({scopes[0]})"
        )

    def both(self, path):
        return {tool: self.decide(tool, path) for tool in ("Read", "Edit")}


def rule_changes(old, new, project):
    """List what differs between two lists of settings files."""

    changes = []

    def entries(settings, scope):
        """Return {(kind, meaning): (kind, text, file)}."""

        found = {}

        for file in settings:
            if file.scope != scope:
                continue

            for state, rule in file.rules:
                meaning = rule_meaning(state, rule, file.base, project)
                found.setdefault((state, meaning), (state, rule, file))

            for folder in file.folders:
                place = os.path.normcase(folder_place(folder, project))
                found.setdefault((FOLDERS, place), (FOLDERS, folder, file))

        return found

    def same_rule(entry):
        """Return a key that does not depend on the rule's state."""

        state, rule, file = entry
        return state != FOLDERS and rule_meaning(
            "allow", rule, file.base, project
        )

    current = {scope: entries(new, scope) for scope in SCOPES}

    for scope in SCOPES:
        before, now = entries(old, scope), current[scope]
        added = {key: now[key] for key in now if key not in before}
        by_rule = {same_rule(entry): key for key, entry in added.items()
                   if entry[0] != FOLDERS}

        for key, entry in before.items():
            if key in now:
                continue

            state, text, _ = entry
            change = {"scope": scope, "what": text}
            match = added.pop(by_rule.pop(same_rule(entry), None), None)

            if match:
                change.update({"change": "moved", "from": state,
                               "to": match[0], "entry": match})
            else:
                change.update(change="removed", state=state, entry=entry)
                still = [other for other in SCOPES if key in current[other]]

                if still:
                    change["still_in"] = still

            changes.append(change)

        changes += [
            {"scope": scope, "what": entry[1], "change": "added",
             "state": entry[0], "entry": entry} for entry in added.values()
        ]

        general = [{}, {}]

        for values, settings in zip(general, (old, new)):
            for file in settings:
                if file.scope == scope:
                    values.update(file.general)

        changes += [
            {"scope": scope, "what": name, "change": "general",
             "before": general[0].get(name), "now": general[1].get(name)}
            for name in sorted({*general[0], *general[1]})
            if general[0].get(name) != general[1].get(name)
        ]

    return changes


def describe_change(change):
    return {key: clip(value) if isinstance(value, str) else value
            for key, value in change.items() if key != "entry"}


class Mentions:
    """Finds where a project still names folders. Never shows file contents."""

    def __init__(self, root, access, max_entries, max_seconds):
        self.root = root
        self.access = access
        self.scan = Scan(root, max_entries, max_seconds)
        self.notes = []

    def files(self):
        """Yield the project-relative paths of files worth searching."""

        scan = self.scan
        scan.git = Git(self.root, scan.deadline)
        scan.walk()
        ignored = scan.git.ignored([*filter(None, scan.folders)])
        found = [
            (path, name) for path, folder in scan.folders.items()
            if path not in ignored for name in folder.files
        ]

        # The scan leaves .claude closed, but its notes can name folders.
        waiting = [".claude"] if ".claude" in scan.closed else []

        while waiting and not scan.out_of_time():
            path = waiting.pop()
            scan.folders.setdefault(path, Folder(path))
            listing = scan.list_folder(path) if path.count("/") < 5 else None

            if listing:
                found += [(path, name) for name in listing[0].files]
                waiting += [f"{path}/{name}" for name in listing[1]
                            if name.lower() not in UNSEARCHED_CLAUDE_FOLDERS]

        self.notes += scan.limits
        closed = 0

        for path, name in found:
            parts = path.lower().split("/")

            if (
                secret_kind(name) is not None
                or any(NAME_ROLES.get(part) == "secrets" for part in parts)
                or matches(name, UNSEARCHED_FILES)
                or not matches(name, SEARCHED_FILES + KEY_FILES)
                and KIND_BY_SUFFIX.get(posixpath.splitext(name)[1].lower())
                not in ("source", "docs", "config")
            ):
                continue

            path = f"{path}/{name}" if path else name

            # This script must not read what the user closed for Claude.
            if self.access.decide(
                "Read", os.path.join(self.root, path), whole_folder=False
            )[0] in (BLOCKED, ASKS):
                closed += 1
                continue

            yield path

        if closed:
            self.notes.append(
                f"Did not search {closed} file{'s' * (closed != 1)} that "
                "Claude may not read without asking."
            )

    def forms(self, folder, file_folder):
        """Return a pattern for the ways to write a folder, with only /."""

        plain = folder.replace("\\", "/")
        forms = {plain, slashed(folder)}

        for start, base in (
            ("", self.root), ("", os.path.join(self.root, file_folder)),
            ("(home)", str(Path.home())), ("(temp)", system_temp())
        ):
            try:
                path = os.path.relpath(folder, base).replace("\\", "/")
            except ValueError:
                continue

            if start and path != "." and not path.startswith("../"):
                forms.add(f"{start}/{path}")
            elif not start and path.startswith("../") \
                    and path.count("../") <= 4:
                forms.add(path)

        parts = [
            TEMP_START + re.escape(form[6:]) if form.startswith("(temp)")
            else r"(?:~|\$HOME|\$\{HOME\}|%USERPROFILE%|\$env:USERPROFILE)"
                 + re.escape(form[6:]) if form.startswith("(home)")
            else NOT_BEFORE + re.escape(form)
            for form in sorted(forms, key=len, reverse=True)
        ]

        if strictly_inside(folder, self.root):
            path = os.path.relpath(folder, self.root).replace("\\", "/")
            name = re.escape(path)

            # One bare word is only a folder if it is written like a path.
            parts.append(NOT_BEFORE + (
                rf"(?:\./|/)?{name}" if "/" in path else
                rf"(?:(?:\./|/){name}|{name}(?=/|$)|(?<=[\"'`]){name}"
                rf"(?=[\"'`]))"
            ))

        return f"(?:{'|'.join(parts)}){NOT_AFTER}"

    def patterns(self, folder, inner, file_folder):
        flags = re.M | (re.I if os.name == "nt" else 0)
        skip = [re.compile(self.forms(place, file_folder), flags)
                for place in inner]
        text = self.forms(folder, file_folder)

        if same_or_inside(system_temp(), folder):
            text += "|" + TEMP_WORDS

        return skip, re.compile(text, flags)

    def find(self, folders, new):
        """List the files and lines that name one of the folders."""

        result = []
        patterns = {}
        read = 0

        for path in self.files():
            if read >= MAX_TEXT_FILES or self.scan.out_of_time():
                self.notes.append("Stopped searching for old folder names "
                                  f"after {read} files.")
                break

            try:
                text = read_text(os.path.join(self.root, path))
            except OSError:
                continue

            read += 1

            if "\0" in text:
                continue

            lines = [re.sub("/{2,}", "/", line.replace("\\", "/"))
                     for line in text.splitlines()]
            file_folder = posixpath.dirname(path)

            for folder in folders:
                key = folder, file_folder

                if key not in patterns:
                    patterns[key] = self.patterns(folder, [
                        place for place in new
                        if strictly_inside(place, folder)
                    ], file_folder)

                skip, pattern = patterns[key]
                found = []

                for number, line in enumerate(lines, 1):
                    if pattern.search(line):
                        for other in skip:
                            line = other.sub(" ", line)

                        if pattern.search(line):
                            found.append(number)

                if found:
                    item = {"folder": folder, "file": "/" + path,
                            "lines": found[:20]}

                    if len(found) > 20:
                        item["more_lines"] = len(found) - 20

                    result.append(item)

        return result


def system_temp():
    return os.path.realpath(tempfile.gettempdir())


class Comparison:
    """What changed between two states, and what that means for the work."""

    def __init__(self, root, summary, previous, previous_name):
        self.root = root            # Where the work happens now.
        self.summary = summary
        self.project = os.path.normpath(summary["project"]["folder"])
        self.name = summary["project"]["name"]
        self.not_checked = [
            "Only Claude's file tools are compared. Shell commands and "
            "programs can behave differently.",
            "Rules that an organization manages, rules given for one session, "
            "and hooks."
        ]
        self.conflicts = []
        self.previous = previous
        self.previous_name = previous_name
        self.new = summary["settings"]
        self.old = previous["settings"] if previous else self.new
        self.skip_unreadable()

        # Paths of another system cannot be compared on this one.
        folder = summary["project"]["folder"]
        windows = bool(ntpath.splitdrive(folder)[0]) or "\\" in folder
        self.foreign = windows != (os.name == "nt")
        self.same_project = not self.foreign and any(
            same_or_inside(self.project, folder)
            and same_or_inside(folder, self.project)
            for folder in (str(root), str(root.resolve()))
        )

        if self.foreign:
            self.not_checked.append(
                "The summary comes from another system, so only the rules "
                "are compared, not what they mean for folders."
            )

    def skip_unreadable(self):
        """Use one side for both when the other is not known."""

        old, new = list(self.old), list(self.new)

        for scope in SCOPES:
            problems = []

            for name, settings in (("newer", new), ("older", old)):
                files = [file for file in settings if file.scope == scope]

                if not files:
                    problems.append((name, "it is not in the summary"))
                problems += [(name, clip(file.problem)) for file in files
                             if file.problem]

            if not problems:
                continue

            source = old if problems[0][0] == "newer" else new
            target = new if source is old else old
            target[:] = [file for file in target if file.scope != scope] + [
                file for file in source if file.scope == scope
            ]
            self.not_checked.append(
                f"{scope} settings, {problems[0][0]} state: {problems[0][1]}. "
                "Their rules are treated as unchanged."
            )

        self.old, self.new = old, new

    def conflict(self, kind, folder, detail):
        item = {"kind": kind, "folder": clip(folder),
                "detail": clip(detail, 700)}

        if item not in self.conflicts:
            self.conflicts.append(item)

    def trusted_scopes(self, max_seconds):
        """Return the scopes whose folders lift the blocks.

        Claude Code trusts the personal file only if it cannot have come with
        the project: in a git project that does not track it.
        """

        if self.same_project:
            git = Git(str(self.root), time.monotonic() + max_seconds)

            if git.active and not git.run(
                "ls-files", "--", ".claude/settings.local.json"
            ):
                return "Global", "Personal"

        return ("Global",)

    # Places

    def places(self):
        """Return every place that the settings name, changed ones first."""

        found = {}

        def add(place):
            if place:
                found.setdefault(os.path.normcase(place), place)

        for change in self.changes:
            if "entry" in change:
                add(self.place_of(change["entry"]))

        add(EVERYWHERE)
        add(system_temp())
        add(self.project)

        for file in (*self.new, *self.old):
            for state, rule in file.rules:
                add(self.place_of((state, rule, file)))
            for folder in file.folders:
                add(self.place_of((FOLDERS, folder, file)))

        places = list(found.values())

        if len(places) > MAX_PLACES:
            self.not_checked.append(
                f"Compared only {MAX_PLACES} of {len(places)} places that "
                "the settings name."
            )

        return places[:MAX_PLACES]

    def place_of(self, entry):
        state, text, file = entry
        return folder_place(text, self.project) if state == FOLDERS \
            else rule_place(text, file.base, self.project)

    def compare_places(self):
        self.lost, self.opened = {}, {}

        for place in sorted(self.places(), key=len):
            before, now = self.before.both(place), self.now.both(place)
            steps = [LEVELS.index(now[tool][0]) - LEVELS.index(before[tool][0])
                     for tool in now]

            for found, applies in (
                (self.lost, min(steps) < 0), (self.opened, max(steps) > 0)
            ):
                # Leave out what a folder around it already says.
                if applies and not any(
                    (before, now) == found[other] and (
                        place != system_temp() if other == EVERYWHERE
                        else strictly_inside(place, other)
                    ) for other in found
                ):
                    found[place] = before, now

    def describe_place(self, place, states):
        before, now = states
        changed = [tool for tool in now if before[tool][0] != now[tool][0]]

        def why(state):
            reasons = {}

            for tool in changed:
                reasons.setdefault(state[tool][1], []).append(tool)

            return "; ".join(
                reason if len(reasons) == 1
                else f"{' and '.join(tools)}: {reason}"
                for reason, tools in reasons.items()
            )

        return {
            "folder": self.shown(place),
            **{tool.lower(): {"before": before[tool][0], "now": now[tool][0]}
               for tool in now},
            "why_before": why(before), "why_now": why(now)
        }

    @staticmethod
    def shown(place):
        return EVERYWHERE_ELSE if place == EVERYWHERE else clip(place)

    def new_places(self):
        """Return {place: tool} for what the user opened on purpose.

        The tool is None for a whole folder.
        """

        found = {}
        known = {
            self.place_of(entry) for file in self.old for entry in (
                *((state, rule, file) for state, rule in file.rules
                  if state == "allow"),
                *((FOLDERS, folder, file) for folder in file.folders)
            )
        }

        for change in self.changes:
            if change["change"] not in ("added", "moved"):
                continue

            state, text, file = change["entry"]
            place = self.place_of(change["entry"])
            tool = None if state == FOLDERS else split_rule(text)[0]

            if not place or state not in (FOLDERS, "allow") or place in (
                EVERYWHERE, self.project, *known
            ):
                continue

            if place not in found or not tool:
                found[place] = tool

        for place, (_, now) in self.opened.items():
            if place not in (EVERYWHERE, self.project) and (
                now["Read"][0] == ALLOWED
            ):
                found.setdefault(place, "Read")

        if len(found) > MAX_PLACES:
            self.not_checked.append(
                f"Looked at only {MAX_PLACES} of {len(found)} new places."
            )

        return dict([*found.items()][:MAX_PLACES])

    # Guesses

    def words(self, place):
        """Return the parts of a path that say what it is for."""

        try:
            shared = os.path.commonpath([place, self.project])
            path = os.path.relpath(place, shared)
        except ValueError:
            path = os.path.splitdrive(place)[1]

        return [part.lower() for part in re.split(r"[\\/]", path)
                if part not in ("", ".")]

    def purposes(self, place):
        found = {
            WORD_PURPOSES[word] for part in self.words(place)
            for word in re.split(r"[^a-z0-9]+", part) if word in WORD_PURPOSES
        }
        temp = system_temp()

        if same_or_inside(place, temp) and not same_or_inside(
            self.project, temp
        ) or same_or_inside(temp, place) and place == temp:
            found.add("temporary files")

        return found

    def match_reasons(self, old, new):
        """Say why one folder may replace another, best reason first."""

        shared = sorted(self.purposes(old) & self.purposes(new))
        reasons = [f"Both look like places for {what}" for what in shared]
        first, second = (os.path.basename(p).lower() for p in (old, new))

        if first and first == second:
            reasons.append("Same name")
        elif min(len(first), len(second)) > 3 and SequenceMatcher(
            None, first, second
        ).ratio() >= 0.75:
            reasons.append("Similar name")

        if strictly_inside(new, old):
            reasons.append("The new one is inside the old one")

        name = self.name.lower()

        if len(name) > 2 and any(name in part for part in self.words(new)):
            reasons.append("Its path contains the project's name")

        return reasons

    def likely_moves(self):
        moves = []

        for old in self.lost:
            if old == EVERYWHERE or same_or_inside(self.project, old) or any(
                secret_kind(part) is not None
                or NAME_ROLES.get(part) == "secrets"
                for part in self.words(old)
            ):
                continue

            candidates = []

            for new, tool in self.new.items():
                reasons = self.match_reasons(old, new)

                if reasons and new != old:
                    only_name = reasons == [
                        "Its path contains the project's name"
                    ]
                    now = self.now.both(new)
                    candidates.append({
                        "folder": clip(new), "why": reasons,
                        "certainty": "weak" if only_name else "likely",
                        "usable": BLOCKED not in (now["Read"][0],
                                                  now["Edit"][0])
                    })

            if candidates:
                candidates.sort(key=lambda to: -len(to["why"]))
                moves.append({"from": clip(old), "guess": True,
                              "to": self.shorten(candidates, "candidates",
                                                 10)})

        return moves

    # Conflicts

    def local_kind(self, path):
        """Return "folder", "file", "link", "missing", or None if unknown.

        Asks only about drives that are in use here: others can be slow, off
        limits or on another computer.
        """

        drives = {os.path.splitdrive(str(folder))[0].lower()
                  for folder in (self.root, Path.home(), system_temp())}

        if is_network(path) or (
            os.path.splitdrive(path)[0].lower() not in drives
        ):
            return None

        try:
            mode = os.lstat(path).st_mode
        except (OSError, ValueError):
            return "missing"

        if stat.S_ISLNK(mode) or os.path.isjunction(path):
            return "link"

        return "folder" if stat.S_ISDIR(mode) else "file"

    def find_conflicts(self):
        self.closed = []            # (state, rule, scope, tool, place)

        for file in self.settings:
            for state, rule in file.rules:
                place = state != "allow" and rule_place(
                    rule, file.base, self.project
                )

                if place:
                    self.closed.append((
                        state, rule, file.scope, split_rule(rule)[0], place
                    ))

        for place, tool in self.new.items():
            self.check_new_place(place, tool)

        for change in self.changes:
            self.check_change(change)

        for place in self.lost:
            self.check_old_files(place)

    def check_new_place(self, place, tool):
        tools = (tool,) if tool else ("Read", "Edit")
        levels = {}

        for name in tools:
            level, why = self.now.decide(name, place)

            if level in (BLOCKED, ASKS):
                levels.setdefault((level, why), []).append(name)

        for (level, why), names in levels.items():
            self.conflict(
                "new folder is still blocked" if level == BLOCKED
                else "new folder still asks first", place,
                f"{' and '.join(names)}: {why}. Blocked wins over Asks "
                "first, which wins over Allowed."
            )

        # Smaller places in it that a rule closes.
        for state, rule, scope, rule_tool, inner in self.closed:
            if (
                rule_tool in tools or (state, rule_tool) == ("deny", "Read")
            ) and strictly_inside(inner, place):
                word = "is blocked" if state == "deny" else "asks first"
                self.conflict(
                    f"part of the new folder {word}", inner,
                    f"{clip(rule)} is in {state} ({scope})."
                )

        kind = self.local_kind(place)

        if kind == "missing":
            self.conflict("new folder does not exist", place,
                          "Nothing was found there on this computer.")
        elif kind == "link":
            self.conflict("new folder is a link", place,
                          "It leads to another place, which may need its own "
                          "permission.")
        elif kind is None:
            self.not_checked.append(
                f"Whether {clip(place)} exists: it is on another drive or "
                "computer."
            )

    def check_change(self, change):
        if "entry" not in change:
            return

        state, text, file = change["entry"]

        if change["change"] != "removed":
            why = state != FOLDERS and never_matches(file.scope, text)

            if why:
                self.conflict("rule never matches", text,
                              f"{file.scope}, {state}: {why}")
            return

        place = self.place_of(change["entry"])

        # The same rule in another scope is already in still_in.
        if not place or place == EVERYWHERE or "still_in" in change:
            return

        tool = "Read" if state == FOLDERS else split_rule(text)[0]
        level, why = self.now.decide(tool, place)

        if state in (FOLDERS, "allow") and level == ALLOWED \
                and why != "inside the project":
            self.conflict("removed, but still open", place, f"{tool}: {why}.")
        elif state in ("deny", "ask") and level in (BLOCKED, ASKS) and (
            " is in " in why or " is on " in why
        ):
            self.conflict(f"removed, but still {level.split()[0]}", place,
                          f"{tool}: {why}.")

    def check_old_files(self, place):
        """Count what is left in a folder that Claude can no longer use."""

        before, now = self.lost[place]

        if (
            place == EVERYWHERE or same_or_inside(place, self.project)
            or LEVELS.index(before["Read"][0]) <= LEVELS.index(ASKS)
            and place not in self.moved_from
        ):
            return

        if now["Read"][0] == BLOCKED:
            self.not_checked.append(
                f"Whether {clip(place)} still holds files: it is blocked now."
            )
            return

        if is_broad(place) or same_or_inside(self.project, place) \
                or place == system_temp():
            self.not_checked.append(
                f"Whether {clip(place)} still holds this project's files: "
                "other programs use it too."
            )
            return

        kind = self.local_kind(place)

        if kind is None:
            self.not_checked.append(
                f"Whether {clip(place)} still holds files: it is on another "
                "drive or computer."
            )
        elif kind == "folder":
            count, more = self.count_files(place)

            if count:
                self.conflict(
                    "old folder still has files", place,
                    f"{'More than ' * more}{count} file{'s' * (count != 1)}, "
                    "not counting new folders inside it."
                )

    def count_files(self, folder):
        """Return (number of files, whether there are more)."""

        waiting, count, entries = [folder], 0, 0

        while waiting:
            try:
                with os.scandir(waiting.pop()) as found:
                    for entry in found:
                        entries += 1

                        if entries > MAX_COUNTED:
                            return count, True

                        if entry.is_symlink() or entry.is_junction():
                            continue

                        if not entry.is_dir(follow_symlinks=False):
                            count += 1
                        elif not any(same_or_inside(entry.path, new)
                                     for new in self.new) and (
                            self.now.decide("Read", entry.path)[0] != BLOCKED
                        ):
                            waiting.append(entry.path)
            except OSError:
                continue

        return count, False

    # Whether the summary is still true

    def stale(self):
        if self.foreign or not self.same_project:
            return {"stale": True, "why": [
                "The summary is about another folder than the one being "
                f"worked in: {clip(self.project)}."
            ], "differences": []}

        why, current = [], []
        exported = self.summary["settings"]
        seen = set()

        for file in Review(self.root, None).files:
            saved = [item for item in exported if item.scope == file.scope]

            if file.scope in seen:
                if file.rules or file.folders:
                    self.not_checked.append(
                        "The settings.local.json at the top of the "
                        "repository, which also applies here."
                    )
                continue

            seen.add(file.scope)
            file.general = tidy_general(file.general)

            if file.problem or not saved or saved[0].problem:
                why.append(f"{file.scope} settings could not be compared: " + (
                    file.problem or saved and clip(saved[0].problem)
                    or "they are not in the summary"
                ))
                exported = [i for i in exported if i.scope != file.scope]
                continue

            if os.path.normcase(saved[0].file) != os.path.normcase(
                str(file.path)
            ) and file.scope == "Global":
                self.not_checked.append(
                    f"The app looked at {clip(saved[0].file)}, but this "
                    f"session uses {file.path}."
                )

            known = set(GENERAL)
            saved[0].general = {name: value for name, value
                                in saved[0].general.items() if name in known}
            current.append(file)

        differences = rule_changes(exported, current, self.project)
        unsure = bool(why)

        if differences:
            why.append("The settings changed after the export. Differences "
                       "are from the summary to now.")

        return {
            "stale": True if differences else None if unsure else False,
            "why": why,
            "differences": self.shorten(
                [describe_change(change) for change in differences],
                "differences", 20
            )
        }

    # Result

    def shorten(self, items, what, maximum=MAX_LISTED):
        if len(items) > maximum:
            self.not_checked.append(
                f"Listed only {maximum} of {len(items)} {what}."
            )
            del items[maximum:]

        return items

    def ask(self, paths):
        """Say what Claude can do now in the given paths."""

        result = []

        for path in paths:
            place = folder_place(path, self.project)
            whole = path.endswith(("/", "\\")) or not (
                posixpath.splitext(place.replace("\\", "/"))[1]
            )
            found = {tool: self.now.decide(tool, place, whole)
                     for tool in ("Read", "Edit")}
            result.append({
                "path": path, "read": found["Read"][0],
                "edit": found["Edit"][0], "why": "; ".join(dict.fromkeys(
                    why for _, why in found.values()
                ))
            })

        return result

    def folders_now(self):
        found = {}

        for file in self.settings:
            for folder in file.folders:
                place = folder_place(folder, self.project)
                item = found.setdefault(os.path.normcase(place), {
                    "folder": clip(place), "scopes": [],
                    "read": self.now.decide("Read", place)[0],
                    "edit": self.now.decide("Edit", place)[0]
                })
                item["scopes"].append(file.scope)

                if place in self.new:
                    item["new"] = True

        return list(found.values())

    def run(self, paths, max_entries, max_seconds):
        self.settings = self.new
        self.changes = rule_changes(self.old, self.new, self.project)
        self.new, self.lost, self.opened = {}, {}, {}
        moves, mentions, folders, asked = [], [], [], []
        stale = self.stale()

        if not self.foreign:
            trusted = self.trusted_scopes(max_seconds)
            self.before = Access(self.old, self.project, trusted)
            self.now = Access(self.settings, self.project, trusted)
            self.compare_places()
            self.new = self.new_places()
            moves = self.likely_moves()
            self.moved_from = {
                place for place in self.lost
                if clip(place) in [move["from"] for move in moves]
            }
            self.find_conflicts()
            folders = self.folders_now()
            asked = self.ask(paths)

            if self.same_project:
                mentions = self.find_mentions(max_entries, max_seconds)

        self.note_unclear_rules()
        previous = self.previous
        return {
            "message": self.message(),
            "project": clip(self.name),
            "folder": clip(self.project),
            "exported": clip(self.summary.get("exported")),
            "compared_with": previous and {
                "from": clip(self.previous_name),
                "time": clip(previous["time"]) if previous.get("time")
                else None
            },
            "stale": stale,
            "changes": self.shorten(
                [describe_change(c) for c in self.changes], "changes"
            ),
            "lost": self.shorten(
                [self.describe_place(*item) for item in self.lost.items()],
                "lost folders"
            ),
            "opened": self.shorten(
                [self.describe_place(*item) for item in self.opened.items()],
                "opened folders"
            ),
            "likely_moves": self.shorten(moves, "likely moves"),
            "mentions": self.shorten(mentions, "files with old names"),
            "conflicts": self.shorten(self.conflicts, "conflicts"),
            "folders_now": self.shorten(folders, "additional folders"),
            "asked_paths": asked,
            "not_checked": list(dict.fromkeys(self.not_checked))[:MAX_LISTED],
        }

    def find_mentions(self, max_entries, max_seconds):
        folders = [place for place in self.lost if place != EVERYWHERE
                   and not same_or_inside(self.project, place)
                   or place == system_temp()]
        self.shorten(folders, "lost folders for the search", 20)

        if not folders:
            return []

        search = Mentions(str(self.root), self.now, max_entries, max_seconds)
        found = search.find(folders, self.new)
        self.not_checked += search.notes
        self.not_checked.append(
            "Settings files, .mcp.json, notes outside the project and what "
            "is running now were not searched for old folder names."
        )
        return found

    def note_unclear_rules(self):
        rules = [change["entry"][1] for change in self.changes
                 if "entry" in change and change["entry"][0] != FOLDERS]
        unclear = [
            rule for rule in rules if split_rule(rule)[0] in ("Read", "Edit")
            and re.search(r"[*?\[]|\(!", re.sub(r"/\*\*?\)$", "",
                                             rule.replace("(*)", "")))
        ]

        if unclear:
            self.not_checked.append(
                "Changed rules with a pattern instead of one place are only "
                "in changes, not under folders: "
                + ", ".join(clip(rule) for rule in unclear[:10])
            )

        if any("[hidden]" in hide_secrets(rule) for file in
               (*self.settings, *self.old) for _, rule in file.rules):
            self.not_checked.append(
                "Changes in text that the summary replaced with [hidden]."
            )

    def message(self):
        if not self.previous:
            return (
                "This summary knows no older permissions, so there is "
                "nothing to compare with. If there is an older summary, pass "
                "it with --old. folders_now, conflicts and --path still say "
                "what applies now."
            )

        if not self.changes:
            return "Nothing changed between the two states."

        def count(number, word):
            return f"{number} {word}{'s' * (number != 1)}"

        return (
            f"{count(len(self.changes), 'change')}. Claude can do less in "
            f"{count(len(self.lost), 'place')} and more in "
            f"{count(len(self.opened), 'place')}."
        )


def compare(file, old, project, paths, max_entries, max_seconds):
    root = project_folder(project)

    if not root:
        return 2

    summaries = []

    for name in filter(None, (file, old)):
        try:
            summaries.append(read_summary(name))
        except (OSError, ValueError) as error:
            print(f"ERROR: Could not use {name}: {error}.")
            return 1

    summary = summaries[0]
    previous = summary.get("previous")
    previous_name = previous and previous.get("from")
    comparison_notes = []

    if old:
        older = summaries[1]
        previous = {"time": older.get("exported"),
                    "settings": older["settings"]}
        previous_name = f"the older summary {Path(old).name}"

        if older["project"]["folder"] != summary["project"]["folder"]:
            comparison_notes.append(
                "The older summary is about another folder: "
                + clip(older["project"]["folder"])
            )

    # A mapped drive resolves to a network path, so keep the name in use.
    comparison = Comparison(
        Path(os.path.abspath(project)), summary, previous, previous_name
    )
    comparison.not_checked += comparison_notes
    show(comparison.run(paths, max_entries, max_seconds))
    return 0


# --------------------------------------------------------------------- Command

def main(arguments=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)

    for name, text in (
        ("scan", "show evidence about a folder"),
        ("review", "compare the current permissions with a project")
    ):
        command = commands.add_parser(name, help=text)
        command.add_argument("folder")
        command.add_argument("--max-entries", type=int, default=20000)
        command.add_argument("--max-seconds", type=float, default=20)

    command = commands.add_parser(
        "overview", help="report the permissions of every project in a folder"
    )
    command.add_argument("folder")
    command.add_argument("--depth", type=int, default=3,
                         help="how many folders down to look (default: 3)")
    command.add_argument("--max-entries", type=int, default=50000)
    command.add_argument("--max-seconds", type=float, default=20)

    command = commands.add_parser("check", help="check a permissions file")
    command.add_argument("file")
    command.add_argument("--project", help="also compare with this folder")

    command = commands.add_parser(
        "compare", help="compare an exported summary with older permissions"
    )
    command.add_argument("file")
    command.add_argument("--old", help="an older summary to compare with")
    command.add_argument("--project", default=".",
                         help="the folder being worked in (default: this one)")
    command.add_argument("--path", action="append", default=[],
                         help="also say what Claude can do here now")
    command.add_argument("--max-entries", type=int, default=20000)
    command.add_argument("--max-seconds", type=float, default=20)

    options = parser.parse_args(arguments)

    if options.command == "compare":
        return compare(
            options.file, options.old, options.project, options.path,
            options.max_entries, options.max_seconds
        )

    if options.command in ("scan", "review"):
        action = scan if options.command == "scan" else review
        return action(
            options.folder, options.max_entries, options.max_seconds
        )

    if options.command == "overview":
        return overview(
            options.folder, options.depth, options.max_entries,
            options.max_seconds
        )

    return check(options.file, options.project)


if __name__ == "__main__":
    # Names from the project may not fit the console's character set.
    sys.stdout.reconfigure(errors="backslashreplace")
    sys.exit(main())
