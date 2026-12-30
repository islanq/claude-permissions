"""Reusable panels: folder summary, rules list and path entry."""

import tkinter as tk

from collections import namedtuple
from tkinter import ttk

from claude_rules import (
    ALL_DRIVES, OTHER, RELATIVE, RULE_TYPES, describe_rule
)


# A rule prepared for display. "path" uses the operating system's style.
RuleRow = namedtuple("RuleRow", "action rule note tool group path")

RESULTS = {"deny": "Denied", "ask": "Asks first", "allow": "Allowed"}


def count_of(number, noun):
    return f"{number} {noun}" if number == 1 else f"{number} {noun}s"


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

        ttk.Label(self, text="Read").grid(row=2, column=0, sticky="nw")
        ttk.Label(self, text="Edit").grid(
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
                label.configure(wraplength=event.width)

            for label in (self.read_label, self.edit_label):
                label.configure(wraplength=event.width - 50)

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
                text.set("No rule, so Claude's default applies")
                label.configure(style="Muted.TLabel")
                continue

            described = describe_rule(match.rule, match.base, home)
            text.set(
                f"{RESULTS[match.action]} by {described.tool} rule for "
                f"{described.path} ({match.label} settings)"
            )
            label.configure(style=f"{match.action.title()}.TLabel")

        lines = []

        if access.inside:
            actions = [match.action for match in access.inside]
            counts = ", ".join(
                f"{actions.count(action)} {action}"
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
    """A searchable, sortable list of rules, optionally grouped by drive."""

    COLUMNS = {
        "path": ("Location", 330),
        "action": ("Permission", 95),
        "tool": ("Tool", 75),
        "rule": ("Rule as written", 300),
        "note": ("No effect because of", 280),
    }

    def __init__(self, parent, group_title):
        super().__init__(parent)

        self.group_title = group_title
        self.all_rows = []
        self.row_items = {}
        self.group_items = {}
        self.collapsed = set()
        self.filtered = False
        self.only = None

        # Images by permission, or None to color whole rows instead.
        self.markers = None

        self.sort_column = "path"
        self.descending = False

        self.search = tk.StringVar()
        self.grouped = tk.BooleanVar(value=True)
        self.count = tk.StringVar()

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

        ttk.Checkbutton(
            bar,
            text="Group by drive",
            variable=self.grouped,
            command=self.refresh
        ).pack(side="right", padx=(0, 8))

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
                stretch=name not in ("action", "tool")
            )
            self.tree.heading(
                self.column_id(name),
                anchor="w",
                command=lambda name=name: self.sort_by(name)
            )

        scroll = ttk.Scrollbar(frame, command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)

        scroll.pack(side="right", fill="y")
        self.tree.pack(fill="both", expand=True)

    @staticmethod
    def column_id(name):
        # The tree column, which holds the path, is always called #0.
        return "#0" if name == "path" else name

    def set_rows(self, rows):
        self.all_rows = list(rows)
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

        self.search.set("")
        self.only = (set(rules), description)
        self.refresh()

    def clear_filters(self):
        self.only = None
        self.search.set("")
        self.refresh()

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
        self.filtered = bool(self.search.get().strip() or self.only)

        if self.grouped.get():
            self.add_groups(rows)

        for row in rows:
            item = self.tree.insert(
                self.group_items.get(row.group, ""),
                "end",
                text=row.path,
                values=(row.action.title(), row.tool, row.rule, row.note),
                tags=() if self.markers else (row.action,),
                image=self.markers[row.action] if self.markers else ""
            )
            self.row_items[item] = row

        self.update_labels(len(rows))

    def remember_collapsed(self):
        # Filtering opens every group, which is not the user's choice.
        if self.filtered:
            return

        for group, item in self.group_items.items():
            if self.is_open(item):
                self.collapsed.discard(group)
            else:
                self.collapsed.add(group)

    def matching_rows(self):
        terms = self.search.get().casefold().split()
        rows = []

        for row in self.all_rows:
            if self.only and (row.action, row.rule) not in self.only[0]:
                continue

            text = " ".join(row).casefold()

            if all(term in text for term in terms):
                rows.append(row)

        def key(row):
            if self.sort_column == "action":
                return RULE_TYPES.index(row.action), row.path.casefold()

            return (
                getattr(row, self.sort_column).casefold(),
                row.path.casefold()
            )

        return sorted(rows, key=key, reverse=self.descending)

    def add_groups(self, rows):
        # Drives come first, then rules that belong to no single drive.
        last = (ALL_DRIVES, RELATIVE, OTHER)
        groups = [row.group for row in rows]

        for group in sorted(
            set(groups),
            key=lambda name: (
                last.index(name) + 1 if name in last else 0, name
            )
        ):
            total = count_of(groups.count(group), "rule")

            self.group_items[group] = self.tree.insert(
                "",
                "end",
                text=f"{self.group_title(group)}   ({total})",
                open=self.filtered or group not in self.collapsed,
                tags=("group",)
            )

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
                ["!disabled" if self.grouped.get() else "disabled"]
            )

    def visible_groups(self):
        """Return (group, is_open) in display order."""

        return [
            (group, self.is_open(item))
            for group, item in self.group_items.items()
        ]

    def visible_rows(self):
        """Return the listed rows in display order, open or collapsed."""

        items = []

        for item in self.tree.get_children():
            items.extend(self.tree.get_children(item) or [item])

        return [self.row_items[item] for item in items]

    def selected_rows(self):
        """Return the selected rows. A drive stands for its listed rules."""

        items = []

        for item in self.tree.selection():
            items.extend(self.tree.get_children(item) or [item])

        return [self.row_items[item] for item in dict.fromkeys(items)]


class ManualEntryDialog(tk.Toplevel):
    """Asks for a path that is not connected or not listed."""

    def __init__(self, parent, on_add):
        super().__init__(parent)

        self.on_add = on_add
        self.path = tk.StringVar()
        self.kind = tk.StringVar(value="folder")
        self.error = tk.StringVar()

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
                "Type the full path, for example Y:\\ or Y:\\Photos. "
                "It does not need to be connected."
            ),
            style="Muted.TLabel"
        ).pack(anchor="w", pady=(4, 10))

        entry = ttk.Entry(body, textvariable=self.path, width=64)
        entry.pack(fill="x")

        kinds = ttk.Frame(body)
        kinds.pack(anchor="w", pady=10)

        for text, value in (("Drive or folder", "folder"), ("File", "file")):
            ttk.Radiobutton(
                kinds, text=text, variable=self.kind, value=value
            ).pack(side="left", padx=(0, 14))

        ttk.Label(
            body, textvariable=self.error, style="Deny.TLabel", wraplength=440
        ).pack(anchor="w")

        buttons = ttk.Frame(body)
        buttons.pack(anchor="e", pady=(12, 0))

        ttk.Button(
            buttons, text="Cancel", command=self.destroy
        ).pack(side="left", padx=8)
        ttk.Button(buttons, text="Add", command=self.add).pack(side="left")

        self.bind("<Return>", lambda event: self.add())
        self.bind("<Escape>", lambda event: self.destroy())
        entry.focus_set()

    def add(self):
        try:
            self.on_add(self.path.get(), self.kind.get() == "folder")
        except ValueError as error:
            self.error.set(str(error))
        else:
            self.destroy()
