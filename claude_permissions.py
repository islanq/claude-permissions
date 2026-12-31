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
    BLOCK_READS,
    OTHER,
    RULE_TYPES,
    Source,
    absolute_location,
    apply_changes,
    blocked_needs,
    blocks_reads,
    check_literal,
    describe_rule,
    diff_rules,
    find_conflicts,
    folder_access,
    parse_manual_path,
    recommended_access,
    remove_rules,
    user_folder,
)
from claude_theme import ScrolledText
from claude_views import (
    FolderSummary,
    ManualEntryDialog,
    ReviewDialog,
    RuleRow,
    RulesView,
)


ACTIONS = ("Unchanged", "Default", "Allow", "Ask", "Deny")

# Backups kept for each settings file.
BACKUP_LIMIT = 10

SETTINGS = {
    "Personal": "settings.local.json",
    "Shared": "settings.json",
}

HELP_TEXT = """
CLAUDE CODE PERMISSIONS

USING THE EXPLORER

Select a row
    Shows which rules decide access to that item.

Check a row
    Includes it when you apply permissions. Space
    checks or unchecks the selected rows.

Add path...
    Adds a drive, folder or file that is not connected
    or not listed. Entries last until you close the
    app; rules you save from them are permanent.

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

Global, shared and personal rules are combined, and
this order applies across all of them. A personal
allow cannot override a global or shared deny.

When you save, rules that would have no effect are
listed with ways to correct them.

CLAUDE'S OWN FOLDER

Claude reads skills, memory, plans and saved results
from .claude in your user folder. Denying the whole
drive or home folder blocks them, and an allow rule
cannot make an exception.

Permissions > Apply recommended Claude access...
    Replaces such rules in the global settings with
    one setting that limits file reads to the project
    and the files Claude Code needs. You can review
    the changes before saving, and remove the setting
    later under Current permissions.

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
    Intended for project-wide settings. Its allow rules
    apply only after you trust the workspace in Claude
    Code. Its ask and deny rules always apply.

Global
    .claude/settings.json in your user folder, or in
    CLAUDE_CONFIG_DIR if that is set. Applies to every
    project.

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
        user_folder()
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
        self.minsize(*claude_theme.MINIMUM_SIZE)

        self.project = None
        self.settings_path = None
        self.original_bytes = None
        self.data = {}
        self.paths = {}

        # Tree rows whose checkbox is on.
        self.checked = set()

        # Typed paths, as {path: is_folder}. They may not exist right now.
        self.manual = {}
        self.manual_root = None

        # Denials the user chose to keep despite the access warning.
        self.kept_rules = set()

        self.location = tk.StringVar(
            value="Select a project directory to begin."
        )
        self.config = tk.StringVar(value="Personal")
        self.read_action = tk.StringVar(value="Unchanged")
        self.edit_action = tk.StringVar(value="Unchanged")
        self.recursive = tk.BooleanVar(value=True)
        self.status = tk.StringVar(value="Ready")
        self.selection_text = tk.StringVar(value="Nothing selected")

        preferences = claude_theme.load_preferences()
        self.theme = tk.StringVar(value=preferences["theme"])
        self.rule_colors = tk.StringVar(value=preferences["rule_colors"])

        self.create_menu()
        self.create_layout()
        self.apply_theme()

    def set_theme(self, theme):
        self.theme.set(theme)
        self.apply_theme()
        self.remember("theme", theme)

    def set_rule_colors(self, choice):
        self.rule_colors.set(choice)
        self.apply_rule_colors()
        self.remember("rule_colors", choice)

    def remember(self, name, value):
        try:
            claude_theme.save_preference(name, value)
        except OSError as error:
            self.status.set(f"Could not remember this choice: {error}")

    def apply_rule_colors(self):
        self.rules.set_markers(
            claude_theme.marker_images(self, self.palette)
            if self.rule_colors.get() == "Markers" else None
        )

    def apply_theme(self):
        self.palette = claude_theme.palette_for(self.theme.get())
        claude_theme.apply_theme(self, self.palette)
        self.check_images = claude_theme.checkbox_images(self, self.palette)

        for item in self.paths:
            self.show_checkbox(item)

        self.apply_rule_colors()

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

        permissions = self.permissions_menu = self.add_menu(
            bar, "Permissions"
        )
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
        permissions.add_separator()
        permissions.add_command(
            label="Apply recommended Claude access...",
            command=self.apply_recommended_access
        )

        view = self.add_menu(bar, "View")

        for theme in claude_theme.THEMES:
            view.add_radiobutton(
                label="Match system" if theme == "System" else theme,
                variable=self.theme,
                value=theme,
                command=lambda choice=theme: self.set_theme(choice)
            )

        view.add_separator()

        for label, choice in (
            ("Color whole rule rows", "Rows"),
            ("Color rule markers only", "Markers")
        ):
            view.add_radiobutton(
                label=label,
                variable=self.rule_colors,
                value=choice,
                command=lambda choice=choice: self.set_rule_colors(choice)
            )

        self.bind("<Control-o>", lambda event: self.open_project())
        self.bind("<Control-f>", lambda event: self.search_rules())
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
            font=(claude_theme.MONO_FONT, 11),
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
            text="Files and folders",
            style="Heading.TLabel"
        ).pack(anchor="w")

        ttk.Label(
            left,
            text="Select a row to see its permissions. Check rows to change.",
            style="Muted.TLabel"
        ).pack(anchor="w", pady=(2, 8))

        self.tree_controls = ttk.Frame(left)
        self.tree_controls.pack(side="bottom", fill="x", pady=(8, 0))
        claude_theme.keep_controls_visible(split, self.tree_controls, 5)

        ttk.Button(
            self.tree_controls,
            text="Add path...",
            command=self.open_manual_dialog
        ).pack(side="left")

        self.remove_manual_button = ttk.Button(
            self.tree_controls,
            text="Remove added path",
            command=self.remove_manual_path,
            state="disabled"
        )
        self.remove_manual_button.pack(side="left", padx=5)

        ttk.Button(
            self.tree_controls,
            text="Uncheck all",
            command=self.clear_checked
        ).pack(side="right")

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
        self.tree.bind("<<TreeviewSelect>>", self.update_folder_summary)
        self.tree.bind("<Button-1>", self.click_tree)
        self.tree.bind("<space>", self.toggle_highlighted)

        # Packed first so a small window never hides it.
        self.apply_button = ttk.Button(
            right,
            text="Review and apply permissions",
            command=self.apply_rules
        )
        self.apply_button.pack(side="bottom", fill="x", pady=(12, 0))

        self.folder_summary = FolderSummary(right, self.show_related_rules)
        self.folder_summary.pack(fill="x")

        ttk.Frame(right, height=1, style="Line.TFrame").pack(
            fill="x", pady=12
        )

        ttk.Label(
            right,
            text="Change permissions",
            style="Heading.TLabel"
        ).pack(anchor="w")

        ttk.Label(
            right,
            textvariable=self.selection_text,
            wraplength=430
        ).pack(anchor="w", pady=(4, 0))

        choices = ttk.Frame(right)
        choices.pack(fill="x")
        choices.columnconfigure((0, 1), weight=1, uniform="choice")

        for column, (title, variable) in enumerate((
            ("Read / Search", self.read_action),
            ("Edit / Create / Write", self.edit_action)
        )):
            field = ttk.Frame(choices)
            field.grid(
                row=0,
                column=column,
                sticky="ew",
                padx=(0, 6) if column == 0 else (6, 0)
            )

            ttk.Label(field, text=title).pack(anchor="w", pady=(8, 3))

            box = ttk.Combobox(
                field,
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
        ).pack(anchor="w", pady=10)

        self.presets = ttk.LabelFrame(
            right,
            text="Quick presets",
            padding=8
        )
        self.presets.pack(fill="x", pady=(0, 12))

        for name, read, edit in (
            ("Block all", "Deny", "Deny"),
            ("Read only", "Unchanged", "Deny"),
            ("Ask first", "Ask", "Ask"),
            ("Reset", "Default", "Default")
        ):
            ttk.Button(
                self.presets,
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
            font=(claude_theme.MONO_FONT, 10),
            height=5,
            wrap="word",
            state="disabled"
        )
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

        # Packed from the bottom up so the list gives way first.
        ttk.Label(
            self.overview,
            text=(
                "Shows explicit rules in this file only. Overrides are "
                "checked against global, shared and personal settings, but not "
                "managed or session rules."
            ),
            style="Muted.TLabel"
        ).pack(side="bottom", anchor="w")

        buttons = ttk.Frame(self.overview)
        buttons.pack(side="bottom", fill="x", pady=10)

        ttk.Button(
            buttons,
            text="Remove selected rules",
            command=self.remove_rules
        ).pack(side="left")

        self.unused_button = ttk.Button(
            buttons,
            text="Remove rules with no effect",
            command=self.remove_unused_rules,
            state="disabled"
        )
        self.unused_button.pack(side="left", padx=5)

        ttk.Button(
            buttons,
            text="View settings JSON",
            command=self.view_json
        ).pack(side="right")

        self.rules = RulesView(self.overview, self.group_title)
        self.rules.pack(fill="both", expand=True)

    def open_project(self):
        folder = filedialog.askdirectory(
            title="Select Claude Code project root"
        )

        if not folder:
            return

        self.project = Path(folder).resolve()
        self.location.set(str(self.project))

        self.show_project()
        self.reload_settings()
        self.tabs.select(0)

    def reset_tree(self):
        """Empty the tree, keeping added paths but not their checks."""

        self.tree.delete(*self.tree.get_children())
        self.paths.clear()
        self.checked.clear()
        self.manual_root = None

        for path in self.manual:
            self.insert_manual(path)

    def show_project(self):
        self.reset_tree()

        root = self.insert_path(
            "",
            self.project,
            self.project.name or str(self.project),
            index=0,
            open=True
        )
        self.populate_folder(root)

    def insert_path(self, parent, path, label, index="end", **options):
        item = self.tree.insert(parent, index, text=label, **options)
        self.paths[item] = path
        self.show_checkbox(item)
        return item

    def show_checkbox(self, item):
        self.tree.item(item, image=self.check_images[item in self.checked])

    def set_checked(self, item, checked):
        if checked:
            self.checked.add(item)
        else:
            self.checked.discard(item)

        self.show_checkbox(item)
        self.update_preview()

    def click_tree(self, event):
        item = self.tree.identify_row(event.y)
        element = self.tree.identify_element(event.x, event.y)

        if item not in self.paths or "image" not in element:
            return None

        self.tree.focus_set()
        self.tree.focus(item)
        self.tree.selection_set(item)
        self.set_checked(item, item not in self.checked)

        return "break"

    def toggle_highlighted(self, event=None):
        """Check the highlighted rows, or uncheck them if all are checked."""

        items = [i for i in self.tree.selection() if i in self.paths]
        checked = not all(item in self.checked for item in items)

        for item in items:
            self.set_checked(item, checked)

        return "break"

    def clear_checked(self):
        for item in list(self.checked):
            self.set_checked(item, False)

    def open_manual_dialog(self):
        dialog = ManualEntryDialog(self, self.add_manual_path)
        claude_theme.style_widgets(dialog, self.palette)

    def add_manual_path(self, text, folder=True):
        """Add a typed path to the tree and check it."""

        path = Path(parse_manual_path(text))
        known = path in self.manual
        self.manual[path] = folder

        if known:
            item = next(
                item for item in self.tree.get_children(self.manual_root)
                if self.paths[item] == path
            )
        else:
            item = self.insert_manual(path)

        self.set_checked(item, True)
        self.tree.see(item)
        self.tree.focus(item)
        self.tree.selection_set(item)

    def insert_manual(self, path):
        if self.manual_root is None:
            self.manual_root = self.tree.insert(
                "", "end", text="Added paths", open=True
            )

        return self.insert_path(self.manual_root, path, str(path))

    def is_manual_item(self, item):
        return (
            item in self.paths
            and self.tree.parent(item) == self.manual_root
        )

    def remove_manual_path(self):
        item = self.tree.focus()

        if not self.is_manual_item(item):
            return

        del self.manual[self.paths.pop(item)]
        self.checked.discard(item)
        self.tree.delete(item)

        if not self.manual:
            self.tree.delete(self.manual_root)
            self.manual_root = None

        self.update_folder_summary()
        self.update_preview()

    def is_folder(self, path):
        # A disconnected drive cannot be inspected, but is still a folder.
        if path == Path(path.anchor):
            return True

        return self.manual[path] if path in self.manual else path.is_dir()

    def update_folder_summary(self, event=None):
        item = self.tree.focus()
        path = self.paths.get(item)

        self.remove_manual_button.state(
            ["!disabled" if self.is_manual_item(item) else "disabled"]
        )

        if path is None or self.settings_path is None:
            self.folder_summary.clear()
            return

        sources, problems = self.load_sources(self.data)

        access = folder_access(
            sources,
            Path.home(),
            None if self.global_mode else self.project,
            path,
            self.is_folder(path)
        )

        # Every path is inside the project unless it was added by hand.
        outside = self.global_mode or not path.is_relative_to(self.project)

        if outside and any(
            source.permissions.get(BLOCK_READS) is True for source in sources
        ):
            problems.append(
                "Claude's file tools cannot read outside the project, even "
                "with an allow rule."
            )

        self.folder_summary.show(
            path,
            access,
            Path.home(),
            self.active_label(),
            problems
        )

    def show_related_rules(self, path, rules):
        self.rules.show_only(rules, str(path))
        self.tabs.select(1)

    def search_rules(self):
        self.tabs.select(1)
        self.rules.focus_search()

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

                item = self.insert_path(parent, path, label)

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

    def settings_file(self):
        """Return the settings file for the current scope."""

        if self.global_mode:
            return user_folder() / "settings.json"

        return self.project / ".claude" / SETTINGS[self.config.get()]

    def reload_settings(self):
        if self.project is None:
            return

        path = self.settings_file()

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
        self.update_folder_summary()
        self.update_preview()

    def validate_destination(self, path):
        for item in (path.parent, path):
            if is_link(item) or item.resolve() != item:
                raise ValueError(
                    "Linked settings destinations are not supported."
                )

    def load_sources(self, data):
        """Load every settings file, using data for the open one.

        Returns the sources and a message for each unreadable file.
        """

        files = [("Global", user_folder() / "settings.json", user_folder())]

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

        return sources, problems

    def active_label(self):
        """Name the open settings file as load_sources labels it."""

        if self.settings_path == user_folder() / "settings.json":
            return "Global"

        return self.config.get()

    def find_conflicts(self, data):
        """Find overridden rules as if data were saved to the open file."""

        sources, problems = self.load_sources(data)

        conflicts = find_conflicts(
            sources,
            home=Path.home(),
            cwd=None if self.global_mode else self.project
        )

        return conflicts, problems

    def new_conflicts(self, updated):
        """Return conflicts that saving would create, and any problems."""

        def key(conflict):
            return conflict.label, conflict.action, conflict.rule

        existing = {
            key(conflict) for conflict in self.find_conflicts(self.data)[0]
        }
        conflicts, problems = self.find_conflicts(updated)

        return [c for c in conflicts if key(c) not in existing], problems

    def blocked_needs(self, data):
        """List denials in the open file that block Claude's own files."""

        return [
            blocked
            for source in self.load_sources(data)[0]
            if source.label == self.active_label()
            for blocked in blocked_needs(
                source,
                Path.home(),
                None if self.global_mode else self.project,
                user_folder()
            )
        ]

    def new_blocked_needs(self, data):
        """Leave out rules that the user already chose to keep."""

        return [
            (rule, needs) for rule, needs in self.blocked_needs(data)
            if rule not in self.kept_rules
        ]

    def recommend_access(self, data, blocking):
        return recommended_access(data, blocking, Path.home(), user_folder())

    def apply_recommended_access(self):
        """Offer the recommended access for the global settings."""

        if not self.global_mode:
            self.load_system()

        if self.settings_path is None:
            return

        try:
            updated = self.recommend_access(
                self.data,
                [rule for rule, _ in self.blocked_needs(self.data)]
            )
        except ValueError as error:
            messagebox.showerror("Cannot apply access", str(error))
            return

        self.confirm_save(updated)

    def describe(self, label, rule):
        """Describe a rule from the settings file with this label."""

        base = user_folder() if label == "Global" else self.project
        return describe_rule(rule, base, Path.home())

    def refresh_overview(self):
        if self.settings_path is None:
            self.rules.set_rows([])
            self.unused_button.state(["disabled"])
            self.summary.set("No valid settings loaded.")
            return

        permissions = self.data.get("permissions", {})
        label = self.active_label()

        notes = {
            (conflict.action, conflict.rule): (
                f"{conflict.by_action.title()} {conflict.by_rule} "
                f"({conflict.by_label})"
            )
            for conflict in self.find_conflicts(self.data)[0]
            if conflict.label == label
        }

        rows = [
            RuleRow(
                action,
                rule,
                notes.get((action, rule), ""),
                *self.describe(label, rule)
            )
            for action in RULE_TYPES
            for rule in permissions.get(action, [])
        ]

        if blocks_reads(self.data):
            rows.append(RuleRow(
                "setting", BLOCK_READS, "", "Read", OTHER,
                "Blocked outside the project"
            ))

        self.rules.set_rows(rows)
        self.unused_button.state(["!disabled" if notes else "disabled"])

        counts = [
            f"{action.title()}: {len(permissions.get(action, []))}"
            for action in RULE_TYPES
        ]

        mode = permissions.get("defaultMode", "Inherited / default")

        self.summary.set(
            f"{self.settings_path}\n"
            f"Configured mode: {mode}       "
            + "     |     ".join(counts)
            + self.blocked_summary()
        )

    def blocked_summary(self):
        blocked = {
            name for _, needs in self.blocked_needs(self.data)
            for name in needs
        }

        if not blocked:
            return ""

        return (
            f"\nThese rules stop Claude from using its "
            f"{', '.join(sorted(blocked))}. See Permissions > Apply "
            "recommended Claude access."
        )

    def group_title(self, group):
        return group

    def preset(self, read, edit):
        self.read_action.set(read)
        self.edit_action.set(edit)
        self.update_preview()

    def selected_paths(self):
        """Return the checked paths in tree order, without duplicates."""

        return list(dict.fromkeys(
            path for item, path in self.paths.items()
            if item in self.checked
        ))

    def location_for(self, path):
        """Return the rule path for a file or folder, without wildcards."""

        # In the global file, /path would mean a path in the user folder.
        # That file is also the shared one if the project is the home folder.
        if path in self.manual or self.active_label() == "Global":
            return absolute_location(path)

        if is_link(path) or path.resolve(strict=True) != path:
            raise ValueError(f"Linked paths are unsupported: {path}")

        relative = path.relative_to(self.project).as_posix()

        return "" if relative == "." else "/" + check_literal(relative)

    def patterns_for(self, path):
        location = self.location_for(path)

        if not self.is_folder(path):
            return [location]

        if self.recursive.get():
            return [location + "/**"]

        # "folder/*" also matches subfolders and everything in them,
        # so files directly inside the folder are listed one by one.
        patterns = []

        try:
            entries = sorted(path.iterdir())
        except OSError:
            raise ValueError(
                f"{path} is not available, so its files cannot be listed.\n"
                "Include subfolders to cover the whole folder."
            ) from None

        for entry in entries:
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
            direct_only = (
                self.is_folder(path) and not self.recursive.get()
            )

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

                # Earlier versions wrote drives that could not be opened
                # as Read(//y), without a wildcard.
                bare_drive = f"{tool}({self.location_for(path)})"

                if path == Path(path.anchor) and self.has_rule(bare_drive):
                    changes.append(("default", bare_drive))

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

    def has_rule(self, rule):
        permissions = self.data.get("permissions", {})
        return any(rule in permissions.get(key, []) for key in RULE_TYPES)

    def update_preview(self):
        selected = self.selected_paths()

        if not selected:
            self.selection_text.set("Nothing checked")
        elif len(selected) == 1:
            self.selection_text.set(f"Applies to {selected[0]}")
        else:
            self.selection_text.set(
                f"Applies to {len(selected)} checked items"
            )

        try:
            changes = self.proposed_changes()

            text = "\n".join(
                f"{action.upper():<9} {rule}"
                for action, rule in changes
            )

            if not text:
                text = "Check files or folders, then choose permissions."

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
                    "Check items and choose a permission."
                )
                return

            self.confirm_save(apply_changes(self.data, changes))

        except (ValueError, OSError) as error:
            messagebox.showerror("Cannot apply rules", str(error))

    def remove_unused_rules(self):
        label = self.active_label()

        self.confirm_save(remove_rules(self.data, {
            (conflict.action, conflict.rule)
            for conflict in self.find_conflicts(self.data)[0]
            if conflict.label == label
        }))

    def remove_rules(self):
        if self.settings_path is None:
            return

        selected = self.rules.selected_rows()

        if not selected:
            messagebox.showinfo(
                "No selection",
                "Select one or more rules or drives to remove."
            )
            return

        self.confirm_save(remove_rules(
            self.data, {(row.action, row.rule) for row in selected}
        ))

    def confirm_save(self, updated):
        if updated == self.data:
            messagebox.showinfo(
                "No changes",
                "The requested permissions are already configured."
            )
            return

        if not diff_rules(self.data, updated):
            messagebox.showinfo(
                "No changes",
                "No permission changes detected."
            )
            return

        self.review = ReviewDialog(
            self,
            before=self.data,
            updated=updated,
            path=self.settings_path,
            label=self.active_label(),
            find_conflicts=self.new_conflicts,
            find_blocked=self.new_blocked_needs,
            recommend=self.recommend_access,
            describe=self.describe,
            on_keep=self.kept_rules.update,
            on_save=self.save_reviewed
        )
        claude_theme.style_widgets(self.review, self.palette)

    def save_reviewed(self, updated):
        saved = self.save_settings(updated)

        if saved:
            messagebox.showinfo(
                "Permissions saved",
                f"Successfully saved permissions to:\n\n"
                f"{self.settings_path}",
                parent=self
            )

        return saved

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
            font=(claude_theme.MONO_FONT, 10),
            wrap="none"
        )
        text.pack(fill="both", expand=True, padx=10, pady=10)

        text.insert(
            "1.0",
            json.dumps(self.data, indent=2, ensure_ascii=False)
        )
        text.configure(state="disabled")
        claude_theme.style_widgets(window, self.palette)
