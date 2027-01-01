"""Sums up the permissions of an item in a word and a color."""

from collections import namedtuple

from claude_rules import (
    BLOCK_READS, BLOCK_WRITES, RULE_TYPES, _covers, _fold, _parse, _segments
)


# From strongest to weakest. A link has to be allowed in both places, so no
# rule at one of them outranks "allow".
STRENGTH = ("deny", "ask", None, "allow")

# By what decides on (reading, editing). Reading that is blocked blocks both.
WORDS = {
    ("deny", "deny"): "Blocked",
    ("ask", "ask"): "Asks first",
    ("allow", "allow"): "Allowed",
}
ONE_TOOL = {
    "deny": "blocked", "ask": "ask first", "allow": "allowed"
}

PathStatus = namedtuple(
    "PathStatus", "access mixed limited link_tools settings_tools"
)


def _is_inside(path, folder):
    return _fold(_segments(path))[:len(_segments(folder))] == \
        _fold(_segments(folder))


def _name_in(pattern, folder):
    """Check whether a rule names a place inside this folder.

    Rules such as "any .env file" reach into every folder, so they do not
    count.
    """

    size = len(folder)
    return (
        pattern[:size] == folder and len(pattern) > size
        and not any(char in pattern[size] for char in "*?[")
    )


class Statuses:
    """Finds the status of many paths, for one state of the settings."""

    def __init__(self, sources, home, project, own_folder, is_additional):
        """project is None for the global settings.

        own_folder is Claude's folder, which it can always use.
        is_additional(path) tells whether Claude may use it like the project.
        """

        self.project = project
        self.own_folder = own_folder
        self.is_additional = is_additional

        self.rules = [
            (action, *parsed)
            for action in RULE_TYPES
            for source in sources
            for rule in source.permissions.get(action, [])
            if (parsed := _parse(rule, source.base, home, project))
        ]

        # What general settings block outside the project.
        self.closed = {
            tool for tool, name in (
                ("Read", BLOCK_READS), ("Edit", BLOCK_WRITES)
            ) if any(source.permissions.get(name) is True
                     for source in sources)
        }

    def find(self, path, is_folder, real=None):
        """Return (action for the color or None, words).

        real is the place that a link leads to.
        """

        result = self.decisions(path, is_folder, real)
        return self.describe(result.access, result.mixed, result.limited)

    def decisions(self, path, is_folder, real=None):
        """Return each tool's decision and any link or settings override."""

        access, mixed = self.access(path, is_folder)
        link_tools = set()

        if real is not None:
            other, _ = self.access(real, is_folder)
            for tool in access:
                if STRENGTH.index(other[tool]) < STRENGTH.index(access[tool]):
                    link_tools.add(tool)
                    access[tool] = other[tool]

        before = access.copy()
        limited = self.limit(path, access)
        settings_tools = {tool for tool in access if access[tool] != before[tool]}
        return PathStatus(access, mixed, limited, link_tools, settings_tools)

    def access(self, path, is_folder):
        """Return what decides on each tool, and whether parts differ."""

        segments = _fold(_segments(path))
        target = segments + ["*"] if is_folder else segments
        access = {"Read": None, "Edit": None}
        inside = []

        for action, tool, pattern in self.rules:
            # A blocked read blocks editing too.
            tools = ("Read", "Edit") if (tool, action) == ("Read", "deny") \
                else (tool,)

            if _covers(pattern, target):
                for name in tools:
                    access[name] = access[name] or action
            elif is_folder and _name_in(pattern, segments):
                inside += [(name, action) for name in tools]

        # Only a stronger rule makes an exception. Any rule beats none.
        order = (*RULE_TYPES, None)
        mixed = any(
            order.index(action) < order.index(access[tool])
            for tool, action in inside
        )
        return access, mixed

    def limit(self, path, access):
        """Apply general settings that block places outside the project.

        Returns whether they leave nothing of what a rule allows.
        """

        if (
            not self.closed or self.is_additional(path)
            or _is_inside(path, self.own_folder)
            or self.project and _is_inside(path, self.project)
        ):
            return False

        # A folder around the project is only partly outside. In the global
        # settings, any folder could become a project.
        partly = self.project is None or any(
            _is_inside(place, path) for place in (self.project,
                                                  self.own_folder)
        )
        allowed = "allow" in access.values()

        for tool in self.closed:
            if not partly:
                access[tool] = "deny"
            elif access[tool] == "allow":
                access[tool] = None

        if access["Read"] == "deny":
            access["Edit"] = "deny"

        return allowed and not any(access.values())

    @staticmethod
    def describe(access, mixed, limited):
        read, edit = access["Read"], access["Edit"]

        if limited:
            return None, "Project only"

        if not read and not edit:
            return None, "Rules inside" if mixed else ""

        # The color shows the stronger of the two.
        color = min(
            (action for action in (read, edit) if action),
            key=RULE_TYPES.index
        )
        words = WORDS.get((read, edit)) or (
            f"{'Edits' if edit == color else 'Read'} {ONE_TOOL[color]}"
        )
        return color, words + (", mixed" if mixed else "")
