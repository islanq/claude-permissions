"""Sums up the permissions of an item in a word and a color."""

from collections import namedtuple

from claude_rules import (
    BLOCK_READS, BLOCK_WRITES, RULE_TYPES, Match, _covers, _fold, _parse,
    _segments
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
    "PathStatus", "access mixed limited link_tools settings_tools deciding"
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

        self.rules = {
            Match(source.label, action, rule, source.base): parsed
            for action in RULE_TYPES
            for source in sources
            for rule in source.permissions.get(action, [])
            if (parsed := _parse(rule, source.base, home, project))
        }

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

        deciding, mixed = self.matches(path, is_folder)
        access = self.actions(deciding)
        link_tools = set()

        if real is not None:
            target, _ = self.matches(real, is_folder)
            other = self.actions(target)
            for tool in access:
                if STRENGTH.index(other[tool]) < STRENGTH.index(access[tool]):
                    link_tools.add(tool)
                    access[tool] = other[tool]
                    deciding[tool] = target[tool]

        before = access.copy()
        limited = self.limit(path, access)
        settings_tools = {tool for tool in access if access[tool] != before[tool]}
        for tool in settings_tools:
            deciding[tool] = None
        return PathStatus(access, mixed, limited, link_tools, settings_tools,
                          deciding)

    def access(self, path, is_folder):
        """Return what decides on each tool, and whether parts differ."""

        deciding, mixed = self.matches(path, is_folder)
        return self.actions(deciding), mixed

    @staticmethod
    def actions(deciding):
        return {tool: match.action if match else None
                for tool, match in deciding.items()}

    def matches(self, path, is_folder):
        segments = _fold(_segments(path))
        target = segments + ["*"] if is_folder else segments
        deciding = {"Read": None, "Edit": None}
        inside = []

        for match, (tool, pattern) in self.rules.items():
            # A blocked read blocks editing too.
            tools = ("Read", "Edit") if (tool, match.action) == ("Read", "deny") \
                else (tool,)

            if _covers(pattern, target):
                for name in tools:
                    deciding[name] = deciding[name] or match
            elif is_folder and _name_in(pattern, segments):
                inside += [(name, match.action) for name in tools]

        # Only a stronger rule makes an exception. Any rule beats none.
        order = (*RULE_TYPES, None)
        access = self.actions(deciding)
        mixed = any(
            order.index(action) < order.index(access[tool])
            for tool, action in inside
        )
        return deciding, mixed

    def covers_rule(self, match, path, is_folder):
        """Check one saved rule against a whole folder or an individual file."""

        _, pattern = self.rules[match]
        segments = _fold(_segments(path))
        return _covers(pattern, segments + ["*"] if is_folder else segments)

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
