"""Reusable panels and dialogs."""

import os
import re
import tkinter as tk
import webbrowser

from collections import namedtuple
from pathlib import Path
from tkinter import font, ttk

from claude_patterns import (
    ExampleSearch, PatternError, describe, has_wildcard, made_up_examples,
    read_path, widen
)
from claude_rules import (
    ALL_DRIVES, BLOCK_READS, OTHER, RELATIVE, RULE_TYPES, SETTINGS_GROUP,
    apply_changes, describe_rule, diff_rules, is_setting, keep_original, list_changes,
    project_only, remove_rules
)
from claude_settings import (
    ACCESS, DEFAULT, DOCS, KEY, PERMISSIONS, PRESETS, PROJECT_ONLY,
    access_text, explain_setting, permission_name, setting_reach
)
from claude_theme import open_centered, primary_button


# A rule prepared for display. "path" uses the operating system's style, and
# "access" says in words what the rule does.
RuleRow = namedtuple("RuleRow", "action rule note tool group path access")

EXAMPLE_PATHS = (
    "Y:\\ or Y:\\Photos" if os.name == "nt" else "/mnt/usb or /mnt/usb/photos"
)


# Pages that support the access recommendation, as (title, address).
ACCESS_DOCS = (
    ("Blocking reads outside the project",
     DOCS + "settings-reference#permissions-blockreadsoutsideworkingdirectories"),
    ("What is in the .claude folder", DOCS + "claude-directory"),
    ("How Read and Edit rules work", DOCS + "permissions#read-and-edit"),
)

def count_of(number, noun):
    return f"{number} {noun}" if number == 1 else f"{number} {noun}s"


def doc_link(parent, title, url, style="Link.TButton"):
    return ttk.Button(
        parent, text=title, style=style, cursor="hand2",
        command=lambda: webbrowser.open(url)
    )


def rule_text(action, described, label):
    """Name a rule on one line, such as "Blocked: Read files  C:\\"."""

    return (
        f"{ACCESS[action]}: {permission_name(described.tool)}  "
        f"{shorten(described.path, 40)}  ({label})"
    )


def make_modal(window):
    """Show a new window over its parent, and block the other windows.

    Linux refuses to do this for a window that is not on screen yet.
    """

    def grab(event):
        if event.widget is window:
            window.unbind("<Visibility>")
            window.grab_set()

    window.bind("<Visibility>", grab)
    open_centered(window)


def shorten(path, limit=44):
    """Cut the middle out of a long path, keeping both ends."""

    if len(path) <= limit:
        return path

    return f"{path[:limit // 3]}…{path[-(limit - limit // 3 - 1):]}"


def fit_column(tree, column):
    """Make a column as wide as its longest visible text."""

    indent = 20             # For each level, as ttk draws it.
    cell_font = font.nametofont("TkDefaultFont", tree)
    head_font = font.nametofont("TkHeadingFont", tree)
    width = head_font.measure(tree.heading(column, "text"))

    def measure(items, depth):
        nonlocal width

        for item in items:
            if column == "#0":
                image = tree.item(item, "image")
                used = (
                    cell_font.measure(tree.item(item, "text"))
                    + indent * (depth + 1)
                    + (int(tree.tk.call("image", "width", image[0]))
                       if image else 0)
                )
            else:
                used = cell_font.measure(str(tree.set(item, column)))

            width = max(width, used)

            if tree.tk.getboolean(tree.item(item, "open")):
                measure(tree.get_children(item), depth + 1)

    measure(tree.get_children(), 0)
    tree.column(column, width=width + 16)


def fit_clicked_column(event):
    """Fit the column left of a double-clicked separator, as elsewhere."""

    tree = event.widget

    if tree.identify_region(event.x, event.y) != "separator":
        return None

    # The separator reaches a few pixels into the next column.
    fit_column(tree, tree.identify_column(event.x - 6))
    return "break"


class PresetButtons(ttk.Frame):
    """Buttons that fill in both permissions at once."""

    def __init__(self, parent, on_choose):
        super().__init__(parent)

        for column, (name, read, edit) in enumerate(PRESETS):
            self.columnconfigure(column, weight=1, uniform="preset")
            ttk.Button(
                self, text=name,
                command=lambda read=read, edit=edit: on_choose(read, edit)
            ).grid(
                row=0, column=column, sticky="ew",
                padx=(0 if column == 0 else 5, 0)
            )


class FolderSummary(ttk.Frame):
    """Shows which rules decide access to the highlighted item."""

    def __init__(self, parent, on_show_rules):
        super().__init__(parent)

        self.on_show_rules = on_show_rules
        self.path = None
        self.related = set()

        self.title = tk.StringVar()
        self.read_text = tk.StringVar()
        self.edit_text = tk.StringVar()
        self.inside_text = tk.StringVar()

        self.columnconfigure(1, weight=1)

        ttk.Label(
            self, text="Permissions for this item", style="Heading.TLabel"
        ).grid(row=0, column=0, columnspan=2, sticky="w")

        # Beside the heading, so it is easy to find and costs no height.
        self.button = ttk.Button(
            self,
            text="Show related rules",
            command=lambda: self.on_show_rules(self.path, self.related)
        )
        self.button.grid(row=0, column=2, sticky="e")

        title = ttk.Label(
            self, textvariable=self.title, style="Accent.TLabel"
        )
        title.grid(row=1, column=0, columnspan=3, sticky="w", pady=(4, 6))

        ttk.Label(self, text="Read files").grid(row=2, column=0, sticky="nw")
        ttk.Label(self, text="Edit files").grid(
            row=3, column=0, sticky="nw", pady=4
        )

        self.read_label = ttk.Label(self, textvariable=self.read_text)
        self.edit_label = ttk.Label(self, textvariable=self.edit_text)
        self.read_label.grid(
            row=2, column=1, columnspan=2, sticky="w", padx=(12, 0)
        )
        self.edit_label.grid(
            row=3, column=1, columnspan=2, sticky="w", padx=(12, 0), pady=4
        )

        inside = ttk.Label(
            self, textvariable=self.inside_text, style="Muted.TLabel"
        )
        inside.grid(row=4, column=0, columnspan=3, sticky="w")

        # Wrap long paths to the space available.
        def wrap(event):
            for label in (title, inside):
                label.configure(wraplength=event.width - 8)

            for label in (self.read_label, self.edit_label):
                label.configure(wraplength=event.width - 80)

        self.bind("<Configure>", wrap)
        self.clear()

    def clear(self):
        self.title.set("Select a drive, folder or file.")
        self.inside_text.set("")
        self.button.state(["disabled"])

        for text, label in (
            (self.read_text, self.read_label),
            (self.edit_text, self.edit_label)
        ):
            text.set("–")
            label.configure(style="Muted.TLabel")

    def show(self, path, access, home, active_label, problems):
        """Display an Access result.

        Only rules from the open settings file, active_label, can be shown
        in the rules list.
        """

        self.path = path
        self.title.set(str(path))

        for match, text, label in (
            (access.read, self.read_text, self.read_label),
            (access.edit, self.edit_text, self.edit_label)
        ):
            if match is None:
                text.set("Default: no rule, so the permission mode decides")
                label.configure(style="Muted.TLabel")
                continue

            described = describe_rule(match.rule, match.base, home)
            text.set(
                f"{ACCESS[match.action]} by the rule for "
                f"{shorten(described.path, 40)} "
                f"({match.label} settings)"
            )
            label.configure(style=f"{match.action.title()}.TLabel")

        lines = []

        if access.inside:
            actions = [match.action for match in access.inside]
            counts = ", ".join(
                f"{actions.count(action)} {ACCESS[action].lower()}"
                for action in RULE_TYPES if action in actions
            )
            verb = "applies" if len(actions) == 1 else "apply"
            lines.append(
                f"{count_of(len(actions), 'rule')} {verb} to parts of this "
                f"folder: {counts}"
            )

        self.inside_text.set("\n".join(lines + problems))

        self.related = {
            (match.action, match.rule) for match in access.related
            if match.label == active_label
        }
        self.button.state(["!disabled" if self.related else "disabled"])


class RulesView(ttk.Frame):
    """A searchable, sortable list of rules, in groups and with filters."""

    COLUMNS = {
        "path": ("Location", 330),
        "tool": ("Permission", 120),
        "access": ("Access", 110),
        "rule": ("Rule as written", 300),
        "note": ("No effect because of", 280),
    }

    # What the list can be grouped by, and the name of a rule's group.
    GROUPS = {
        "Drive": lambda row: row.group,
        "Permission": lambda row: permission_name(row.tool),
        "Access": lambda row: row.access,
        "Nothing": None,
    }

    # The choice that shows everything, and what a filter compares.
    FILTERS = {
        "tool": ("All permissions", GROUPS["Permission"]),
        "access": ("All access", GROUPS["Access"]),
    }

    def __init__(self, parent, group_title, on_links=None):
        """on_links() is called when the user wants to see links or not."""

        super().__init__(parent)

        self.group_title = group_title
        self.on_links = on_links
        self.all_rows = []
        self.row_items = {}
        self.group_items = {}
        self.collapsed = set()      # As (what it is grouped by, group).
        self.shown_by = None        # What the list is grouped by now.
        self.filtered = False

        # {(action, rule): [(link, real place, result, serious)]}
        self.links = {}
        self.only = None

        # Images by permission, or None to color whole rows instead.
        self.markers = None

        self.sort_column = "path"
        self.descending = False

        self.search = tk.StringVar()
        self.group_by = tk.StringVar(value="Drive")
        self.filters = {name: tk.StringVar(value=everything)
                        for name, (everything, _) in self.FILTERS.items()}
        self.unused = tk.BooleanVar(value=False)
        self.links_shown = tk.BooleanVar(value=False)
        self.count = tk.StringVar()
        self.link_count = tk.StringVar()

        self.create_controls()
        self.create_tree()

        self.search.trace_add("write", lambda *args: self.refresh())

    def create_controls(self):
        bar = ttk.Frame(self)
        bar.pack(fill="x", pady=(0, 8))

        ttk.Label(bar, text="Search").pack(side="left")

        self.search_box = ttk.Entry(bar, textvariable=self.search, width=34)
        self.search_box.pack(side="left", padx=8)
        self.search_box.bind("<Escape>", lambda event: self.clear_filters())

        self.clear_button = ttk.Button(
            bar, text="Clear", command=self.clear_filters
        )
        self.clear_button.pack(side="left")

        ttk.Label(
            bar, textvariable=self.count, style="Muted.TLabel"
        ).pack(side="left", padx=12)

        self.group_buttons = [
            ttk.Button(
                bar,
                text=text,
                command=lambda open=open: self.set_all_open(open)
            )
            for text, open in (("Collapse all", False), ("Expand all", True))
        ]

        for button in self.group_buttons:
            button.pack(side="right", padx=(5, 0))

        self.create_choices()

    def create_choices(self):
        bar = ttk.Frame(self)
        bar.pack(fill="x", pady=(0, 8))
        self.boxes = {}

        for name, title, variable, gap in (
            ("group", "Group by", self.group_by, 18),
            ("tool", "Show", self.filters["tool"], 0),
            ("access", "", self.filters["access"], 18)
        ):
            if title:
                ttk.Label(bar, text=title).pack(side="left")

            box = self.boxes[name] = ttk.Combobox(
                bar, textvariable=variable, state="readonly",
                width=16 if name == "tool" else 13
            )
            box.pack(side="left", padx=(6, gap))
            box.bind("<<ComboboxSelected>>", self.choose)

        self.boxes["group"].configure(values=tuple(self.GROUPS))

        ttk.Checkbutton(
            bar, text="Only rules with no effect", variable=self.unused,
            command=self.refresh
        ).pack(side="left")

        ttk.Checkbutton(
            bar, text="Show links and junctions", variable=self.links_shown,
            command=self.on_links
        ).pack(side="left", padx=(16, 0))

        ttk.Label(
            bar, textvariable=self.link_count, style="Muted.TLabel"
        ).pack(side="left", padx=10)

    def choose(self, event):
        # Otherwise the chosen text stays selected, which looks like an error.
        event.widget.selection_clear()
        self.refresh()

    def create_tree(self):
        frame = ttk.Frame(self)
        frame.pack(fill="both", expand=True)

        self.tree = ttk.Treeview(
            frame,
            columns=tuple(self.COLUMNS)[1:],
            selectmode="extended"
        )

        for name, (title, width) in self.COLUMNS.items():
            self.tree.column(
                self.column_id(name),
                width=width,
                stretch=name not in ("access", "tool")
            )
            self.tree.heading(
                self.column_id(name),
                anchor="w",
                command=lambda name=name: self.sort_by(name)
            )

        scroll = ttk.Scrollbar(frame, command=self.tree.yview)
        across = ttk.Scrollbar(
            frame, orient="horizontal", command=self.tree.xview
        )
        self.tree.configure(
            yscrollcommand=scroll.set, xscrollcommand=across.set
        )

        scroll.pack(side="right", fill="y")
        across.pack(side="bottom", fill="x")
        self.tree.pack(fill="both", expand=True)

    @staticmethod
    def column_id(name):
        # The tree column, which holds the path, is always called #0.
        return "#0" if name == "path" else name

    def set_rows(self, rows):
        self.all_rows = list(rows)

        for name, (everything, value_of) in self.FILTERS.items():
            values = sorted({value_of(row) for row in self.all_rows})
            self.boxes[name].configure(values=(everything, *values))

            if self.filters[name].get() not in values:
                self.filters[name].set(everything)

        self.refresh()

    def set_links(self, links):
        """Show these links below their rules."""

        self.links = links
        self.refresh()

    def set_markers(self, markers):
        self.markers = markers
        self.refresh()

    def sort_by(self, column):
        """Sort by a column, or reverse it if already sorted by it."""

        self.descending = column == self.sort_column and not self.descending
        self.sort_column = column
        self.refresh()

    def show_only(self, rules, description):
        """Limit the list to a set of (action, rule) pairs."""

        self.reset_filters()
        self.only = (set(rules), description)
        self.refresh()

    def clear_filters(self):
        self.reset_filters()
        self.only = None
        self.refresh()

    def reset_filters(self):
        self.search.set("")
        self.unused.set(False)

        for name, (everything, _) in self.FILTERS.items():
            self.filters[name].set(everything)

    def focus_search(self):
        self.search_box.focus_set()
        self.search_box.selection_range(0, "end")

    def set_all_open(self, open):
        for item in self.group_items.values():
            self.tree.item(item, open=open)

    def is_open(self, item):
        return bool(self.tree.tk.getboolean(self.tree.item(item, "open")))

    def refresh(self):
        self.remember_collapsed()

        self.tree.delete(*self.tree.get_children())
        self.row_items.clear()
        self.group_items.clear()

        rows = self.matching_rows()
        self.filtered = bool(
            self.search.get().strip() or self.only or self.unused.get()
            or any(self.filters[name].get() != everything
                   for name, (everything, _) in self.FILTERS.items())
        )
        self.shown_by = self.group_by.get()
        group_of = self.GROUPS[self.shown_by]

        if group_of:
            self.add_groups([group_of(row) for row in rows])

        for row in rows:
            item = self.tree.insert(
                self.group_items[group_of(row)] if group_of else "",
                "end",
                text=row.path,
                values=(
                    permission_name(row.tool), row.access, row.rule, row.note
                ),
                tags=() if self.markers else (row.action,),
                image=(self.markers or {}).get(row.action, "")
            )
            self.row_items[item] = row
            self.add_links(item, row)

        self.update_labels(len(rows))

    def add_links(self, item, row):
        for link, real, result, serious in self.links.get(
            (row.action, row.rule), ()
        ):
            self.tree.insert(
                item, "end", text=str(link),
                values=("Link", result, f"Leads to {real}", ""),
                tags=("warning" if serious else "skipped",)
            )
            self.tree.item(item, open=True)

    def remember_collapsed(self):
        # Filtering opens every group, which is not the user's choice.
        if self.filtered:
            return

        for group, item in self.group_items.items():
            if self.is_open(item):
                self.collapsed.discard((self.shown_by, group))
            else:
                self.collapsed.add((self.shown_by, group))

    def matching_rows(self):
        terms = self.search.get().casefold().split()
        rows = []

        for row in self.all_rows:
            if self.only and (row.action, row.rule) not in self.only[0]:
                continue

            if self.unused.get() and not row.note:
                continue

            if any(
                self.filters[name].get() not in (everything, value_of(row))
                for name, (everything, value_of) in self.FILTERS.items()
            ):
                continue

            text = " ".join((*row, permission_name(row.tool))).casefold()

            if all(term in text for term in terms):
                rows.append(row)

        def key(row):
            if self.sort_column == "access":
                order = (*RULE_TYPES, "setting")
                return order.index(row.action), row.path.casefold()

            return (
                getattr(row, self.sort_column).casefold(),
                row.path.casefold()
            )

        return sorted(rows, key=key, reverse=self.descending)

    def add_groups(self, groups):
        """Add a line for each group. groups has one name for each rule."""

        # Drives come first, then rules that belong to no single drive. The
        # strictest access comes first.
        last = (
            ALL_DRIVES, RELATIVE, OTHER, SETTINGS_GROUP
        ) if self.shown_by == "Drive" else (
            *map(ACCESS.get, RULE_TYPES), *PERMISSIONS.values()
        )

        for group in sorted(
            set(groups),
            key=lambda name: (
                last.index(name) + 1 if name in last
                else 0 if self.shown_by == "Drive" else len(last) + 1, name
            )
        ):
            total = count_of(groups.count(group), "rule")

            self.group_items[group] = self.tree.insert(
                "",
                "end",
                text=f"{self.title_of(group)}   ({total})",
                open=self.filtered
                or (self.shown_by, group) not in self.collapsed,
                tags=("group",)
            )

    def title_of(self, group):
        return self.group_title(group) if self.shown_by == "Drive" else group

    def update_labels(self, shown):
        for name, (title, _) in self.COLUMNS.items():
            if name == self.sort_column:
                title += "  ▼" if self.descending else "  ▲"

            self.tree.heading(self.column_id(name), text=title)

        total = count_of(len(self.all_rows), "rule")
        text = f"{shown} of {total}" if self.filtered else total

        if self.only:
            text += f" related to {self.only[1]}"

        self.count.set(text)
        self.clear_button.state(
            ["!disabled" if self.filtered else "disabled"]
        )

        for button in self.group_buttons:
            button.state(
                ["!disabled" if self.group_items else "disabled"]
            )

    def visible_groups(self):
        """Return (group, is_open) in display order."""

        return [
            (group, self.is_open(item))
            for group, item in self.group_items.items()
        ]

    def rules_in(self, item):
        """Return the lines of rules for a group or a rule. Links have none."""

        if item in self.row_items:
            return [item]

        return [
            child for child in self.tree.get_children(item)
            if child in self.row_items
        ]

    def visible_rows(self):
        """Return the listed rows in display order, open or collapsed."""

        return [
            self.row_items[line] for item in self.tree.get_children()
            for line in self.rules_in(item)
        ]

    def selected_rows(self):
        """Return the selected rows. A group stands for its listed rules."""

        return [self.row_items[line] for line in dict.fromkeys(
            line for item in self.tree.selection()
            for line in self.rules_in(item)
        )]


# Row colors by the first list that has the rule after saving.
RESULT_TAGS = {
    ("deny",): "deny", ("ask",): "ask", ("allow",): "allow",
    ("setting",): "deny", ("directory",): "allow"
}


def in_home(path):
    home = os.path.normcase(Path.home())
    return os.path.normcase(path).startswith(os.path.join(home, ""))


def reach(rule, path=""):
    """Say in a few words what a rule covers."""

    match = re.fullmatch(r"(Read|Edit)(?:\((.+)\))?", rule, re.DOTALL)

    if not match:
        return "Matching uses" if "(" in rule else "Every use"

    pattern = match.group(2)

    if pattern is None:
        return "All files"

    # "folder/*" also covers everything inside the subfolders.
    folder = re.sub(r"/\*\*?$", "", pattern)

    if any(char in folder for char in "*?["):
        return "Matching files"

    if folder != pattern:
        return "All subfolders and files"

    # Look only in the home folder: a disconnected drive can take long to
    # answer.
    if in_home(path):
        if os.path.isfile(path):
            return "Only this file"

        if os.path.isdir(path):
            return "All subfolders and files"

    return "This file or folder"


def explain_change(change, tool, path, limited):
    """Explain a Change in full sentences for people new to the rules.

    limited tells whether a setting keeps this tool inside the project.
    """

    rule, before, after = change

    if is_setting(rule):
        return explain_setting(change)

    is_file_rule = tool in ("Read", "Edit")
    target = f"{'reading' if tool == 'Read' else 'editing'} {path}" if (
        is_file_rule
    ) else f'"{permission_name(tool)}: {path}"'

    if before and after:
        text = (
            f"Changes {target} from {access_text(before).lower()} to "
            f"{access_text(after).lower()}."
        )
    elif after:
        verb = {
            "deny": "Blocks {}.", "allow": "Allows {} without asking.",
            "ask": "Makes Claude ask before {}."
        }[after[0]]
        text = verb.format(target)
    else:
        verb = {
            "deny": "Stops blocking {}.",
            "ask": "Stops always asking before {}.",
            "allow": "Stops allowing {} without asking."
        }[before[0]]
        text = verb.format(target)

    if is_file_rule:
        text += {
            "All files": " Applies to every file on every drive.",
            "All subfolders and files": (
                " Applies to all its subfolders and files, including ones "
                "added later."
            ),
            "Matching files": " Applies to every file that matches.",
            "Only this file": " Applies only to this file.",
            "This file or folder": (
                " Applies to this file, or to everything inside if it is a "
                "folder."
            ),
        }[reach(rule, path)]

    if not after:
        if limited:
            return text + (
                f" Claude still cannot {tool.lower()} there outside the "
                "project, because "
                "a setting blocks that. Files Claude Code needs are the "
                "exception."
            )

        return text + " Other rules or Claude's permission mode then decide."

    if not is_file_rule:
        return text

    if tool == "Read" and "deny" in after:
        text += " Editing is blocked there too."
    else:
        other = "editing" if tool == "Read" else "reading"
        text += f" This does not affect {other}."

    if "deny" in after:
        text += " Shell commands are not fully covered."

    return text


class ChangesTable(ttk.Frame):
    """A sortable list of changes that can each be applied or skipped."""

    COLUMNS = {
        "path": ("Location", 260),
        "reach": ("Applies to", 175),
        "tool": ("Permission", 105),
        "before": ("Now", 90),
        "after": ("After saving", 105),
        "apply": ("Apply?", 70),
    }

    def __init__(self, parent, describe, on_toggle):
        super().__init__(parent)

        # describe(rule) returns the tool and path in the system's style.
        self.describe = describe
        self.on_toggle = on_toggle

        self.rows = []
        self.items = {}
        self.skipped = frozenset()

        # Why a change is suggested, as {rule: text}.
        self.reasons = {}

        # The tools that a setting keeps inside the project.
        self.limited_before = frozenset()
        self.limited = frozenset()

        self.sort_column = None
        self.descending = False
        self.explanation = tk.StringVar()
        self.key = tk.StringVar()

        key = ttk.Label(
            self, textvariable=self.key, style="Muted.TLabel", wraplength=870
        )
        key.pack(side="top", fill="x", pady=(0, 6))

        details = ttk.Label(
            self, textvariable=self.explanation, wraplength=870
        )
        details.pack(side="bottom", fill="x", pady=(8, 0))

        for label in (key, details):
            label.bind("<Configure>", lambda event: event.widget.configure(
                wraplength=event.width
            ))

        scroll = ttk.Scrollbar(self)
        self.tree = ttk.Treeview(
            self, columns=tuple(self.COLUMNS), show="headings", height=4,
            selectmode="extended", yscrollcommand=scroll.set
        )
        scroll.configure(command=self.tree.yview)
        scroll.pack(side="right", fill="y")
        self.tree.pack(fill="both", expand=True)

        for name, (_, width) in self.COLUMNS.items():
            self.tree.column(
                name, width=width, minwidth=width,
                stretch=name in ("path", "reach")
            )
            self.tree.heading(
                name, anchor="w", command=lambda name=name: self.sort_by(name)
            )

        # Changes that will not be saved are struck through.
        self.struck = font.nametofont("TkDefaultFont", self).copy()
        self.struck.configure(overstrike=True)
        self.tree.tag_configure("skipped", font=self.struck)

        self.tree.bind("<Button-1>", self.click)
        self.tree.bind("<space>", self.toggle_selected)
        self.tree.bind("<<TreeviewSelect>>", lambda event: self.explain())

    def show(self, changes, skipped, limited_before, limited):
        selected = {
            rule for rule, item in self.items.items()
            if item in self.tree.selection()
        }
        focused = self.tree.focus()

        self.rows = list(changes)
        self.skipped = frozenset(skipped)
        self.limited_before = limited_before
        self.limited = limited

        self.tree.delete(*self.tree.get_children())
        self.items.clear()

        rows = [(change, self.cells(change)) for change in self.rows]
        used = {cell for _, cells in rows for cell in cells}
        self.key.set("\n".join(
            f"{word}: {meaning}" for word, meaning in KEY.items()
            if word in used
        ))

        if self.sort_column:
            column = tuple(self.COLUMNS).index(self.sort_column)
            rows.sort(
                key=lambda row: row[1][column].casefold(),
                reverse=self.descending
            )

        for index, (change, cells) in enumerate(rows):
            tag = "skipped" if change.rule in self.skipped else (
                RESULT_TAGS.get(change.after[:1], "none")
            )
            self.items[change.rule] = self.tree.insert(
                "", "end", iid=str(index), values=cells, tags=(tag,)
            )

        for name, (title, _) in self.COLUMNS.items():
            if name == self.sort_column:
                title += "  ▼" if self.descending else "  ▲"

            self.tree.heading(name, text=title)

        items = [self.items[rule] for rule in selected if rule in self.items]

        if not items:
            items = self.tree.get_children()[:1]

        self.tree.selection_set(items)

        if focused and items:
            self.tree.focus(items[0])

        self.explain()

    def cells(self, change):
        described = self.describe(change.rule)
        return (
            shorten(described.path, 38),
            setting_reach(change.rule) if is_setting(change.rule)
            else reach(change.rule, described.path),
            permission_name(described.tool),
            self.state(change, change.before, self.limited_before),
            self.state(change, change.after, self.limited),
            "☐ No" if change.rule in self.skipped else "☑ Yes",
        )

    def state(self, change, places, limited):
        """Name a permission, including what applies without a rule."""

        outside = (
            not is_setting(change.rule)
            and self.describe(change.rule).tool in limited
        )
        return access_text(places, PROJECT_ONLY if outside else DEFAULT)

    def item_for(self, rule):
        return self.items[rule]

    def sort_by(self, column):
        self.descending = column == self.sort_column and not self.descending
        self.sort_column = column
        self.show(
            self.rows, self.skipped, self.limited_before,
            self.limited
        )

    def selected_changes(self):
        selection = self.tree.selection()
        return [
            change for change in self.rows
            if self.items.get(change.rule) in selection
        ]

    def explain(self):
        selected = self.selected_changes()

        if len(selected) != 1:
            self.explanation.set(
                "Select one change to see what it does." if self.rows else ""
            )
            return

        change = selected[0]
        described = self.describe(change.rule)
        text = explain_change(
            change, described.tool, described.path,
            described.tool in self.limited
        )

        if change.rule in self.skipped:
            text = f"Not applied, so nothing changes. If applied: {text}"

        if change.rule in self.reasons:
            text += f"\nWhy it is suggested: {self.reasons[change.rule]}"

        if not is_setting(change.rule):
            text += f"\nRule as written: {change.rule}"

        self.explanation.set(text)

    def click(self, event):
        item = self.tree.identify_row(event.y)
        column = self.tree.identify_column(event.x)

        if not item or column != f"#{len(self.COLUMNS)}":
            return None

        self.tree.focus_set()
        self.tree.selection_set(item)
        self.toggle([change.rule for change in self.selected_changes()])
        return "break"

    def toggle_selected(self, event=None):
        self.toggle([change.rule for change in self.selected_changes()])
        return "break"

    def toggle(self, rules):
        """Skip these changes, or apply them if all are skipped."""

        rules = frozenset(rules)

        if rules <= self.skipped:
            self.on_toggle(self.skipped - rules)
        else:
            self.on_toggle(self.skipped | rules)


class ReviewDialog(tk.Toplevel):
    """Shows pending changes and helps correct rules with no effect."""

    def __init__(
        self, parent, before, updated, path, label,
        find_conflicts, find_blocked, recommend, describe, on_keep, on_save,
        intro="", reasons=None, check_links=None, show_links=None
    ):
        """check_links(result) starts a LinkCheck, or returns None.

        show_links(dialog, check, on_fix) lists what it found.
        """

        super().__init__(parent)

        self.check_links = check_links
        self.show_links = show_links
        self.link_check = None
        self.link_timer = None
        self.checked_links = None       # The settings that were checked.
        self.links_seen = False

        self.before = before
        self.requested = updated
        self.pending = updated

        # Rules whose change the user unticked.
        self.skipped = frozenset()

        self.label = label
        self.find_conflicts = find_conflicts
        self.find_blocked = find_blocked
        self.recommend = recommend
        self.describe = describe
        self.on_keep = on_keep
        self.on_save = on_save

        self.conflicts = []

        # Denials that stop Claude from using its own folder.
        self.blocked = []

        # Stronger rules the user chose to remove, as (action, rule).
        self.removed_stronger = frozenset()

        self.message = tk.StringVar()
        self.explanation = tk.StringVar()
        self.access_title = tk.StringVar()
        self.access_text = tk.StringVar()
        self.count = tk.StringVar()
        self.intro = tk.StringVar(value=intro)

        self.title("Review permission changes")
        self.geometry("920x720")
        self.minsize(900, 680)
        self.transient(parent)

        self.create_header(path)
        self.create_controls()
        self.create_access_panel()
        self.create_conflict_panel()

        self.changes = ChangesTable(self, self.describe_change, self.skip)
        self.changes.reasons = reasons or {}
        self.changes.pack(fill="both", expand=True, padx=15, pady=5)

        self.bind("<Escape>", lambda event: self.destroy())
        self.bind("<Control-s>", lambda event: self.save())

        self.refresh()
        make_modal(self)
        self.focus_set()

    def create_header(self, path):
        action = "Updating" if path.exists() else "Creating"

        self.header = ttk.Frame(self, padding=(15, 12, 15, 8))
        self.header.pack(fill="x")

        ttk.Label(
            self.header, text="Review permission changes",
            style="Heading.TLabel"
        ).pack(anchor="w")

        ttk.Label(
            self.header, text=f"{action} {path}", style="Accent.TLabel",
            wraplength=870
        ).pack(anchor="w", pady=(6, 0))

        if self.intro.get():
            ttk.Label(
                self.header, textvariable=self.intro, wraplength=870
            ).pack(anchor="w", pady=(6, 0))

    def create_controls(self):
        bar = ttk.Frame(self, padding=15)
        bar.pack(side="bottom", fill="x")

        ttk.Label(bar, textvariable=self.count).pack(side="left")

        self.save_button = primary_button(bar, command=self.save)
        self.save_button.pack(side="right")

        ttk.Button(
            bar, text="Cancel", command=self.destroy
        ).pack(side="right", padx=8)

        self.undo_button = ttk.Button(
            bar, text="Undo corrections", command=self.undo
        )
        self.undo_button.pack(side="right")

        self.message_label = ttk.Label(
            self, textvariable=self.message, style="Ask.TLabel",
            wraplength=870, padding=(15, 0)
        )
        self.message_label.pack(side="bottom", fill="x")

        self.link_row = ttk.Frame(self, padding=(15, 0))
        self.link_label = ttk.Label(self.link_row)
        self.link_label.pack(side="left")
        self.link_button = ttk.Button(
            self.link_row, text="Show...", style="Link.TButton",
            command=self.open_links
        )

    def create_access_panel(self):
        self.access_panel = ttk.Frame(self, padding=(15, 0, 15, 10))

        ttk.Label(
            self.access_panel, textvariable=self.access_title,
            style="Heading.TLabel"
        ).pack(anchor="w")

        ttk.Label(
            self.access_panel, textvariable=self.access_text, wraplength=870
        ).pack(anchor="w", pady=(2, 6))

        links = ttk.Frame(self.access_panel)
        links.pack(anchor="w")

        ttk.Label(
            links, text="Claude Code docs:", style="Muted.TLabel"
        ).pack(side="left")

        self.doc_links = [
            doc_link(links, title, url) for title, url in ACCESS_DOCS
        ]

        for link in self.doc_links:
            link.pack(side="left", padx=(8, 0))

        self.access_buttons = ttk.Frame(self.access_panel)
        self.accept_button = ttk.Button(
            self.access_buttons, text="Use recommended access",
            command=self.accept_recommended
        )
        self.accept_button.pack(side="left")
        self.keep_button = ttk.Button(
            self.access_buttons, text="Keep my rules",
            command=self.keep_rules
        )
        self.keep_button.pack(side="left", padx=5)

    def create_conflict_panel(self):
        self.conflict_panel = ttk.Frame(self, padding=(15, 0, 15, 8))

        ttk.Label(
            self.conflict_panel, text="Rules that would have no effect",
            style="Heading.TLabel"
        ).pack(anchor="w")

        ttk.Label(
            self.conflict_panel, textvariable=self.explanation,
            style="Muted.TLabel", wraplength=870
        ).pack(anchor="w", pady=(2, 6))

        buttons = ttk.Frame(self.conflict_panel)
        buttons.pack(side="bottom", fill="x", pady=(8, 0))

        self.drop_button = ttk.Button(buttons, command=self.drop_unused)
        self.drop_button.pack(side="left")

        self.stronger_button = ttk.Button(
            buttons, command=self.remove_stronger
        )
        self.stronger_button.pack(side="left", padx=5)

        frame = ttk.Frame(self.conflict_panel)
        frame.pack(fill="both", expand=True)

        self.conflict_list = ttk.Treeview(
            frame, columns=("weak", "strong"), show="headings", height=5
        )
        self.conflict_list.heading(
            "weak", text="Rule with no effect", anchor="w"
        )
        self.conflict_list.heading("strong", text="Overridden by", anchor="w")

        scroll = ttk.Scrollbar(frame, command=self.conflict_list.yview)
        self.conflict_list.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.conflict_list.pack(fill="both", expand=True)

        self.conflict_list.bind(
            "<<TreeviewSelect>>", lambda event: self.update_corrections()
        )

    def describe_change(self, rule):
        return self.describe(self.label, rule)

    def skip(self, rules):
        self.skipped = frozenset(rules)
        self.refresh()

    def result(self):
        """Return the settings to save, without the skipped changes."""

        return keep_original(self.before, self.pending, self.skipped)

    def correct(self, correction):
        """Apply a correction, even to rules whose change was skipped."""

        result = self.result()
        affected = {
            rule for _, _, rule in diff_rules(result, correction(result))
        }
        self.pending = correction(self.pending)
        self.skipped -= affected
        self.refresh()

    def text_for(self, label, action, rule):
        return rule_text(action, self.describe(label, rule), label)

    def refresh(self):
        rows = list_changes(self.before, self.pending)
        self.skipped &= {change.rule for change in rows}

        result = self.result()
        self.conflicts, problems = self.find_conflicts(result)
        changes = diff_rules(self.before, result)

        self.changes.show(
            rows, self.skipped, project_only(self.before),
            project_only(result)
        )

        self.conflict_list.delete(*self.conflict_list.get_children())

        for index, conflict in enumerate(self.conflicts):
            self.conflict_list.insert(
                "", "end", iid=str(index), values=(
                    self.text_for(
                        conflict.label, conflict.action, conflict.rule
                    ),
                    self.text_for(
                        conflict.by_label, conflict.by_action,
                        conflict.by_rule
                    )
                )
            )

        # Leave the room to the changes when there are few conflicts.
        self.conflict_list.configure(
            height=min(max(len(self.conflicts), 1), 5 - 2 * bool(
                self.find_blocked(result)
            ))
        )

        if self.conflicts:
            self.conflict_panel.pack(fill="x", after=self.header)
        else:
            self.conflict_panel.pack_forget()

        self.update_access(changes)
        self.update_corrections()
        self.update_message(changes, problems)

        applied = len(rows) - len(self.skipped)
        self.count.set(
            "No changes left to save" if not applied
            else f"{applied} of {count_of(len(rows), 'change')} selected"
            if self.skipped else count_of(len(rows), "pending change")
        )
        self.save_button.configure(
            text=(
                "Save anyway" if self.conflicts or self.blocked
                else "Save changes"
            ),
            state="normal" if changes else "disabled"
        )
        self.undo_button.state([
            "disabled" if self.pending == self.requested else "!disabled"
        ])
        self.start_link_check(result)
        self.update_caution()

    def update_caution(self):
        """Make the save button yellow while there is something to check."""

        check = self.link_check
        self.save_button.set_caution(bool(
            self.conflicts or self.blocked
            or check and not check.is_alive()
            and any(item.serious for item in check.findings)
        ))

    def start_link_check(self, result):
        """Look for links around the new rules, without a wait."""

        if not self.check_links or result == self.checked_links:
            return

        self.stop_link_check()
        self.checked_links = result
        self.links_seen = False
        self.link_row.pack_forget()
        self.link_check = self.check_links(result)

        if self.link_check:
            self.link_check.start()
            self.link_timer = self.after(50, self.watch_links)

    def watch_links(self):
        self.link_timer = None

        if self.link_check.is_alive():
            self.link_timer = self.after(50, self.watch_links)
        else:
            self.announce_links()

    def announce_links(self):
        self.update_caution()
        found = self.link_check.findings

        if not found and self.link_check.complete:
            return

        serious = sum(item.serious for item in found)
        number = serious or len(found)

        if not found:
            text = ("There was not enough time to look for links in all of "
                    "these folders.")
        elif serious:
            text = (f"{count_of(number, 'link')} "
                    f"{'leaves' if number == 1 else 'leave'} something open "
                    "that these rules seem to cover.")
        else:
            text = (f"{count_of(number, 'link')} "
                    + ("leads to another place." if number == 1
                       else "lead to other places."))

        self.link_label.configure(
            text=text,
            style="Caution.TLabel" if serious else "Muted.TLabel"
        )

        if found:
            self.link_button.pack(side="left", padx=10)
        else:
            self.link_button.pack_forget()

        self.link_row.pack(
            side="bottom", fill="x", pady=(0, 4), after=self.message_label
        )

    def open_links(self):
        self.links_seen = True
        self.show_links(self, self.link_check, lambda fixes: self.correct(
            lambda data: apply_changes(data, fixes)
        ))

    def must_see_links(self):
        """Show ways around the rules once before saving."""

        if not self.link_check or self.links_seen:
            return False

        # It ends by itself after a few seconds.
        self.link_check.join()

        if not any(item.serious for item in self.link_check.findings):
            return False

        self.announce_links()
        self.open_links()
        return True

    def stop_link_check(self):
        if self.link_check:
            self.link_check.stop()

        if self.link_timer:
            self.after_cancel(self.link_timer)
            self.link_timer = None

    def destroy(self):
        self.stop_link_check()
        super().destroy()

    def update_access(self, changes):
        """Warn about blocked files, or explain the recommendation."""

        self.blocked = self.find_blocked(self.result())

        if self.blocked:
            self.access_title.set("Claude needs files that these rules block")
            self.access_text.set("\n".join(
                f"{self.text_for(self.label, 'deny', rule)}  stops: "
                f"{', '.join(needs)}"
                for rule, needs in self.blocked
            ) + (
                "\nA rule that allows them cannot make an exception. The "
                "recommended "
                "access replaces these rules: Claude's file tools can read "
                "only the project and the files Claude Code needs. Your "
                "login, account details and SSH keys stay blocked."
            ))
            self.access_buttons.pack(anchor="w", pady=(8, 0))
        elif ("+", "setting", BLOCK_READS) in changes:
            self.access_title.set("Reading stays inside the project")
            self.access_text.set(
                "Claude's file tools can read only the project and the files "
                "Claude Code needs, on every drive. To open another folder, "
                "add it under Settings > General Claude settings; a rule that "
                "allows it is not enough. "
                "Shell commands are not fully covered. Needs Claude Code "
                "2.1.257 or later."
            )
            self.access_buttons.pack_forget()
        else:
            self.access_panel.pack_forget()
            return

        self.access_panel.pack(fill="x", after=self.header)

    def accept_recommended(self):
        blocking = [rule for rule, _ in self.blocked]
        self.correct(lambda data: self.recommend(data, blocking))

    def keep_rules(self):
        self.on_keep({rule for rule, _ in self.blocked})
        self.refresh()

    def update_message(self, changes, problems):
        lines = list(problems)

        if ("+", "setting", BLOCK_READS) in changes and any(
            sign == "-" and action == "deny" for sign, action, _ in changes
        ):
            lines.append(
                "Removing blocks gives Claude more access than before. Select "
                "a line to see what it changes."
            )

        # Removing a rule that was never saved does not add access.
        if any(
            sign == "-" and (action, rule) in self.removed_stronger
            for sign, action, rule in changes
        ):
            lines.append(
                "Removing a stronger rule gives Claude more access than "
                "before. Check the list above."
            )

        if self.label == "Shared" and any(
            sign == "+" and action == "allow" for sign, action, _ in changes
        ):
            lines.append(
                "Shared allow rules apply only after you trust this "
                "workspace in Claude Code."
            )

        self.message.set("\n".join(lines))

    def chosen(self):
        """Return the selected conflicts, or all when none are selected."""

        selected = self.conflict_list.selection()
        return [self.conflicts[int(item)] for item in selected] or (
            self.conflicts
        )

    def unused_rules(self):
        return {
            (c.action, c.rule) for c in self.chosen() if c.label == self.label
        }

    def stronger_rules(self):
        return {
            (c.by_action, c.by_rule) for c in self.chosen()
            if c.by_label == self.label
        }

    def update_corrections(self):
        unused = len(self.unused_rules())
        stronger = len(self.stronger_rules())

        self.drop_button.configure(
            text=f"Remove {count_of(unused, 'rule')} with no effect "
                 "(suggested)" if unused else "Remove rules with no effect"
        )
        self.drop_button.state(["!disabled" if unused else "disabled"])

        self.stronger_button.configure(
            text=f"Remove {count_of(stronger, 'overriding rule')} instead"
            if stronger else "Remove overriding rules instead"
        )
        self.stronger_button.state(
            ["!disabled" if stronger else "disabled"]
        )

        text = (
            "Blocked wins over Asks first, and Asks first over Allowed, across "
            "global, shared and personal settings. Corrections apply to the "
            "selected rows, or to all of them."
        )

        others = sorted(
            {
                label for c in self.chosen() for label in (c.label, c.by_label)
            } - {self.label}
        )

        if others:
            text += (
                f" To change a rule in {' or '.join(others)} settings, "
                "switch the settings scope."
            )

        self.explanation.set(text)

    def drop_unused(self):
        unused = self.unused_rules()
        self.correct(lambda data: remove_rules(data, unused))

    def remove_stronger(self):
        stronger = self.stronger_rules()
        self.removed_stronger = self.removed_stronger | stronger
        self.correct(lambda data: remove_rules(data, stronger))

    def undo(self):
        self.pending = self.requested
        self.removed_stronger = frozenset()
        self.refresh()

    def save(self):
        result = self.result()

        if self.must_see_links():
            return

        if diff_rules(self.before, result) and self.on_save(result):
            self.destroy()


def describe_examples(path, search, limit=5):
    """List what a typed path covers now, or could cover."""

    found = [str(place) + (os.sep if folder else "")
             for place, folder in search.found]

    if not has_wildcard(path):
        return "" if found else (
            "Nothing is there right now. The rule applies once it exists."
        )

    def listed(paths):
        return "".join(f"\n    {shorten(str(place), 84)}" for place in paths)

    if found:
        number = count_of(len(found), "item")
        more = len(found) - limit
        return (
            "Right now, your changes would apply to "
            f"{'' if search.complete else 'at least '}{number}:"
            + listed(found[:limit])
            + (f"\n    and {more} more" if more > 0 else "")
        )

    matching, others = made_up_examples(path)
    return (
        ("Nothing matches right now." if search.complete else
         "Nothing was found in a short search.")
        + " For example, your changes would apply to:" + listed(matching)
        + ("\nThey would not apply to:" + listed(others) if others else "")
    )


class ManualEntryDialog(tk.Toplevel):
    """Asks for a path, and explains what it covers while the user types."""

    # Of the part that explains the path.
    WIDTH = 560
    HEIGHT = 200

    def __init__(self, parent, on_add, browse, project=None):
        """browse(dialog, on_choose) lets the user choose existing paths."""

        super().__init__(parent)

        self.on_add = on_add
        self.browse = browse
        self.project = project
        self.path = tk.StringVar(self)
        self.kind = tk.StringVar(self, "folder")
        self.kind_chosen = False
        self.error = tk.StringVar(self)
        self.meaning = tk.StringVar(self)
        self.examples = tk.StringVar(self)
        self.fix = None
        self.shown = None           # The explained (path, is a folder).
        self.search = None
        self.timer = None

        self.title("Add path")
        self.resizable(False, False)
        self.transient(parent)

        body = ttk.Frame(self, padding=18)
        body.pack(fill="both", expand=True)

        ttk.Label(
            body, text="Drive, folder or file path", style="Heading.TLabel"
        ).pack(anchor="w")

        ttk.Label(
            body,
            text=(
                f"Type the full path, for example {EXAMPLE_PATHS}. "
                "It does not need to be connected.\n"
                "* stands for any text in one name, and ** for any number of "
                "folders.\n"
                "Or browse to choose several files and folders at once."
            ),
            style="Muted.TLabel"
        ).pack(anchor="w", pady=(4, 10))

        row = ttk.Frame(body)
        row.pack(fill="x")

        self.browse_button = ttk.Button(
            row, text="Browse...",
            command=lambda: self.browse(self, self.add_chosen)
        )
        self.browse_button.pack(side="right", padx=(8, 0))

        entry = ttk.Entry(row, textvariable=self.path, width=64)
        entry.pack(side="left", fill="x", expand=True)

        kinds = ttk.Frame(body)
        kinds.pack(anchor="w", pady=10)
        self.kind_buttons = []

        for text, value in (("Drive or folder", "folder"), ("File", "file")):
            button = ttk.Radiobutton(
                kinds, text=text, variable=self.kind, value=value,
                command=self.choose_kind
            )
            button.pack(side="left", padx=(0, 14))
            self.kind_buttons.append(button)

        self.create_answer(body)

        buttons = ttk.Frame(body)
        buttons.pack(anchor="e", pady=(12, 0))

        ttk.Button(
            buttons, text="Cancel", command=self.destroy
        ).pack(side="left", padx=8)
        self.add_button = primary_button(buttons, text="Add", command=self.add)
        self.add_button.pack(side="left")

        self.path.trace_add("write", self.wait_to_check)
        self.bind("<Return>", lambda event: self.add())
        self.bind("<Escape>", lambda event: self.destroy())
        self.check()
        make_modal(self)
        entry.focus_set()

    def create_answer(self, body):
        """Make the place that says what the typed path means."""

        answer = ttk.Frame(body)
        answer.pack(fill="x")

        # Keep the size, so that the buttons stay in place while typing.
        answer.columnconfigure(1, minsize=self.WIDTH)
        ttk.Frame(answer, height=self.HEIGHT).grid(
            row=0, column=0, rowspan=5, sticky="ns"
        )
        answer.rowconfigure(4, weight=1)

        def label(row, variable, style):
            made = ttk.Label(
                answer, textvariable=variable, style=style,
                wraplength=self.WIDTH, justify="left"
            )

            def show(*_):
                if variable.get():
                    made.grid(row=row, column=1, sticky="nw", pady=(0, 8))
                else:
                    made.grid_remove()

            variable.trace_add("write", show)

        label(0, self.error, "Deny.TLabel")
        label(1, self.meaning, "TLabel")
        label(3, self.examples, "Muted.TLabel")

        self.fix_row = ttk.Frame(answer)
        self.fix_label = ttk.Label(self.fix_row, style="Muted.TLabel")
        self.fix_label.pack(anchor="w")
        self.fix_button = ttk.Button(
            self.fix_row, style="Link.TButton", command=self.use_fix
        )
        self.fix_button.pack(anchor="w")

    def wait_to_check(self, *_):
        """Check soon, but not after every single key."""

        if self.timer:
            self.after_cancel(self.timer)

        self.timer = self.after(250, self.check)

    def choose_kind(self):
        self.kind_chosen = True
        self.check()

    def read(self):
        return read_path(
            self.path.get(), self.kind.get() == "folder", Path.home(),
            self.project
        )

    def check(self):
        """Say what is wrong with the typed path, or what it covers."""

        if self.timer:
            self.after_cancel(self.timer)
            self.timer = None

        self.stop_search()
        self.error.set("")
        self.meaning.set("")
        self.examples.set("")
        self.offer(None)
        self.add_button.configure(state="disabled")

        if not self.path.get().strip():
            return

        try:
            path, folder = self.read()
        except PatternError as error:
            self.error.set(f"This path does not work yet. {error}")
            self.offer(error.correction, "Did you mean:")
            return

        path = Path(path)

        if not self.kind_chosen and not has_wildcard(path.name):
            # A guess, until the search below finds the real thing.
            name = path.name.lower()
            folder = folder and not path.suffix and not name.startswith(".env")

            if re.search(r"\*\*[\\/]*$", self.path.get().strip()):
                folder = True

        self.add_button.configure(state="normal")
        self.explain(path, folder)

        self.search = ExampleSearch(
            path, folder if self.kind_chosen else None
        )
        self.search.start()
        self.examples.set("Looking for examples...")
        self.timer = self.after(30, self.show_examples, path, folder)

    def explain(self, path, folder):
        self.shown = path, folder
        self.kind.set("folder" if folder else "file")
        self.meaning.set(describe(path, folder))
        self.offer(
            widen(path),
            "To cover any depth, did you mean:"
        )

    def offer(self, correction, text=""):
        """Show a path that the user can take over with a click."""

        self.fix = correction and str(correction)

        if not self.fix:
            self.fix_row.grid_remove()
            return

        self.fix_label.configure(text=text)
        self.fix_button.configure(text=shorten(self.fix, 90))
        self.fix_row.grid(row=2, column=1, sticky="nw", pady=(0, 8))

    def use_fix(self):
        self.path.set(self.fix)
        self.check()

    def show_examples(self, path, folder):
        """Wait for the search, then show what it found."""

        self.timer = None

        if self.search.is_alive():
            self.timer = self.after(30, self.show_examples, path, folder)
            return

        search, self.search = self.search, None

        if search.found and not self.kind_chosen \
                and not has_wildcard(path.name) \
                and search.found[0][1] != folder \
                and not (folder and self.path.get().rstrip().endswith("**")):
            folder = search.found[0][1]
            self.explain(path, folder)

        self.examples.set(describe_examples(path, search))

    def stop_search(self):
        if self.search:
            self.search.stop()
            self.search = None

    def destroy(self):
        self.stop_search()

        if self.timer:
            self.after_cancel(self.timer)
            self.timer = None

        super().destroy()

    def add(self):
        # The user may press Enter before the last change was checked.
        if self.timer and not self.search:
            self.check()

        if str(self.add_button.cget("state")) == "disabled":
            return

        # Give the search a moment to see whether this is a file or folder.
        if self.search:
            self.search.join(0.5)

            if not self.search.is_alive():
                self.after_cancel(self.timer)
                self.show_examples(*self.shown)

        try:
            self.on_add(self.path.get(), self.kind.get() == "folder", True)
        except ValueError as error:
            self.error.set(str(error))
        else:
            self.destroy()

    def add_chosen(self, chosen):
        """Add browsed paths, given as (path, whether it is a folder)."""

        rejected = []

        for path, folder in chosen:
            try:
                self.on_add(str(path), folder)
            except ValueError as error:
                rejected.append(f"{path}: {error}")

        if rejected:
            self.error.set("Could not add:\n" + "\n".join(rejected))
        else:
            self.destroy()
