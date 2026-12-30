import hashlib
import json
import os
import shutil
import tempfile
import tkinter as tk

from datetime import datetime
from pathlib import Path
from tkinter import ttk, filedialog, messagebox

import claude_theme

from claude_rules import (
    RULE_TYPES,
    Source,
    apply_changes,
    check_literal,
    find_conflicts,
)
from claude_theme import ScrolledText


ACTIONS = ("Unchanged", "Default", "Allow", "Ask", "Deny")

# Backups kept for each settings file.
BACKUP_LIMIT = 10

SETTINGS = {
    "Personal": "settings.local.json",
    "Shared": "settings.json",
}

HELP_TEXT = """
CLAUDE CODE PERMISSIONS

DEFAULT BEHAVIOR

Read
    Claude normally reads files within its working
    directories without requesting confirmation.

Edit
    In default permission mode, modifications normally
    require approval. Other permission modes can change
    that behavior.

No explicit rule
    Existing inherited rules and the active permission
    mode determine access.

PERMISSION OPTIONS

Unchanged
    Leave existing rules untouched.

Default
    Remove the exact corresponding rule from this
    settings file. Other matching rules remain active.

Allow
    Preapprove matching operations where permitted.

Ask
    Request confirmation for matching operations.

Deny
    Prevent matching operations through covered tools.

PRECEDENCE

    Deny > Ask > Allow

A matching denial takes precedence over an allowance.

SCOPE

Recursive
    Applies to all contents at every depth.

Without subfolders
    Adds one rule for each file directly inside the
    folder. Files created later are not covered.
    A single wildcard is not used because it would
    also match everything inside the subfolders.

Individual files
    Applies to the selected file path.

CONFIGURATION FILES

Personal
    .claude/settings.local.json
    Intended for personal project preferences.

Shared
    .claude/settings.json
    Intended for project-wide settings.

BACKUPS

    The last 10 versions of each file are kept in
    .claude/permission-manager-backups in your user
    folder, outside the project.

IMPORTANT

Rules displayed here are from the selected settings
file. User, managed, session, and other project rules
can also affect effective permissions.

Native rules do not provide complete filesystem
isolation. Shell commands and external tools may
still access restricted content.

Start Claude Code from the selected project root
so project-relative paths resolve as expected.
"""


def is_link(path):
    return (
        path.is_symlink()
        or getattr(path, "is_junction", lambda: False)()
    )


def read_settings(path):
    """Return a settings file as (raw bytes, validated data)."""

    raw = path.read_bytes() if path.exists() else None
    data = json.loads(raw.decode("utf-8-sig")) if raw is not None else {}

    if not isinstance(data, dict):
        raise ValueError("Settings must contain a JSON object.")

    permissions = data.get("permissions", {})

    if not isinstance(permissions, dict):
        raise ValueError("Invalid permissions object.")

    for key in RULE_TYPES:
        values = permissions.get(key, [])

        if not isinstance(values, list) or not all(
            isinstance(value, str) for value in values
        ):
            raise ValueError(f"Invalid {key} rules.")

    return raw, data


def back_up(path):
    """Copy settings outside the project and keep only recent copies."""

    # The hash separates projects that share a folder name.
    project = path.parent.parent
    digest = hashlib.sha256(str(path).encode("utf-8")).hexdigest()[:10]

    folder = (
        Path.home()
        / ".claude"
        / "permission-manager-backups"
        / f"{project.name or 'root'}-{digest}"
    )
    folder.mkdir(parents=True, exist_ok=True)

    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    shutil.copy2(path, folder / f"{path.name}.{timestamp}.bak")

    for old in sorted(folder.glob("*.bak"))[:-BACKUP_LIMIT]:
        old.unlink()


class PermissionManager(tk.Tk):

    # True when editing the user-level settings.
    global_mode = False

    def __init__(self):
        super().__init__()

        self.title("Claude Permission Manager")
        self.geometry("1100x720")
        self.minsize(850, 580)

        self.project = None
        self.settings_path = None
        self.original_bytes = None
        self.data = {}
        self.paths = {}

        self.location = tk.StringVar(
            value="Select a project directory to begin."
        )
        self.config = tk.StringVar(value="Personal")
        self.read_action = tk.StringVar(value="Unchanged")
        self.edit_action = tk.StringVar(value="Unchanged")
        self.recursive = tk.BooleanVar(value=True)
        self.status = tk.StringVar(value="Ready")
        self.selection_text = tk.StringVar(value="Nothing selected")

        self.theme = tk.StringVar(value=claude_theme.load_preference())

        self.create_menu()
        self.create_layout()
        self.apply_theme()

    def set_theme(self, theme):
        self.theme.set(theme)
        self.apply_theme()

        try:
            claude_theme.save_preference(theme)
        except OSError as error:
            self.status.set(f"Could not remember the theme: {error}")

    def apply_theme(self):
        self.palette = claude_theme.palette_for(self.theme.get())
        claude_theme.apply_theme(self, self.palette)

    def create_menu(self):
        # The native Windows menu bar cannot be dark, so use buttons.
        bar = ttk.Frame(self, padding=(10, 4, 10, 0))
        bar.pack(fill="x")

        file_menu = self.add_menu(bar, "File")
        file_menu.add_command(
            label="Open project...",
            command=self.open_project
        )
        file_menu.add_command(
            label="Reload settings",
            command=self.reload_settings
        )
        file_menu.add_separator()
        file_menu.add_command(label="Exit", command=self.destroy)

        permissions = self.add_menu(bar, "Permissions")
        permissions.add_command(
            label="Current permissions",
            command=lambda: self.tabs.select(1)
        )
        permissions.add_command(
            label="Permission behavior",
            command=lambda: self.tabs.select(2)
        )
        permissions.add_command(
            label="View settings JSON",
            command=self.view_json
        )

        view = self.add_menu(bar, "View")

        for theme in claude_theme.THEMES:
            view.add_radiobutton(
                label="Match system" if theme == "System" else theme,
                variable=self.theme,
                value=theme,
                command=lambda choice=theme: self.set_theme(choice)
            )

        self.bind("<Control-o>", lambda event: self.open_project())
        self.bind("<F5>", lambda event: self.reload_settings())

    @staticmethod
    def add_menu(bar, label):
        button = ttk.Menubutton(bar, text=label)
        button.pack(side="left")

        menu = tk.Menu(button, tearoff=False)
        button.configure(menu=menu)
        return menu

    def create_layout(self):
        header = ttk.Frame(self, padding=15)
        header.pack(fill="x")

        ttk.Label(
            header,
            text="Claude Permission Manager",
            style="Title.TLabel"
        ).pack(anchor="w")

        toolbar = ttk.Frame(header)
        toolbar.pack(fill="x", pady=(12, 0))
        self.create_toolbar(toolbar)

        # Packed before the tabs so a small window never hides it.
        self.status_bar = ttk.Label(
            self,
            textvariable=self.status,
            padding=(15, 7)
        )
        self.status_bar.pack(side="bottom", fill="x")
        ttk.Frame(self, height=1, style="Line.TFrame").pack(
            side="bottom", fill="x"
        )

        self.tabs = ttk.Notebook(self)
        self.tabs.pack(
            fill="both",
            expand=True,
            padx=15,
            pady=(0, 10)
        )

        self.editor = ttk.Frame(self.tabs, padding=10)
        self.overview = ttk.Frame(self.tabs, padding=10)
        self.help_tab = ttk.Frame(self.tabs, padding=10)

        self.tabs.add(self.editor, text="  File explorer  ")
        self.tabs.add(self.overview, text="  Current permissions  ")
        self.tabs.add(self.help_tab, text="  Default behavior  ")

        self.create_editor()
        self.create_overview()

        help_box = ScrolledText(
            self.help_tab,
            font=("Consolas", 11),
            wrap="word",
            padx=18,
            pady=12
        )
        help_box.pack(fill="both", expand=True)
        help_box.insert("1.0", HELP_TEXT)
        help_box.configure(state="disabled")

    def create_toolbar(self, toolbar):
        ttk.Button(
            toolbar,
            text="Open project...",
            command=self.open_project
        ).pack(side="left")

        ttk.Label(
            toolbar,
            textvariable=self.location
        ).pack(side="left", padx=12, fill="x", expand=True)

        ttk.Label(toolbar, text="Settings").pack(side="left")

        config_box = ttk.Combobox(
            toolbar,
            textvariable=self.config,
            values=tuple(SETTINGS),
            state="readonly",
            width=12
        )
        config_box.pack(side="left", padx=8)
        config_box.bind(
            "<<ComboboxSelected>>",
            lambda event: self.reload_settings()
        )

        ttk.Button(
            toolbar,
            text="Reload",
            command=self.reload_settings
        ).pack(side="left")

    def create_editor(self):
        split = ttk.Panedwindow(
            self.editor,
            orient="horizontal"
        )
        split.pack(fill="both", expand=True)

        left = ttk.Frame(split, padding=5)
        right = ttk.Frame(split, padding=12)

        split.add(left, weight=3)
        split.add(right, weight=2)

        ttk.Label(
            left,
            text="Project files",
            style="Heading.TLabel"
        ).pack(anchor="w", pady=(0, 8))

        tree_frame = ttk.Frame(left)
        tree_frame.pack(fill="both", expand=True)

        self.tree = ttk.Treeview(
            tree_frame,
            show="tree",
            selectmode="extended"
        )
        self.tree.column("#0", width=370)

        scrollbar = ttk.Scrollbar(
            tree_frame,
            command=self.tree.yview
        )
        self.tree.configure(yscrollcommand=scrollbar.set)

        scrollbar.pack(side="right", fill="y")
        self.tree.pack(fill="both", expand=True)

        self.tree.bind("<<TreeviewOpen>>", self.expand_folder)
        self.tree.bind(
            "<<TreeviewSelect>>",
            lambda event: self.update_preview()
        )

        ttk.Label(
            left,
            text="Ctrl or Shift to select multiple items."
        ).pack(anchor="w", pady=8)

        ttk.Label(
            right,
            text="Configure permissions",
            style="Heading.TLabel"
        ).pack(anchor="w")

        ttk.Label(
            right,
            textvariable=self.selection_text,
            wraplength=340
        ).pack(anchor="w", pady=12)

        for title, variable in (
            ("Read / Search", self.read_action),
            ("Edit / Create / Write", self.edit_action)
        ):
            ttk.Label(right, text=title).pack(
                anchor="w",
                pady=(8, 3)
            )

            box = ttk.Combobox(
                right,
                textvariable=variable,
                values=ACTIONS,
                state="readonly"
            )
            box.pack(fill="x")
            box.bind(
                "<<ComboboxSelected>>",
                lambda event: self.update_preview()
            )

        ttk.Checkbutton(
            right,
            text="Include subfolders and future files",
            variable=self.recursive,
            command=self.update_preview
        ).pack(anchor="w", pady=15)

        presets = ttk.LabelFrame(
            right,
            text="Quick presets",
            padding=8
        )
        presets.pack(fill="x", pady=(0, 12))

        for name, read, edit in (
            ("Block all", "Deny", "Deny"),
            ("Read only", "Unchanged", "Deny"),
            ("Ask first", "Ask", "Ask"),
            ("Reset", "Default", "Default")
        ):
            ttk.Button(
                presets,
                text=name,
                command=lambda r=read, e=edit: self.preset(r, e)
            ).pack(side="left", expand=True, fill="x", padx=2)

        ttk.Label(
            right,
            text="Rule preview",
            style="Heading.TLabel"
        ).pack(anchor="w", pady=(0, 5))

        self.preview = ScrolledText(
            right,
            font=("Consolas", 10),
            height=9,
            wrap="word",
            state="disabled"
        )

        self.apply_button = ttk.Button(
            right,
            text="Review and apply permissions",
            command=self.apply_rules
        )
        self.apply_button.pack(side="bottom", fill="x", pady=(12, 0))
        self.preview.pack(fill="both", expand=True)

    def create_overview(self):
        self.summary = tk.StringVar(
            value="Open a project to view its settings."
        )

        ttk.Label(
            self.overview,
            textvariable=self.summary,
            wraplength=900
        ).pack(anchor="w", pady=10)

        frame = ttk.Frame(self.overview)
        frame.pack(fill="both", expand=True)

        self.rules = ttk.Treeview(
            frame,
            columns=("action", "rule", "note"),
            show="headings",
            selectmode="extended"
        )

        self.rules.heading("action", text="Permission")
        self.rules.heading("rule", text="Tool / Path pattern")

        self.rules.heading("note", text="No effect because of")

        self.rules.column("action", width=110, stretch=False)
        self.rules.column("rule", width=420)
        self.rules.column("note", width=380)

        scroll = ttk.Scrollbar(frame, command=self.rules.yview)
        self.rules.configure(yscrollcommand=scroll.set)

        scroll.pack(side="right", fill="y")
        self.rules.pack(fill="both", expand=True)

        buttons = ttk.Frame(self.overview)
        buttons.pack(fill="x", pady=10)

        ttk.Button(
            buttons,
            text="Remove selected rules",
            command=self.remove_rules
        ).pack(side="left")

        ttk.Button(
            buttons,
            text="View settings JSON",
            command=self.view_json
        ).pack(side="right")

        ttk.Label(
            self.overview,
            text=(
                "Shows explicit rules in this file only. Overrides are "
                "checked against your user and project settings, but not "
                "managed or session rules."
            )
        ).pack(anchor="w")

    def open_project(self):
        folder = filedialog.askdirectory(
            title="Select Claude Code project root"
        )

        if not folder:
            return

        self.project = Path(folder).resolve()
        self.location.set(str(self.project))

        self.tree.delete(*self.tree.get_children())
        self.paths.clear()

        root = self.tree.insert(
            "",
            "end",
            text=self.project.name or str(self.project),
            open=True
        )

        self.paths[root] = self.project
        self.populate_folder(root)
        self.reload_settings()
        self.tabs.select(0)

    def populate_folder(self, parent):
        directory = self.paths[parent]

        try:
            entries = sorted(
                directory.iterdir(),
                key=lambda p: (not p.is_dir(), p.name.casefold())
            )

            for path in entries:
                linked = is_link(path)
                is_folder = path.is_dir()

                label = path.name

                if linked:
                    label += "  [Link]"
                elif is_folder:
                    label = "[+] " + label

                item = self.tree.insert(
                    parent,
                    "end",
                    text=label
                )

                self.paths[item] = path

                if is_folder and not linked:
                    self.tree.insert(item, "end", text="Loading...")

        except OSError as error:
            self.status.set(str(error))

    def expand_folder(self, event):
        item = self.tree.focus()
        children = self.tree.get_children(item)

        if (
            len(children) == 1
            and children[0] not in self.paths
        ):
            self.tree.delete(children[0])
            self.populate_folder(item)

    def reload_settings(self):
        if self.project is None:
            return

        path = (
            self.project
            / ".claude"
            / SETTINGS[self.config.get()]
        )

        self.settings_path = None
        self.data = {}
        self.original_bytes = None

        try:
            self.validate_destination(path)

            raw, data = read_settings(path)

            self.original_bytes = raw
            self.data = data
            self.settings_path = path
            self.status.set(f"Configuration: {path}")

        except (OSError, ValueError) as error:
            messagebox.showerror("Settings error", str(error))
            self.status.set("Settings unavailable. Saving disabled.")

        self.refresh_overview()
        self.update_preview()

    def validate_destination(self, path):
        for item in (path.parent, path):
            if is_link(item) or item.resolve() != item:
                raise ValueError(
                    "Linked settings destinations are not supported."
                )

    def find_conflicts(self, data):
        """Find overridden rules as if data were saved to the open file."""

        user_folder = Path.home() / ".claude"
        files = [("User", user_folder / "settings.json", user_folder)]

        if not self.global_mode:
            files += [
                (label, self.project / ".claude" / name, self.project)
                for label, name in SETTINGS.items()
            ]

        sources = []
        problems = []
        seen = set()

        for label, path, base in files:
            # The home folder can itself be opened as a project.
            if path in seen:
                continue

            seen.add(path)

            try:
                settings = (
                    data if path == self.settings_path
                    else read_settings(path)[1]
                )
                sources.append(
                    Source(label, settings.get("permissions", {}), base)
                )
            except (OSError, ValueError) as error:
                problems.append(
                    f"Could not check {label} settings: {error}"
                )

        conflicts = find_conflicts(
            sources,
            home=Path.home(),
            cwd=None if self.global_mode else self.project
        )

        return conflicts, problems

    def new_warnings(self, updated):
        """Describe rules that would stop having an effect after saving."""

        def key(conflict):
            return conflict.label, conflict.action, conflict.rule

        existing = {
            key(conflict) for conflict in self.find_conflicts(self.data)[0]
        }
        conflicts, problems = self.find_conflicts(updated)

        return [
            f"{conflict.action.upper()} {conflict.rule} "
            f"({conflict.label}) will have no effect: "
            f"{conflict.by_action.upper()} {conflict.by_rule} "
            f"({conflict.by_label}) takes precedence."
            for conflict in conflicts
            if key(conflict) not in existing
        ] + problems

    def refresh_overview(self):
        self.rules.delete(*self.rules.get_children())

        if self.settings_path is None:
            self.summary.set("No valid settings loaded.")
            return

        permissions = self.data.get("permissions", {})
        counts = []

        label = next(
            (
                label for label, name in SETTINGS.items()
                if not self.global_mode and name == self.settings_path.name
            ),
            "User"
        )

        notes = {
            (conflict.action, conflict.rule): (
                f"{conflict.by_action.title()} {conflict.by_rule} "
                f"({conflict.by_label})"
            )
            for conflict in self.find_conflicts(self.data)[0]
            if conflict.label == label
        }

        for action in RULE_TYPES:
            values = permissions.get(action, [])
            counts.append(f"{action.title()}: {len(values)}")

            for rule in values:
                self.rules.insert(
                    "",
                    "end",
                    values=(
                        action.title(),
                        rule,
                        notes.get((action, rule), "")
                    ),
                    tags=(action,)
                )

        mode = permissions.get("defaultMode", "Inherited / default")

        self.summary.set(
            f"{self.settings_path}\n\n"
            f"Configured mode: {mode}       "
            + "     |     ".join(counts)
        )

    def preset(self, read, edit):
        self.read_action.set(read)
        self.edit_action.set(edit)
        self.update_preview()

    def selected_paths(self):
        return [
            self.paths[item]
            for item in self.tree.selection()
            if item in self.paths
        ]

    def location_for(self, path):
        """Return the rule path for a file or folder, without wildcards."""

        if is_link(path) or path.resolve(strict=True) != path:
            raise ValueError(f"Linked paths are unsupported: {path}")

        relative = path.relative_to(self.project).as_posix()

        return "" if relative == "." else "/" + check_literal(relative)

    def patterns_for(self, path):
        location = self.location_for(path)

        if not path.is_dir():
            return [location]

        if self.recursive.get():
            return [location + "/**"]

        # "folder/*" also matches subfolders and everything in them,
        # so files directly inside the folder are listed one by one.
        patterns = []

        for entry in sorted(path.iterdir()):
            if is_link(entry):
                raise ValueError(f"Linked paths are unsupported: {entry}")

            if not entry.is_dir():
                patterns.append(f"{location}/{check_literal(entry.name)}")

        return patterns

    def proposed_changes(self):
        changes = []

        actions = (
            ("Read", self.read_action.get()),
            ("Edit", self.edit_action.get())
        )

        for path in self.selected_paths():
            patterns = self.patterns_for(path)
            direct_only = path.is_dir() and not self.recursive.get()

            if direct_only and not patterns and any(
                action not in ("Unchanged", "Default")
                for _, action in actions
            ):
                raise ValueError(
                    f"No files directly inside: {path}\n"
                    "Include subfolders to cover its contents."
                )

            for tool, action in actions:
                if action == "Unchanged":
                    continue

                changes.extend(
                    (action.lower(), f"{tool}({pattern})")
                    for pattern in patterns
                )

                # Earlier versions wrote this rule for a single level.
                if direct_only and action == "Default":
                    changes.append((
                        "default", f"{tool}({self.location_for(path)}/*)"
                    ))

        return changes

    def update_preview(self):
        selected = self.selected_paths()

        self.selection_text.set(
            f"{len(selected)} item(s) selected"
        )

        try:
            changes = self.proposed_changes()

            text = "\n".join(
                f"{action.upper():<9} {rule}"
                for action, rule in changes
            )

            if not text:
                text = "Select files or folders and choose permissions."

        except (ValueError, OSError) as error:
            text = str(error)

        self.preview.configure(state="normal")
        self.preview.delete("1.0", "end")
        self.preview.insert("1.0", text)
        self.preview.configure(state="disabled")

    def apply_rules(self):
        if self.settings_path is None:
            messagebox.showwarning(
                "No settings",
                "Open a valid project first."
            )
            return

        try:
            changes = self.proposed_changes()

            if not changes:
                messagebox.showinfo(
                    "Nothing to apply",
                    "Select items and choose a permission."
                )
                return

            self.confirm_save(apply_changes(self.data, changes))

        except (ValueError, OSError) as error:
            messagebox.showerror("Cannot apply rules", str(error))

    def remove_rules(self):
        if self.settings_path is None:
            return

        selected = self.rules.selection()

        if not selected:
            messagebox.showinfo(
                "No selection",
                "Select one or more rules to remove."
            )
            return

        updated = json.loads(json.dumps(self.data))
        permissions = updated["permissions"]

        for item in selected:
            action, rule, _ = self.rules.item(item, "values")
            action = action.lower()

            permissions[action] = [
                existing
                for existing in permissions[action]
                if existing != rule
            ]

        self.confirm_save(updated)

    def confirm_save(self, updated):
        if updated == self.data:
            messagebox.showinfo(
                "No changes",
                "The requested permissions are already configured."
            )
            return

        before = self.data.get("permissions", {})
        after = updated.get("permissions", {})

        lines = []

        for key in RULE_TYPES:
            old = set(before.get(key, []))
            new = set(after.get(key, []))

            for rule in sorted(old - new):
                lines.append(f"- {key.upper():<7} {rule}")

            for rule in sorted(new - old):
                lines.append(f"+ {key.upper():<7} {rule}")

        if not lines:
            messagebox.showinfo(
                "No changes",
                "No permission changes detected."
            )
            return

        dialog = tk.Toplevel(self)
        dialog.title("Review permission changes")
        dialog.geometry("800x550")
        dialog.minsize(520, 350)
        dialog.transient(self)
        dialog.grab_set()

        dialog.columnconfigure(0, weight=1)
        dialog.rowconfigure(2, weight=1)

        ttk.Label(
            dialog,
            text="Review permission changes",
            style="Heading.TLabel"
        ).grid(
            row=0,
            column=0,
            sticky="w",
            padx=15,
            pady=12
        )

        exists = self.settings_path.exists()

        destination = (
            "Updating existing configuration"
            if exists
            else "Creating new configuration"
        )

        ttk.Label(
            dialog,
            text=f"{destination}\n{self.settings_path}",
            style="Accent.TLabel",
            wraplength=730
        ).grid(
            row=1,
            column=0,
            sticky="ew",
            padx=15,
            pady=(0, 10)
        )

        box = ScrolledText(
            dialog,
            font=("Consolas", 10),
            wrap="word",
            height=10
        )

        box.grid(
            row=2,
            column=0,
            sticky="nsew",
            padx=15,
            pady=5
        )

        warnings = self.new_warnings(updated)

        for warning in warnings:
            box.insert("end", f"! {warning}\n\n", "warning")

        for line in lines:
            tag = "added" if line.startswith("+") else "removed"
            box.insert("end", line + "\n", tag)

        box.configure(state="disabled")

        controls = ttk.Frame(dialog, padding=15)

        controls.grid(
            row=3,
            column=0,
            sticky="ew"
        )

        controls.columnconfigure(0, weight=1)

        ttk.Label(
            controls,
            text=(
                f"{len(lines)} pending changes"
                + (f", {len(warnings)} warnings" if warnings else "")
            )
        ).grid(row=0, column=0, sticky="w")

        def commit():
            try:
                if self.save_settings(updated):
                    dialog.destroy()

                    messagebox.showinfo(
                        "Permissions saved",
                        f"Successfully saved permissions to:\n\n"
                        f"{self.settings_path}",
                        parent=self
                    )

            except Exception as error:
                messagebox.showerror(
                    "Save failed",
                    f"{type(error).__name__}: {error}",
                    parent=dialog
                )

        ttk.Button(
            controls,
            text="Cancel",
            command=dialog.destroy
        ).grid(row=0, column=1, padx=8)

        save_button = tk.Button(
            controls,
            text="Save changes",
            command=commit,
            background="#16803C",
            foreground="white",
            activebackground="#116530",
            activeforeground="white",
            font=("Segoe UI", 10, "bold"),
            relief="flat",
            cursor="hand2",
            padx=20,
            pady=7
        )

        save_button.grid(row=0, column=2)

        dialog.bind("<Escape>", lambda event: dialog.destroy())
        dialog.bind("<Control-s>", lambda event: commit())

        claude_theme.style_widgets(dialog, self.palette)
        dialog.focus_set()

    def save_settings(self, updated):
        """Create or update the Claude configuration safely."""

        path = self.settings_path
        temporary = None

        if path is None:
            messagebox.showerror(
                "Save failed",
                "No configuration destination selected."
            )
            return False

        try:
            self.validate_destination(path)

            # Detect external changes before overwriting.
            current = path.read_bytes() if path.exists() else None

            if current != self.original_bytes:
                raise ValueError(
                    "The configuration was modified externally.\n"
                    "Reload settings before saving."
                )

            # Create the .claude directory if necessary.
            path.parent.mkdir(parents=True, exist_ok=True)

            # Back up existing settings.
            if path.exists():
                back_up(path)

            # Write a temporary configuration file.
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=path.parent,
                delete=False
            ) as file:

                temporary = Path(file.name)

                json.dump(
                    updated,
                    file,
                    indent=2,
                    ensure_ascii=False
                )

                file.write("\n")
                file.flush()
                os.fsync(file.fileno())

            # Atomically replace or create settings.json.
            os.replace(temporary, path)
            temporary = None

            # Verify that the saved configuration is correct.
            saved = json.loads(
                path.read_text(encoding="utf-8")
            )

            if saved != updated:
                raise ValueError(
                    "Saved configuration verification failed."
                )

            self.reload_settings()

            self.status.set(
                f"Successfully saved: {path}"
            )

            return True

        except Exception as error:
            messagebox.showerror(
                "Save failed",
                f"{type(error).__name__}: {error}\n\n"
                f"Destination:\n{path}"
            )
            return False

        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    def view_json(self):
        if self.settings_path is None:
            messagebox.showinfo(
                "No settings",
                "Open a project first."
            )
            return

        window = tk.Toplevel(self)
        window.title("Current Claude settings")
        window.geometry("750x600")

        text = ScrolledText(
            window,
            font=("Consolas", 10),
            wrap="none"
        )
        text.pack(fill="both", expand=True, padx=10, pady=10)

        text.insert(
            "1.0",
            json.dumps(self.data, indent=2, ensure_ascii=False)
        )
        text.configure(state="disabled")
        claude_theme.style_widgets(window, self.palette)
