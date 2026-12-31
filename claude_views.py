"""Reusable panels and dialogs."""

import os
import tkinter as tk
import webbrowser

from collections import namedtuple
from tkinter import ttk

from claude_rules import (
    ALL_DRIVES, BLOCK_READS, OTHER, RELATIVE, RULE_TYPES,
    describe_rule, diff_rules, remove_rules
)
from claude_theme import MONO_FONT, UI_FONT, ScrolledText


# A rule prepared for display. "path" uses the operating system's style.
RuleRow = namedtuple("RuleRow", "action rule note tool group path")

EXAMPLE_PATHS = (
    "Y:\\ or Y:\\Photos" if os.name == "nt" else "/mnt/usb or /mnt/usb/photos"
)

DOCS = "https://code.claude.com/docs/en/"

# Pages that support the access recommendation, as (title, address).
ACCESS_DOCS = (
    ("Blocking reads outside the project",
     DOCS + "settings-reference#permissions-blockreadsoutsideworkingdirectories"),
    ("What is in the .claude folder", DOCS + "claude-directory"),
    ("How Read and Edit rules work", DOCS + "permissions#read-and-edit"),
)

RESULTS = {"deny": "Denied", "ask": "Asks first", "allow": "Allowed"}


def count_of(number, noun):
    return f"{number} {noun}" if number == 1 else f"{number} {noun}s"


def make_modal(window):
    """Block the other windows once this one is visible.

    Linux refuses to do this for a window that is not on screen yet.
    """

    def grab(event):
        if event.widget is window:
            window.unbind("<Visibility>")
            window.grab_set()

    window.bind("<Visibility>", grab)


def shorten(path, limit=44):
    """Cut the middle out of a long path, keeping both ends."""

    if len(path) <= limit:
        return path

    return f"{path[:limit // 3]}…{path[-(limit - limit // 3 - 1):]}"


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
        "tool": ("Tool", 90),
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
                image=(self.markers or {}).get(row.action, "")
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
                order = (*RULE_TYPES, "setting")
                return order.index(row.action), row.path.casefold()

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


class ReviewDialog(tk.Toplevel):
    """Shows pending changes and helps correct rules with no effect."""

    def __init__(
        self, parent, before, updated, path, label,
        find_conflicts, find_blocked, recommend, describe, on_keep, on_save
    ):
        super().__init__(parent)

        self.before = before
        self.requested = updated
        self.pending = updated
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

        self.title("Review permission changes")
        self.geometry("920x720")
        self.minsize(900, 680)
        self.transient(parent)

        self.create_header(path)
        self.create_controls()
        self.create_access_panel()
        self.create_conflict_panel()

        self.changes = ScrolledText(
            self, font=(MONO_FONT, 10), wrap="word", height=6
        )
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

    def create_controls(self):
        bar = ttk.Frame(self, padding=15)
        bar.pack(side="bottom", fill="x")

        ttk.Label(bar, textvariable=self.count).pack(side="left")

        # macOS ignores button backgrounds, so white text would be unreadable.
        native = self.tk.call("tk", "windowingsystem") == "aqua"
        colors = {} if native else {
            "background": "#16803C",
            "foreground": "white",
            "activebackground": "#116530",
            "activeforeground": "white"
        }

        self.save_button = tk.Button(
            bar,
            command=self.save,
            **colors,
            font=(UI_FONT, 10, "bold"),
            relief="flat",
            cursor="hand2",
            padx=20,
            pady=7
        )
        self.save_button.pack(side="right")

        ttk.Button(
            bar, text="Cancel", command=self.destroy
        ).pack(side="right", padx=8)

        self.undo_button = ttk.Button(
            bar, text="Undo corrections", command=self.undo
        )
        self.undo_button.pack(side="right")

        ttk.Label(
            self, textvariable=self.message, style="Ask.TLabel",
            wraplength=870, padding=(15, 0)
        ).pack(side="bottom", fill="x")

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
            ttk.Button(
                links, text=title, style="Link.TButton", cursor="hand2",
                command=lambda url=url: webbrowser.open(url)
            )
            for title, url in ACCESS_DOCS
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

    def text_for(self, label, action, rule):
        described = self.describe(label, rule)
        return (
            f"{action.title()} {described.tool}  {shorten(described.path)}"
            f"  ({label})"
        )

    def refresh(self):
        self.conflicts, problems = self.find_conflicts(self.pending)
        changes = diff_rules(self.before, self.pending)

        self.changes.configure(state="normal")
        self.changes.delete("1.0", "end")

        for sign, action, rule in changes:
            self.changes.insert(
                "end",
                f"{sign} {action.upper():<7} {rule}\n",
                "added" if sign == "+" else "removed"
            )

        self.changes.configure(state="disabled")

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

        if self.conflicts:
            self.conflict_panel.pack(fill="x", after=self.header)
        else:
            self.conflict_panel.pack_forget()

        self.update_access(changes)
        self.update_corrections()
        self.update_message(changes, problems)

        self.count.set(
            f"{count_of(len(changes), 'pending change')}"
            if changes else "No changes left to save"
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

    def update_access(self, changes):
        """Warn about blocked files, or explain the recommendation."""

        self.blocked = self.find_blocked(self.pending)

        if self.blocked:
            self.access_title.set("Claude needs files that these rules block")
            self.access_text.set("\n".join(
                f"{self.text_for(self.label, 'deny', rule)}  stops: "
                f"{', '.join(needs)}"
                for rule, needs in self.blocked
            ) + (
                "\nAn allow rule cannot make an exception. The recommended "
                "access replaces these rules: Claude's file tools can read "
                "only the project and the files Claude Code needs. Your "
                "login, account details and SSH keys stay denied."
            ))
            self.access_buttons.pack(anchor="w", pady=(8, 0))
        elif ("+", "setting", BLOCK_READS) in changes:
            self.access_title.set("Recommended Claude access")
            self.access_text.set(
                "Claude's file tools can read only the project and the files "
                "Claude Code needs, on every drive. To open another folder, "
                "list it under additionalDirectories; allow rules cannot. "
                "Shell commands are not fully covered. Needs Claude Code "
                "2.1.257 or later."
            )
            self.access_buttons.pack_forget()
        else:
            self.access_panel.pack_forget()
            return

        self.access_panel.pack(fill="x", after=self.header)

    def accept_recommended(self):
        self.pending = self.recommend(
            self.pending, [rule for rule, _ in self.blocked]
        )
        self.refresh()

    def keep_rules(self):
        self.on_keep({rule for rule, _ in self.blocked})
        self.refresh()

    def update_message(self, changes, problems):
        lines = list(problems)

        if ("+", "setting", BLOCK_READS) in changes and any(
            sign == "-" and action == "deny" for sign, action, _ in changes
        ):
            lines.append(
                "Removing these denials gives Claude more access than before: "
                "edits and shell commands there follow its permission mode "
                "again."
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
            "Deny beats ask, and ask beats allow, across global, shared and "
            "personal settings. Corrections apply to the selected rows, or "
            "to all of them."
        )

        others = sorted(
            {
                label for c in self.chosen() for label in (c.label, c.by_label)
            } - {self.label}
        )

        if others:
            text += (
                f" To change a rule in {' or '.join(others)} settings, "
                "switch the configuration scope."
            )

        self.explanation.set(text)

    def drop_unused(self):
        self.pending = remove_rules(self.pending, self.unused_rules())
        self.refresh()

    def remove_stronger(self):
        stronger = self.stronger_rules()
        self.removed_stronger = self.removed_stronger | stronger
        self.pending = remove_rules(self.pending, stronger)
        self.refresh()

    def undo(self):
        self.pending = self.requested
        self.removed_stronger = frozenset()
        self.refresh()

    def save(self):
        if diff_rules(self.before, self.pending) and self.on_save(
            self.pending
        ):
            self.destroy()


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
                f"Type the full path, for example {EXAMPLE_PATHS}. "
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
        make_modal(self)
        entry.focus_set()

    def add(self):
        try:
            self.on_add(self.path.get(), self.kind.get() == "folder")
        except ValueError as error:
            self.error.set(str(error))
        else:
            self.destroy()
