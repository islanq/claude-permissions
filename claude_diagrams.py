"""Diagrams for the help pages, drawn in the colors of the theme."""

import tkinter as tk

from collections import namedtuple
from tkinter import font

from claude_theme import MONO_FONT, UI_FONT, marker_images


# Where a setting can be, from the strongest place to the weakest.
Place = namedtuple("Place", "name where why change")

PLACES = (
    Place(
        "Organization", "managed settings",
        "Some rules must hold for everyone.",
        "Only an administrator can change it."
    ),
    Place(
        "One session", "--settings at the start",
        "You chose it just now, for one task.",
        "It ends with the session."
    ),
    Place(
        "Personal", ".claude/settings.local.json",
        "Your own choice for this project.",
        "Override it for one session with --settings."
    ),
    Place(
        "Shared", ".claude/settings.json",
        "What everyone on this project agreed on.",
        "Override it for yourself in Personal."
    ),
    Place(
        "Global", "~/.claude/settings.json",
        "Your usual choice, for every project.",
        "Override it in Shared or Personal."
    ),
)

# How rules are checked, as (question, action, result, why).
CHECKS = (
    ("Does any rule block it?", "deny", "Blocked",
     "A rule that allows it cannot change this."),
    ("Does any rule ask first?", "ask", "Asks first",
     "Even if another rule allows it."),
    ("Does any rule allow it?", "allow", "Allowed",
     "Claude does it without asking."),
)

GAP = 8
PAD = 12


class Diagram(tk.Canvas):
    """Draws itself again when the theme changes."""

    def __init__(self, parent, palette, width):
        super().__init__(parent, highlightthickness=0, width=width)

        self.width = width
        self.fonts = {
            "normal": font.Font(self, family=UI_FONT, size=10),
            "strong": font.Font(self, family=UI_FONT, size=10, weight="bold"),
            "small": font.Font(self, family=UI_FONT, size=9),
            "path": font.Font(self, family=MONO_FONT, size=9),
        }
        self.recolor(palette)

    def recolor(self, palette):
        self.palette = palette
        self.marks = marker_images(self, palette)
        self.configure(background=palette["field"])
        self.delete("all")
        self.draw()
        self.configure(height=self.bbox("all")[3])

    def draw(self):
        raise NotImplementedError

    def write(self, x, y, text, style="normal", color="text", **options):
        """Write text and return the position below it."""

        item = self.create_text(
            x, y, text=text, font=self.fonts[style],
            fill=self.palette[color], **{"anchor": "nw", **options}
        )
        return self.bbox(item)[3]

    def box(self, left, top, right, bottom, edge="border"):
        item = self.create_rectangle(
            left, top, right, bottom, outline=self.palette[edge],
            fill=self.palette["window"]
        )
        self.tag_lower(item)

    def arrow(self, *points):
        self.create_line(
            *points, fill=self.palette["edge"], width=2, arrow="last",
            arrowshape=(8, 9, 4)
        )


class PlacesDiagram(Diagram):
    """The places a setting can be in. Higher ones win."""

    def draw(self):
        left, right = 34, self.width - 1
        middle = left + PAD + max(
            self.fonts["path"].measure(place.where) for place in PLACES
        ) + 2 * PAD
        top = self.write(left, 0, "Highest place wins", "small", "muted") + 4
        first = top

        for place in PLACES:
            wrap = {"width": right - middle - PAD}
            y = self.write(left + PAD, top + GAP, place.name, "strong")
            y = self.write(left + PAD, y + 2, place.where, "path", "muted")

            z = self.write(middle, top + GAP, place.why, **wrap)
            z = self.write(
                middle, z + 2, place.change, "small", "muted", **wrap
            )

            bottom = max(y, z) + GAP
            fixed = place is PLACES[0]
            self.box(left, top, right, bottom, "deny" if fixed else "border")
            top = bottom + GAP

        self.arrow(12, top - GAP, 12, first)


class RulesDiagram(Diagram):
    """The order in which the rules of all places are checked."""

    def draw(self):
        right = self.width - 1
        split = max(
            self.fonts["normal"].measure(check[0]) for check in CHECKS
        ) + 2 * PAD
        answer = split + 64
        center = split // 2

        y = self.write(
            PAD, GAP, "Rules from all five places, combined", "strong"
        ) + GAP
        self.box(0, 0, right, y)

        for question, action, result, why in CHECKS:
            self.arrow(center, y, center, y + 24)

            if action != "deny":
                self.write(center + 10, y + 3, "No", "small", "muted")

            top = y + 24
            text = answer + PAD + self.marks[action].width()
            line = self.write(text, top + GAP, result, "strong", action)
            y = self.write(
                text, line + 2, why, "small", "muted",
                width=right - text - PAD
            ) + GAP

            self.create_image(
                answer + PAD, (top + GAP + line) // 2, anchor="w",
                image=self.marks[action]
            )
            self.box(answer, top, right, y, action)

            middle = (top + y) // 2
            self.write(PAD, middle, question, anchor="w")
            self.box(0, top, split, y)
            self.arrow(split, middle, answer, middle)
            self.write(
                (split + answer) // 2 - 3, middle - 3, "Yes", "small",
                "muted", anchor="s"
            )

        self.arrow(center, y, center, y + 24)
        self.write(center + 10, y + 3, "No", "small", "muted")
        top = y + 24
        y = self.write(
            PAD, top + GAP, "The permission mode decides", "strong"
        ) + GAP
        self.box(0, top, right, y)


DIAGRAMS = {"places": PlacesDiagram, "rules": RulesDiagram}
