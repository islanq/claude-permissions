import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import tkinter as tk
import webbrowser

from collections import namedtuple
from datetime import datetime
from pathlib import Path
from tkinter import ttk, filedialog, messagebox

import claude_theme

from claude_commands import CommandsDialog
from claude_dialogs import (
    GeneralSettingsDialog, HelpView, HelpWindow, LinksDialog, RecipesDialog,
    RestartDialog, short_time
)
from claude_export import (
    build_summary, previous_state, read_summary, snapshot
)
from claude_help import DOCS_MENU, TOPICS
from claude_import import check_locations, merge_import, read_import
from claude_links import LinkCheck, real_place
from claude_menus import MenuBar
from claude_permission_map import DECISIONS, MapRow, PermissionMap, decision_for
from claude_picker import PathPicker
from claude_patterns import has_wildcard, read_path
from claude_recipes import BROKER
from claude_rules import (
    BLOCK_READS,
    DIRECTORIES,
    RULE_TYPES,
    Source,
    absolute_location,
    apply_changes,
    below_root,
    blocked_needs,
    check_literal,
    describe_rule,
    diff_rules,
    find_conflicts,
    folder_access,
    general_settings,
    is_setting,
    list_changes,
    parse_manual_path,
    RECORD_RULES,
    needs_restart,
    protect_records,
    recommended_access,
    records_protected,
    remove_rules,
    user_folder,
)
from claude_running import (
    IN_USE, LIKELY, NEEDS_RESTART, NOT_RUNNING, NOT_SAVED, check_saves,
    is_desktop, last_change, record_save, restart_desktop, running_claude,
    started_by
)
from claude_settings import (
    ACCESS, CHOICES, RECORD_REASONS, access_text, describe_setting,
    permission_name
)
from claude_status import Statuses
from claude_theme import ScrolledText
from claude_views import (
    FolderSummary,
    ManualEntryDialog,
    PresetButtons,
    ReviewDialog,
    RuleRow,
    RulesView,
    count_of,
    fit_clicked_column,
    rule_text,
    shorten
)
from claude_waterfall import Branch, PermissionsWaterfall


# Backups kept for each settings file.
BACKUP_LIMIT = 10

TreePlace = namedtuple("TreePlace", "folder linked target tags")
BACKUP_TIME = "%Y%m%d-%H%M%S-%f"

SETTINGS = {
    "Personal": "settings.local.json",
    "Shared": "settings.json",
}


WINDOWS = os.name == "nt"

RECORDS_INTRO = (
    "Claude will ask before it runs commands that show Windows event logs, "
    "crash dumps or reliability history. This applies in all your projects. "
    "A script, or a command written another way, can still get past these "
    "rules."
)

# Whether Claude uses the settings: in short with a style, for the top of the
# window, and as a sentence.
APPLIED = {
    NOT_SAVED: ("No settings yet", "Muted"),
    NOT_RUNNING: ("Applies when Claude starts", "Muted"),
    IN_USE: ("Settings applied", "Allow"),
    LIKELY: ("Probably applied", "Ask"),
    NEEDS_RESTART: ("Restart needed", "Deny"),
}
USAGE = {
    NOT_SAVED: "",
    NOT_RUNNING: "Claude is not running. Changes apply when it starts.",
    IN_USE: "In use: Claude started after your last change.",
    LIKELY: "Claude started before your last change.",
    NEEDS_RESTART: "Not fully in use until you restart Claude.",
}

# How often to look for a restart, in milliseconds.
CHECK_USAGE_EVERY = 10_000

# Who the settings in each scope are for.
REACH = {
    "Global": "Applies to you, in all your projects",
    "Personal": "Applies only to you, in this project",
    "Shared": "Applies to everyone who works on this project",
}


def show_in_folder(path):
    """Open the file manager, with a file selected where that works."""

    if os.name == "nt":
        # Explorer reads its own command line, so quote only the path.
        option = "" if path.is_dir() else "/select,"
        subprocess.Popen(f'explorer {option}"{path}"')
    else:
        folder = path if path.is_dir() else path.parent
        subprocess.Popen(["xdg-open", str(folder)])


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


def backup_folder(path):
    """Return where the copies of a settings file are."""

    # The hash separates projects that share a folder name.
    project = path.parent.parent
    digest = hashlib.sha256(str(path).encode("utf-8")).hexdigest()[:10]

    return (
        user_folder()
        / "permission-manager-backups"
        / f"{project.name or 'root'}-{digest}"
    )


def back_up(path):
    """Copy settings outside the project and keep only recent copies."""

    folder = backup_folder(path)
    folder.mkdir(parents=True, exist_ok=True)

    timestamp = datetime.now().strftime(BACKUP_TIME)
    shutil.copy2(path, folder / f"{path.name}.{timestamp}.bak")

    for old in sorted(folder.glob("*.bak"))[:-BACKUP_LIMIT]:
        old.unlink()


def last_backup(path):
    """Return the newest copy of a settings file as (time, copy), or None."""

    for copy in sorted(backup_folder(path).glob("*.bak"), reverse=True):
        try:
            return datetime.strptime(copy.suffixes[-2][1:], BACKUP_TIME), copy
        except (IndexError, ValueError):
            continue

    return None


def timestamp_text(time):
    return time.astimezone().isoformat(timespec="seconds")


def preview_text(changes):
    """List (action, rule) changes under the names of the choices."""

    names = {action: name for name, action in CHOICES.items()}
    return "\n".join(
        f"{names[action]:<10} {rule}" for action, rule in changes
    )


class PermissionManager(tk.Tk):

    # True when editing the user-level settings.
    global_mode = False

    def __init__(self):
        super().__init__()

        self.title("Claude Permission Manager")
        self.geometry("1100x720")
        self.minsize(*claude_theme.minimum_size(self))
        self.window_icons = claude_theme.set_window_icon(self)

        self.project = None
        self.rule_links = None      # The check for links shown below rules.
        self.settings_path = None
        self.original_bytes = None
        self.data = {}
        self.paths = {}

        self.places = {}
        self.folder_listings = {}
        self.path_statuses = {}
        self.statuses = None
        self.status_sources = []
        self.status_problems = []
        self.permission_map = None
        self.waterfall = None
        self.map_location = ""
        self.map_focus = ""
        self.browsed_places_item = ""
        self.waterfall_root = ""
        self.waterfall_focus = ""
        self.project_item = ""

        # Tree rows whose checkbox is on.
        self.checked = set()

        # Typed paths, as {path: is_folder}. They may not exist right now.
        self.manual = {}
        self.manual_root = None

        # Denials the user chose to keep despite the access warning.
        self.kept_rules = set()

        # The permissions of each settings file when it was first opened.
        self.first_seen = {}
        self.started = datetime.now()

        # Shown large in the header: where the user is working.
        self.context = tk.StringVar(value="No project open")
        self.context_details = tk.StringVar(
            value="Open a project folder to begin."
        )
        self.config = tk.StringVar(value="Personal")
        self.read_action = tk.StringVar(value="No change")
        self.edit_action = tk.StringVar(value="No change")
        self.recursive = tk.BooleanVar(value=True)
        self.status = tk.StringVar(value="Ready")
        self.selection_text = tk.StringVar(value="Nothing selected")

        preferences = claude_theme.load_preferences()
        self.theme = tk.StringVar(value=preferences["theme"])
        self.rule_colors = tk.StringVar(value=preferences["rule_colors"])
        self.show_records_notice = preferences["records_notice"] == "Show"
        self.restart_reminder = tk.StringVar(
            value=preferences["restart_reminder"]
        )
        self.usage = tk.StringVar()

        self.create_menu()
        self.create_layout()
        self.apply_theme()
        self.watch_usage()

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
        bar = self.menu_bar = MenuBar(self)
        bar.pack(fill="x")

        file_menu = bar.add("File")
        file_menu.add_command(
            label="Open project...",
            command=self.open_project
        )
        file_menu.add_command(
            label="Reload settings",
            command=self.reload_settings
        )
        file_menu.add_command(
            label="Open settings folder",
            command=self.open_settings_location
        )
        file_menu.add_separator()
        file_menu.add_command(
            label="Choose files...",
            command=self.choose_files
        )
        file_menu.add_command(
            label="Import project permissions...",
            command=self.import_permissions
        )
        file_menu.add_command(
            label="Export permissions summary...",
            command=self.export_permissions
        )
        file_menu.add_separator()
        file_menu.add_command(label="Exit", command=self.destroy)

        permissions = self.permissions_menu = bar.add("Permissions")
        permissions.add_command(
            label="Current permissions",
            command=lambda: self.tabs.select(1)
        )
        permissions.add_command(
            label="View settings JSON",
            command=self.view_json
        )
        permissions.add_command(
            label="Check links and junctions...",
            command=self.check_links
        )
        permissions.add_separator()
        permissions.add_command(
            label="Common patterns...",
            command=self.open_recipes
        )
        permissions.add_command(
            label="Commands...",
            command=self.open_commands
        )
        permissions.add_command(
            label="Apply recommended Claude access...",
            command=self.apply_recommended_access
        )

        if WINDOWS:
            permissions.add_command(
                label="Ask before private Windows records...",
                command=self.protect_records
            )

        settings = bar.add("Settings")
        settings.add_command(
            label="General Claude settings...",
            command=self.open_general_settings
        )
        settings.add_checkbutton(
            label="Remind me to restart Claude",
            variable=self.restart_reminder, onvalue="On", offvalue="Off",
            command=lambda: self.set_restart_reminder(
                self.restart_reminder.get()
            )
        )
        settings.add_command(
            label="About these settings",
            command=lambda: self.open_help("General Claude settings")
        )
        settings.add_separator()

        for label, url in DOCS_MENU[-2:]:
            settings.add_command(
                label=label, command=lambda url=url: webbrowser.open(url)
            )

        view = bar.add("View")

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

        help_menu = bar.add("Help")

        for topic in TOPICS:
            help_menu.add_command(
                label=topic.title,
                command=lambda title=topic.title: self.open_help(title)
            )

        help_menu.add_separator()

        for label, url in DOCS_MENU:
            help_menu.add_command(
                label=label, command=lambda url=url: webbrowser.open(url)
            )

        # Also reaches the dialogs, which block the menus while open.
        self.bind_all("<F1>", lambda event: self.open_help())

        # In every list of the app.
        self.bind_class("Treeview", "<Double-1>", fit_clicked_column, add="+")

        self.bind("<Control-o>", lambda event: self.open_project())
        self.bind("<Control-f>", lambda event: self.search_rules())
        self.bind("<F5>", lambda event: self.reload_settings())

    def create_layout(self):
        header = ttk.Frame(self, padding=15)
        header.pack(fill="x")

        # Two rows, so that a long project name leaves the second one alone.
        # The right side is packed first, so it is never cut off.
        title = ttk.Frame(header)
        title.pack(fill="x")
        details = ttk.Frame(header)
        details.pack(fill="x")

        self.context_labels = [
            ttk.Label(
                title, textvariable=self.context, style="Context.TLabel"
            ),
            ttk.Label(
                details, textvariable=self.context_details,
                style="Muted.TLabel"
            )
        ]

        for label in self.context_labels:
            label.pack(side="right")

        self.title_label = ttk.Label(
            title,
            text="Claude Permission Manager",
            style="Title.TLabel"
        )
        self.title_label.pack(side="left", anchor="n")
        self.create_applied(details)

        toolbar = ttk.Frame(header)
        toolbar.pack(fill="x", pady=(12, 0))
        self.create_toolbar(toolbar)
        self.create_records_notice(toolbar)

        # Packed before the tabs so a small window never hides it.
        self.status_bar = ttk.Frame(self, padding=(15, 7))
        self.status_bar.pack(side="bottom", fill="x")

        ttk.Label(self.status_bar, textvariable=self.status).pack(side="left")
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
        self.map_tab = ttk.Frame(self.tabs, padding=10)
        self.waterfall_tab = ttk.Frame(self.tabs, padding=10)
        self.help_tab = ttk.Frame(self.tabs, padding=10)

        self.tabs.add(self.editor, text="  File explorer  ")
        self.tabs.add(self.overview, text="  Current permissions  ")
        self.tabs.add(self.map_tab, text="  Permission map  ")
        self.tabs.add(self.waterfall_tab, text="  Waterfall  ")
        self.tabs.add(self.help_tab, text="  Help  ")
        self.tabs.bind("<<NotebookTabChanged>>", self.open_permission_map, add="+")
        self.tabs.bind("<<NotebookTabChanged>>", self.open_waterfall_tab, add="+")

        self.create_editor()
        self.create_overview()

        HelpView(self.help_tab).pack(fill="both", expand=True)

    # Whether Claude uses the saved settings

    def create_applied(self, parent):
        """Make the line that says whether Claude uses the settings."""

        row = ttk.Frame(parent)
        row.pack(side="left")

        self.applied_label = ttk.Label(row)
        self.applied_label.pack(side="left")
        self.times_label = ttk.Label(row, style="Muted.TLabel")
        self.times_label.pack(side="left", padx=(8, 0))
        self.restart_button = ttk.Button(
            row, text="Restart...", style="Link.TButton",
            command=self.remind_restart
        )

    def show_applied(self, saves):
        text, style = APPLIED[self.usage_result]
        self.applied_label.configure(
            text=text if self.project else "", style=f"{style}Status.TLabel"
        )
        times = []

        if saves:
            newest = max(save.time for save in saves)
            times.append(f"Changed {short_time(newest)}")

        if self.programs:
            # The one that has been running longest decides.
            oldest = min(program.started for program in self.programs)
            times.append(f"Claude started {short_time(oldest)}")

        self.times_label.configure(text="   •   ".join(times))

    def saves(self):
        """List when each settings file that applies here last changed."""

        found = (
            last_change(path, backup_folder(path))
            for _, path, _ in self.settings_files()
        )
        return [save for save in found if save]

    def update_usage(self):
        """Compare the last change with the start of running Claude programs.

        Returns whether to remind the user of a restart.
        """

        saves = self.saves() if self.project else []
        self.programs = running_claude() if saves else []
        self.usage_result = check_saves(saves, self.programs)
        self.usage.set(USAGE[self.usage_result])

        waiting = self.usage_result in (LIKELY, NEEDS_RESTART)
        remind = waiting and self.restart_reminder.get() == "On"
        self.show_applied(saves)

        if remind:
            self.restart_button.pack(
                side="left", padx=(8, 0), before=self.times_label
            )
        else:
            self.restart_button.pack_forget()

        return remind

    def watch_usage(self):
        self.update_usage()
        self.after(CHECK_USAGE_EVERY, self.watch_usage)

    def set_restart_reminder(self, choice):
        self.restart_reminder.set(choice)
        self.remember("restart_reminder", choice)
        self.update_usage()

    def remind_restart(self):
        """Explain why a restart helps, and offer it where possible."""

        if not self.update_usage():
            return

        newest = max(save.time for save in self.saves())
        old = [p for p in self.programs if p.started < newest]
        apps = [program for program in old if is_desktop(program)]

        # Closing Claude can also close what it started, such as this app.
        # Claude Code marks its commands with this variable.
        can_restart = (
            os.name == "nt" and "CLAUDECODE" not in os.environ
            and not any(started_by(app.pid) for app in apps)
        )

        dialog = RestartDialog(
            self, self.usage_result, old, can_restart=can_restart,
            on_restart=lambda: self.restart_claude(apps),
            on_remind=self.set_restart_reminder
        )
        claude_theme.style_widgets(dialog, self.palette)

    def restart_claude(self, apps):
        """Restart the desktop app without freezing this window."""

        self.status.set("Restarting the Claude app...")
        results = []

        def work():
            try:
                results.append(all([restart_desktop(app) for app in apps]))
            except OSError:
                results.append(False)

        threading.Thread(target=work, daemon=True).start()

        def finish():
            if not results:
                self.after(200, finish)
                return

            self.update_usage()

            if results[0]:
                self.status.set("The Claude app was restarted.")
                return

            self.status.set("The Claude app was not restarted.")
            messagebox.showwarning(
                "Restart Claude yourself",
                "The Claude app did not close, or did not open again. Quit "
                "it from its icon next to the clock, then open it again."
            )

        self.after(200, finish)

    def create_records_notice(self, toolbar):
        self.records_notice = ttk.Frame(toolbar)

        ttk.Label(
            self.records_notice, style="Ask.TLabel",
            text="Commands can read your Windows logs."
        ).pack(side="left")

        self.hide_records_button = ttk.Button(
            self.records_notice, text="Hide", style="Link.TButton",
            command=self.hide_records_notice
        )
        self.records_button = ttk.Button(
            self.records_notice, text="Ask first...", style="Link.TButton",
            command=self.protect_records
        )
        self.records_button.pack(side="left", padx=10)
        self.hide_records_button.pack(side="left")

    def hide_records_notice(self):
        self.show_records_notice = False
        self.remember("records_notice", "Hide")
        self.update_records_notice()

    def update_records_notice(self):
        """Show the notice while the global settings do not protect them."""

        missing = False

        if WINDOWS and self.show_records_notice:
            try:
                _, data = read_settings(user_folder() / "settings.json")
                missing = not records_protected(data.get("permissions", {}))
            except (OSError, ValueError):
                pass        # Opening the global settings explains this.

        if missing:
            self.records_notice.pack(side="left", padx=18)
        else:
            self.records_notice.pack_forget()

    def create_toolbar(self, toolbar):
        ttk.Button(
            toolbar,
            text="Open project...",
            command=self.open_project
        ).pack(side="left")

        ttk.Label(
            toolbar, text="Settings scope"
        ).pack(side="left", padx=(12, 0))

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
        right = ttk.Frame(split, padding=(12, 5))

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

        ttk.Button(
            self.tree_controls,
            text="Choose files...",
            command=self.choose_files
        ).pack(side="left", padx=(5, 0))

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
            columns=("status",),
            selectmode="extended"
        )
        self.tree.heading("#0", text="Name", anchor="w")
        self.tree.heading("status", text="Permission now", anchor="w")
        self.tree.column("#0", width=300)
        self.tree.column("status", width=150, minwidth=120, stretch=False)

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
        self.apply_button = claude_theme.primary_button(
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
            ("Read files", self.read_action),
            ("Edit files", self.edit_action)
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
                values=tuple(CHOICES),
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

        ttk.Label(right, text="Presets").pack(anchor="w", pady=(0, 3))

        self.presets = PresetButtons(right, self.preset)
        self.presets.pack(fill="x", pady=(0, 14))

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
            text="Commands...",
            command=self.open_commands
        ).pack(side="left", padx=(0, 5))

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

        ttk.Button(
            buttons,
            text="Export summary...",
            command=self.export_permissions
        ).pack(side="right", padx=5)

        self.rules = RulesView(
            self.overview, self.group_title, self.show_rule_links
        )
        self.rules.pack(fill="both", expand=True)

    def open_project(self):
        folder = filedialog.askdirectory(
            title="Choose the project folder"
        )

        if not folder:
            return

        self.project = Path(folder).resolve()
        self.show_project()
        self.reload_settings()
        self.tabs.select(0)

    def reset_tree(self):
        """Empty the tree, keeping added paths but not their checks."""

        self.tree.delete(*self.tree.get_children())
        self.paths.clear()
        self.places.clear()
        self.folder_listings.clear()
        self.path_statuses.clear()
        self.statuses = None
        self.map_location = ""
        self.map_focus = ""
        self.browsed_places_item = ""
        self.waterfall_root = ""
        self.waterfall_focus = ""
        self.project_item = ""
        self.checked.clear()
        self.manual_root = None

        for path in self.manual:
            self.insert_manual(path)

    def show_project(self):
        self.reset_tree()

        self.project_item = self.insert_path(
            "",
            self.project,
            self.project.name or str(self.project),
            index=0,
            open=True
        )
        self.populate_folder(self.project_item)

    def insert_path(self, parent, path, label, index="end", linked=False,
                    folder=None, **options):
        place = TreePlace(
            self.is_folder(path) if folder is None else folder,
            linked,
            real_place(path) if linked else None,
            options.get("tags", ())
        )
        item = self.tree.insert(parent, index, text=label, **options)
        self.paths[item] = path
        self.places[item] = place
        self.show_checkbox(item)
        self.show_status(item)
        return item

    def show_status(self, item):
        """Color an item by what the saved rules allow."""

        place = self.places[item]
        result = self.statuses.decisions(
            self.paths[item], place.folder, place.target
        ) if self.statuses else None
        self.path_statuses[item] = result
        action, words = self.statuses.describe(
            result.access, result.mixed, result.limited
        ) if result else (None, "")

        # With several tags, Tk decides which color wins.
        self.tree.item(item, tags=(action,) if action else place.tags)
        self.tree.set(item, "status", words)

    def refresh_statuses(self):
        self.statuses = None
        self.status_sources, self.status_problems = (
            self.load_sources(self.data) if self.project is not None else ([], [])
        )

        if self.settings_path is not None:
            sources = self.status_sources
            self.statuses = Statuses(
                sources, Path.home(),
                None if self.global_mode else self.project, user_folder(),
                lambda path: self.is_additional(path, sources)
            )

        for item in self.paths:
            self.show_status(item)

        self.refresh_permission_map()
        self.refresh_waterfall()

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
        dialog = ManualEntryDialog(
            self, self.add_manual_path, self.open_picker,
            None if self.global_mode else self.project
        )
        claude_theme.style_widgets(dialog, self.palette)

    def browse_places(self):
        """Name the folders that browsing for paths starts from."""

        places = [("Your user folder", Path.home())]

        if not self.global_mode and self.project:
            places.insert(0, (f"This project: {self.project.name}",
                              self.project))

        return places

    def open_picker(self, dialog, on_choose):
        picker = PathPicker(
            dialog, self.browse_places(), self.check_images, is_link,
            on_choose
        )
        claude_theme.style_widgets(picker, self.palette)

    def add_manual_path(self, text, folder=True, wildcards=False):
        """Add a typed path to the tree and check it.

        Without wildcards, a name with * or ? is refused, not a pattern.
        """

        if wildcards:
            path, folder = read_path(text, folder, Path.home(), self.project)
        else:
            path = parse_manual_path(text)

        path = Path(path)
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

    def choose_files(self):
        """Let the user pick single files, and check them."""

        rejected = []

        for name in filedialog.askopenfilenames(
            title="Choose files to set permissions for",
            initialdir=None if self.global_mode else self.project
        ):
            path = Path(name)

            try:
                if is_link(path) or path.resolve() != path:
                    raise ValueError("Links are not supported.")

                self.add_manual_path(str(path), folder=False)
            except (OSError, ValueError) as error:
                rejected.append(f"{path}\n{error}")

        self.tabs.select(self.editor)

        if rejected:
            messagebox.showwarning(
                "Some files cannot be used", "\n\n".join(rejected)
            )

    def insert_manual(self, path):
        if self.manual_root is None:
            # Below the project or drives, above places outside the project.
            self.manual_root = self.tree.insert(
                "", 1, text="Added paths", open=True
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
        del self.places[item]
        del self.path_statuses[item]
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

        # Drives and added paths may be disconnected, so leave those alone.
        real = None if path in self.manual or path == Path(path.anchor) \
            else real_place(path)

        if real:
            problems.append(
                f"This leads to {real}. Claude checks both places: blocked if "
                "either is blocked, allowed only if both are."
            )

        outside = self.global_mode or not path.is_relative_to(self.project)

        if outside and any(
            source.permissions.get(BLOCK_READS) is True for source in sources
        ) and not self.is_additional(path, sources):
            problems.append(
                "A general setting blocks Claude's file tools from reading "
                "outside the project, even with a rule that allows it."
            )

        self.folder_summary.show(
            path,
            access,
            Path.home(),
            self.active_label(),
            problems
        )

    @staticmethod
    def is_additional(path, sources):
        """Check for a folder that lifts the block on outside files."""

        for source in sources:
            folders = source.permissions.get(DIRECTORIES)

            # Claude Code does not count folders that a project shares.
            if source.label == "Shared" or not isinstance(folders, list):
                continue

            for folder in folders:
                if isinstance(folder, str) and path.is_relative_to(
                    os.path.normpath(source.base / Path(folder).expanduser())
                ):
                    return True

        return False

    def show_related_rules(self, path, rules):
        self.rules.show_only(rules, str(path))
        self.tabs.select(1)

    def search_rules(self):
        self.tabs.select(1)
        self.rules.focus_search()

    def populate_folder(self, parent):
        directory = self.paths[parent]
        inserted = 0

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

                item = self.insert_path(parent, path, label, linked=linked)
                inserted += 1

                if is_folder and not linked:
                    self.tree.insert(item, "end", text="Loading...")

        except OSError as error:
            self.folder_listings[parent] = "partial" if inserted else "inaccessible"
            self.status.set(str(error))
        else:
            self.folder_listings[parent] = "loaded"

    def expand_folder(self, event):
        self.load_tree_folder(self.tree.focus())

    def load_tree_folder(self, item):
        if item not in self.paths:
            return False

        children = self.tree.get_children(item)
        if len(children) != 1 or children[0] in self.paths:
            return False

        self.tree.delete(children[0])
        self.populate_folder(item)
        if (
            self.folder_listings[item] == "loaded"
            and not self.tree.get_children(item)
        ):
            self.status.set(f"Empty folder: {self.paths[item]}")

        self.refresh_permission_map()
        self.refresh_waterfall()
        return True

    def map_folder_for(self, item):
        """Find the navigable folder at or above an Explorer row."""

        while item in self.places and not self.is_manual_item(item):
            place = self.places[item]
            if place.folder and not place.linked:
                return item
            item = self.tree.parent(item)
        return ""

    def open_permission_map(self, event=None):
        if self.tabs.select() != str(self.map_tab):
            return

        if self.permission_map is None:
            self.permission_map = PermissionMap(
                self.map_tab, self.open_map_folder, self.focus_map_item,
                self.explain_map_item, self.choose_map_folder,
                self.open_map_path, self.open_map_parent,
                lambda item, rules: self.show_related_rules(self.paths[item], rules),
                self.trace_in_waterfall
            )
            self.permission_map.pack(fill="both", expand=True)
            claude_theme.style_widgets(self.permission_map, self.palette)

        self.permission_map.set_locations(self.browse_places())
        focus = self.tree.focus()
        if focus != self.map_focus:
            folder = self.map_folder_for(focus)
            if folder:
                self.map_location = folder
        if not self.map_location:
            self.map_location = self.project_item
        self.map_focus = focus
        if self.map_location:
            self.open_map_folder(self.map_location)
        else:
            self.refresh_permission_map()

    def choose_map_folder(self):
        path = self.choose_visualization_folder(
            self.map_location, "Choose a folder to map"
        )
        if path is not None:
            self.open_map_path(path)

    def choose_visualization_folder(self, item, title):
        initial = self.paths.get(item, self.project or Path.home())
        folder = filedialog.askdirectory(
            parent=self, title=title, initialdir=str(initial), mustexist=True
        )
        if folder:
            try:
                return Path(folder).resolve()
            except (OSError, RuntimeError) as error:
                messagebox.showerror("Cannot open folder", str(error), parent=self)
        return None

    def open_map_path(self, path):
        self.open_map_folder(self.browsed_folder_item(path))

    def browsed_folder_item(self, path):
        """Reuse an Explorer row for a folder chosen from a visualization."""

        for item, current in self.paths.items():
            if current == path and self.map_folder_for(item) == item:
                return item

        if not self.browsed_places_item:
            self.browsed_places_item = self.tree.insert(
                "", "end", text="Browsed folders", open=True
            )
        item = self.insert_path(
            self.browsed_places_item, path, str(path), folder=True, tags=("drive",)
        )
        self.tree.insert(item, "end", text="Loading...")
        return item

    def open_map_parent(self):
        item = self.map_location
        if item:
            parent = self.tree.parent(item)
            path = self.paths[item]
            if parent in self.paths:
                self.open_map_folder(parent)
            elif path != path.parent:
                self.open_map_path(path.parent)

    def refresh_permission_map(self):
        if self.permission_map is None or self.tabs.select() != str(self.map_tab):
            return

        item = self.map_location
        children = self.tree.get_children(item) if item else ()
        rows = [
            MapRow(
                child, self.paths[child].name, self.path_statuses[child],
                "link" if self.places[child].linked else
                "folder" if self.places[child].folder else "file"
            )
            for child in children if child in self.places
        ]
        self.permission_map.show(
            item, self.paths.get(item), rows, self.folder_listings.get(item),
            [source.label for source in self.status_sources], self.status_problems
        )

    def open_map_folder(self, item):
        if item and self.map_folder_for(item) == item:
            self.map_location = item
            if not self.load_tree_folder(item):
                self.refresh_permission_map()

    def focus_map_item(self, item):
        if item in self.paths:
            self.map_focus = item
            self.tabs.select(self.editor)
            self.tree.see(item)
            self.tree.focus(item)
            self.tree.selection_set(item)
            self.tree.focus_set()

    def trace_in_waterfall(self, item):
        if item in self.paths:
            self.set_waterfall_focus(item)
            self.tabs.select(self.waterfall_tab)
            self.open_waterfall_tab()

    def set_waterfall_focus(self, item):
        self.waterfall_focus = item
        self.waterfall_root = item
        parent = self.tree.parent(item)
        while parent in self.paths:
            self.waterfall_root = parent
            parent = self.tree.parent(parent)

    def open_waterfall_tab(self, event=None):
        if self.tabs.select() != str(self.waterfall_tab):
            return
        if self.waterfall is None:
            self.waterfall = PermissionsWaterfall(
                self.waterfall_tab, self.choose_waterfall_folder,
                self.load_tree_folder, self.focus_map_item
            )
            self.waterfall.pack(fill="both", expand=True)
            claude_theme.style_widgets(self.waterfall, self.palette)
        if not self.waterfall_root:
            item = (self.map_location or self.map_folder_for(self.tree.focus())
                    or self.project_item)
            if item:
                self.set_waterfall_focus(item)
        self.refresh_waterfall()

    def choose_waterfall_folder(self):
        path = self.choose_visualization_folder(
            self.waterfall.selected, "Choose a folder to trace"
        )
        if path is not None:
            item = self.browsed_folder_item(path)
            self.set_waterfall_focus(item)
            if not self.load_tree_folder(item):
                self.refresh_waterfall()

    def refresh_waterfall(self):
        if self.waterfall is None or self.tabs.select() != str(self.waterfall_tab):
            return

        root = self.waterfall_root
        pending = [(root, "")] if root in self.places else []
        branches = []
        while pending:
            item, parent = pending.pop()
            place = self.places[item]
            branches.append(Branch(
                item, parent, self.paths[item], self.path_statuses[item],
                place.folder, place.linked, place.target, self.folder_listings.get(item)
            ))
            if place.folder and not place.linked:
                children = self.tree.get_children(item)
                pending.extend(
                    (child, item) for child in reversed(children) if child in self.places
                )
        self.waterfall.show(
            branches, self.waterfall_focus, self.statuses, self.status_problems
        )
        self.waterfall_focus = ""

    def explain_map_item(self, item):
        path, place = self.paths[item], self.places[item]
        lines = [str(path)]
        if place.linked:
            lines += ["", f"Link target: {place.target or 'Unavailable'}"]

        result = self.path_statuses[item]
        related = set()
        if result is not None:
            home = Path.home()
            cwd = None if self.global_mode else self.project
            local = folder_access(self.status_sources, home, cwd, path, place.folder)
            target = folder_access(
                self.status_sources, home, cwd, place.target, place.folder
            ) if place.target is not None else None

            for tool in ("Read", "Edit"):
                decision = decision_for(result, tool)
                lines += ["", f"{permission_name(tool)} · {DECISIONS[decision]}"]
                access = target if tool in result.link_tools else local
                match = getattr(access, tool.lower())
                if tool in result.settings_tools:
                    lines.append("A project-only setting limits this location.")
                elif match:
                    lines.append(f"{match.rule} ({match.label} settings)")
                elif decision == "default":
                    lines.append("No saved rule matches this item.")
                if tool in result.link_tools:
                    lines.append("The link target limits this decision.")

            if local.inside or result.mixed:
                lines += ["", "Some rules apply to only part of this folder."]

            related = {
                (match.action, match.rule)
                for access in (local, target) if access is not None
                for match in access.related if match.label == self.active_label()
            }
        else:
            lines += ["", "Settings unavailable."]

        if self.status_problems:
            lines += ["", "Some settings could not be checked.",
                      *self.status_problems]
        lines += ["", "Managed and session rules are outside this view."]
        return "\n".join(lines), related

    def settings_file(self):
        """Return the settings file for the current scope."""

        if self.global_mode:
            return user_folder() / "settings.json"

        return self.project / ".claude" / SETTINGS[self.config.get()]

    def reload_settings(self):
        if self.project is None:
            return

        path = self.settings_file()
        self.show_context()
        self.remember_permissions()

        self.settings_path = None
        self.data = {}
        self.original_bytes = None

        try:
            self.validate_destination(path)

            raw, data = read_settings(path)

            self.original_bytes = raw
            self.data = data
            self.settings_path = path
            self.status.set(f"Settings file: {path}")

        except (OSError, ValueError) as error:
            messagebox.showerror("Settings error", str(error))
            self.status.set("Settings unavailable. Saving disabled.")

        self.refresh_overview()
        self.update_records_notice()
        self.update_usage()
        self.refresh_statuses()
        self.update_folder_summary()
        self.update_preview()

    def show_context(self):
        """Say in the header and title which settings are being edited."""

        scope = self.config.get()

        if self.settings_file() == user_folder() / "settings.json":
            self.context.set("Global settings")
            self.context_details.set(REACH["Global"])
            self.title("Global settings - Claude Permission Manager")
            return

        name = self.project.name or str(self.project)
        self.context.set(f"{shorten(name, 26)}: {scope} settings")
        self.context_details.set(
            f"{shorten(str(self.project), 56)}   •   {REACH[scope]}"
        )
        self.title(f"{name} ({scope}) - Claude Permission Manager")

    def validate_destination(self, path):
        for item in (path.parent, path):
            if is_link(item) or item.resolve() != item:
                raise ValueError(
                    "Settings files behind links are not supported."
                )

    def settings_files(self):
        """List the files that apply here, as (scope, path, base)."""

        files = [("Global", user_folder() / "settings.json", user_folder())]

        if not self.global_mode:
            files += [
                (label, self.project / ".claude" / name, self.project)
                for label, name in SETTINGS.items()
            ]

        # The home folder can itself be opened as a project.
        return [
            file for index, file in enumerate(files)
            if file[1] not in [path for _, path, _ in files[:index]]
        ]

    def load_sources(self, data):
        """Load every settings file, using data for the open one.

        Returns the sources and a message for each unreadable file.
        """

        sources = []
        problems = []

        for label, path, base in self.settings_files():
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
            messagebox.showerror("Cannot apply permissions", str(error))
            return

        self.confirm_save(updated)

    def protect_records(self):
        """Offer to ask before commands show private Windows records."""

        if not self.global_mode:
            self.load_system()

        if self.settings_path is None:
            return

        try:
            updated = protect_records(self.data)
        except ValueError as error:
            messagebox.showerror("Cannot apply permissions", str(error))
            return

        self.confirm_save(updated, intro=RECORDS_INTRO, reasons={
            rule: reason for word, reason in RECORD_REASONS.items()
            for rule in RECORD_RULES if f"*{word}*" in rule
        })

    def open_general_settings(self):
        """Offer the settings that are not tied to a file or folder."""

        if self.settings_path is None:
            messagebox.showinfo("No settings", "Open a project first.")
            return None

        dialog = GeneralSettingsDialog(
            self, self.data, self.active_label(), self.settings_path,
            on_review=self.confirm_save,
            on_help=lambda: self.open_help("General Claude settings")
        )
        claude_theme.style_widgets(dialog, self.palette)
        return dialog

    def open_recipes(self):
        """Offer rules for common wishes."""

        if self.settings_path is None:
            messagebox.showinfo("No settings", "Open a project first.")
            return

        broker = user_folder() / BROKER
        dialog = RecipesDialog(
            self, self.active_label(), self.settings_path, Path.home(),
            None if self.global_mode else self.project,
            broker if broker.is_file() else None,
            on_review=self.review_recipe
        )
        claude_theme.style_widgets(dialog, self.palette)

    def review_recipe(self, changes, recipe):
        self.confirm_save(
            apply_changes(self.data, changes),
            intro=" ".join((recipe.text, recipe.care)).strip()
        )

    def open_commands(self):
        """List the command rules, and add more."""

        if self.settings_path is None:
            messagebox.showinfo("No settings", "Open a project first.")
            return None

        dialog = CommandsDialog(
            self, self.active_label(), self.settings_path,
            self.data.get("permissions", {}),
            on_review=lambda changes: self.confirm_save(
                apply_changes(self.data, changes)
            )
        )
        claude_theme.style_widgets(dialog, self.palette)
        return dialog

    # Links and junctions

    def show_rule_links(self):
        """List links below the rules that cover them, if the user wants."""

        if self.rule_links:
            self.rule_links.stop()
            self.rule_links = None

        view = self.rules
        view.link_count.set("")

        if not view.links_shown.get() or self.settings_path is None:
            view.set_links({})
            return

        label = self.active_label()
        self.rule_links = check = self.start_link_check(self.data, {
            (label, row.action, row.rule) for row in view.all_rows
        })
        view.link_count.set("Looking for links...")
        check.start()

        def wait():
            if check is not self.rule_links:
                return

            if check.is_alive():
                self.after(50, wait)
                return

            links = {}

            for item in check.links:
                links.setdefault((item.action, item.rule), []).append(
                    (item.link, item.target, item.result, item.serious)
                )

            number = len({item.link for item in check.links})
            view.link_count.set(
                (count_of(number, "link") if number else "No links found")
                + ("" if check.complete else ", but there may be more")
            )
            view.set_links(links)

        self.after(50, wait)

    def start_link_check(self, data, only=None):
        return LinkCheck(
            self.load_sources(data)[0], Path.home(),
            None if self.global_mode else self.project, only
        )

    def check_new_links(self, updated):
        """Check the rules that a change adds."""

        label = self.active_label()
        added = {
            (label, action, rule)
            for sign, action, rule in diff_rules(self.data, updated)
            if sign == "+" and action in RULE_TYPES
        }
        return self.start_link_check(updated, added) if added else None

    def check_links(self):
        """Look for links around all rules that apply here."""

        if self.settings_path is None:
            messagebox.showinfo("No settings", "Open a project first.")
            return

        self.status.set("Checking links and junctions...")
        self.link_check = check = self.start_link_check(self.data)
        check.start()

        def wait():
            if check is not self.link_check:
                return
            if check.is_alive():
                self.after(50, wait)
            else:
                self.show_links()

        self.after(50, wait)

    def show_links(self):
        check, self.link_check = self.link_check, None

        if check is None:
            return

        self.status.set(f"Settings file: {self.settings_path}")

        if check.findings:
            self.list_links(self, check, lambda fixes: self.confirm_save(
                apply_changes(self.data, fixes)
            ))
            return

        messagebox.showinfo(
            "No links lead around your rules",
            "No link or junction leads out of a place that your rules cover."
            + ("" if check.complete else "\n\nThere was not enough time to "
               "look everywhere, so there may still be some.")
        )

    def list_links(self, parent, check, on_fix):
        dialog = LinksDialog(
            parent, check.findings, check.complete, self.active_label(),
            on_fix
        )
        claude_theme.style_widgets(dialog, self.palette)

    def open_help(self, title=None):
        """Show help. It belongs to an open dialog, so both can be used."""

        dialogs = [
            window for window in self.winfo_children() if isinstance(
                window,
                (ReviewDialog, ManualEntryDialog, GeneralSettingsDialog,
                 RestartDialog, RecipesDialog, LinksDialog)
            )
        ]
        parent = dialogs[-1] if dialogs else self

        for window in parent.winfo_children():
            if isinstance(window, HelpWindow):
                if title:
                    window.view.show(title)

                window.lift()
                window.focus_set()
                return window

        window = HelpWindow(parent, title)
        claude_theme.style_widgets(window, self.palette)
        window.focus_set()
        return window

    def open_settings_location(self):
        if self.settings_path is None:
            messagebox.showinfo("No settings", "Open a project first.")
            return

        # The file and its folder are created only when saving.
        path = self.settings_path

        while not path.exists():
            path = path.parent

        try:
            show_in_folder(path)
        except OSError as error:
            messagebox.showerror(
                "Cannot open the folder", f"{error}\n\n{path}"
            )
            return

        if path != self.settings_path:
            self.status.set(
                f"The settings file does not exist yet: {self.settings_path}"
            )

    def import_permissions(self):
        """Review suggested permissions for a project from a JSON file."""

        if self.global_mode:
            self.open_project()

        if self.global_mode or self.settings_path is None:
            return

        if self.active_label() == "Global":
            messagebox.showerror(
                "Cannot import here",
                "Shared settings of your user folder apply to every project. "
                "Choose the Personal scope first."
            )
            return

        name = filedialog.askopenfilename(
            title="Choose a project permissions file",
            initialdir=self.project,
            filetypes=(("JSON files", "*.json"), ("All files", "*.*"))
        )

        if not name:
            return

        try:
            imported = read_import(Path(name))
            check_locations(
                imported.directories, self.project, Path.home()
            )
            updated, kept = merge_import(self.data, imported)
        except (OSError, ValueError) as error:
            messagebox.showerror("Cannot import this file", str(error))
            return

        self.confirm_save(
            updated,
            intro=self.describe_import(name, imported, kept),
            reasons=imported.reasons
        )

    def remember_permissions(self):
        """Keep the permissions from before any change in this session."""

        for scope, path, _ in self.settings_files():
            if path not in self.first_seen:
                entry = snapshot(scope, path, read_settings)

                if "problem" not in entry:
                    self.first_seen[path] = entry

    def last_change(self, settings):
        """Return the permissions from before the newest saved change."""

        copies = [
            (*backup, index) for index, (_, path, _) in enumerate(
                self.settings_files()
            ) if (backup := last_backup(path))
        ]

        if not copies:
            return None

        time, copy, index = max(copies)
        scope, path, _ = self.settings_files()[index]
        before = snapshot(scope, path, lambda _: read_settings(copy))

        if "problem" in before:
            return None

        return {
            "from": "last change", "time": timestamp_text(time),
            "settings": [*settings[:index], before, *settings[index + 1:]]
        }

    def export_permissions(self):
        """Save the permissions of the open project for Claude to read."""

        if self.global_mode:
            self.open_project()

        if self.global_mode or self.project is None:
            return

        name = filedialog.asksaveasfilename(
            title="Export permissions summary",
            initialdir=self.project,
            initialfile=(
                f"{self.project.name or 'project'}.permissions-summary.json"
            ),
            defaultextension=".json",
            filetypes=(("JSON files", "*.json"),)
        )

        if not name:
            return

        target = Path(name)
        files = self.settings_files()

        try:
            if target.resolve() in [path for _, path, _ in files]:
                raise ValueError(
                    "This is a settings file. Choose another name."
                )

            settings = [
                snapshot(scope, path, read_settings)
                for scope, path, _ in files
            ]
            previous = previous_state(
                settings, self.earlier_export(target), (
                    {
                        "from": "this session",
                        "time": timestamp_text(self.started),
                        "settings": [
                            self.first_seen.get(path, entry)
                            for (_, path, _), entry in zip(files, settings)
                        ]
                    },
                    self.last_change(settings)
                )
            )
            target.write_text(json.dumps(
                build_summary(
                    self.project, timestamp_text(datetime.now()), settings,
                    previous
                ), indent=2, ensure_ascii=False
            ) + "\n", encoding="utf-8")
        except (OSError, ValueError) as error:
            messagebox.showerror("Cannot export the summary", str(error))
            return

        self.status.set(f"Exported: {target}")
        messagebox.showinfo(
            "Summary exported",
            f"{target}\n\n"
            + (
                "It includes the older permissions, so Claude can see what "
                "changed." if previous else
                "There are no older permissions to compare with yet. Export "
                "to the same file after your next change."
            )
            + "\n\nIn the project, tell Claude: \"My permissions changed. "
            f"Use the project-permissions skill with {target.name}.\"\n\n"
            "The file has folder names from your computer, so check it before "
            "you share it."
        )

    def earlier_export(self, target):
        """Read the summary that will be replaced, if it is from here."""

        if not target.exists():
            return None

        try:
            earlier = read_summary(target)
        except ValueError:
            return None

        same = earlier["project"].get("folder") == str(self.project)
        return earlier if same else None

    def describe_import(self, name, imported, kept):
        source = f" for {imported.project}" if imported.project else ""
        lines = [f"Suggestions{source} from {Path(name).name}"]

        # The first folder or file in each rule shows if it fits the project.
        start = re.compile(r"(?:Read|Edit)\(/([^/*?\[]+)(?:/|\)$)")
        starts = {
            match.group(1) for _, rule in imported.rules
            if (match := start.match(rule))
        }
        missing = sorted(
            start for start in starts if not (self.project / start).exists()
        )

        if missing:
            shown = ", ".join(missing[:5]) + (
                " and more" if len(missing) > 5 else ""
            )
            lines.append(
                f"These are not in this project: {shown}. Check that you "
                "opened the right folder."
            )

        if ("allow", "Edit(/**)") in imported.rules:
            lines.append(
                "It allows editing the whole project without asking."
            )

        if kept:
            count = "1 rule" if len(kept) == 1 else f"{len(kept)} rules"
            lines.append(
                f"{count} left out, because your own rules are stricter."
            )

        return "\n".join(lines)

    def describe(self, label, rule):
        """Describe a rule from the settings file with this label."""

        if is_setting(rule):
            return describe_setting(rule)

        base = user_folder() if label == "Global" else self.project
        return describe_rule(rule, base, Path.home())

    def refresh_overview(self):
        if self.settings_path is None:
            self.rules.set_rows([])
            self.show_rule_links()
            self.unused_button.state(["disabled"])
            self.summary.set("No valid settings loaded.")
            return

        permissions = self.data.get("permissions", {})
        label = self.active_label()

        notes = {
            (conflict.action, conflict.rule): rule_text(
                conflict.by_action,
                self.describe(conflict.by_label, conflict.by_rule),
                conflict.by_label
            )
            for conflict in self.find_conflicts(self.data)[0]
            if conflict.label == label
        }

        rows = [
            RuleRow(
                action,
                rule,
                notes.get((action, rule), ""),
                *self.describe(label, rule),
                ACCESS[action]
            )
            for action in RULE_TYPES
            for rule in permissions.get(action, [])
        ]

        rows += [
            RuleRow(
                "setting", change.rule, "", *describe_setting(change.rule),
                access_text(change.after)
            )
            for change in list_changes({}, self.data)
            if is_setting(change.rule)
        ]

        self.rules.set_rows(rows)
        self.show_rule_links()
        self.unused_button.state(["!disabled" if notes else "disabled"])

        counts = [
            f"{ACCESS[action]}: {len(permissions.get(action, []))}"
            for action in RULE_TYPES
        ]

        mode = general_settings(self.data).get("defaultMode")

        self.summary.set(
            "    ".join((
                "Permission mode: "
                f"{access_text([f'mode:{mode}'] if mode else [])}",
                *counts
            ))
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
        added = path in self.manual

        if self.active_label() == "Global" \
                or not path.is_relative_to(self.project):
            return absolute_location(path, added)

        if added and has_wildcard(path):
            return below_root(path.relative_to(self.project).as_posix())

        # Added paths may not exist yet.
        if is_link(path) or path.resolve(strict=not added) != path:
            raise ValueError(f"Linked paths are unsupported: {path}")

        relative = path.relative_to(self.project).as_posix()

        return "" if relative == "." else below_root(check_literal(relative))

    def patterns_for(self, path):
        location = self.location_for(path)

        if not self.is_folder(path):
            return [location]

        if self.recursive.get():
            return [location + "/**"]

        # "folder/*" also matches subfolders and everything in them,
        # so files directly inside the folder are listed one by one.
        patterns = []

        if has_wildcard(path):
            raise ValueError(
                f"The files directly inside {path} cannot be listed, because "
                "it stands for several folders.\nInclude subfolders to cover "
                "everything in them."
            )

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
                name = check_literal(entry.name)
                patterns.append(
                    f"{location}/{name}" if location else below_root(name)
                )

        return patterns

    def proposed_changes(self):
        changes = []

        actions = (
            ("Read", CHOICES[self.read_action.get()]),
            ("Edit", CHOICES[self.edit_action.get()])
        )

        for path in self.selected_paths():
            patterns = self.patterns_for(path)
            direct_only = (
                self.is_folder(path) and not self.recursive.get()
            )

            if direct_only and not patterns and any(
                action not in ("unchanged", "default")
                for _, action in actions
            ):
                raise ValueError(
                    f"No files directly inside: {path}\n"
                    "Include subfolders to cover its contents."
                )

            for tool, action in actions:
                if action == "unchanged":
                    continue

                # Earlier versions wrote drives that could not be opened
                # as Read(//y), without a wildcard.
                bare_drive = f"{tool}({self.location_for(path)})"

                if path == Path(path.anchor) and self.has_rule(bare_drive):
                    changes.append(("default", bare_drive))

                changes.extend(
                    (action, f"{tool}({pattern})")
                    for pattern in patterns
                )

                # Earlier versions wrote this rule for a single level.
                if direct_only and action == "default":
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
            self.selection_text.set(
                f"Applies to {shorten(str(selected[0]), 60)}"
            )
        else:
            self.selection_text.set(
                f"Applies to {len(selected)} checked items"
            )

        try:
            changes = self.proposed_changes()

            text = preview_text(changes)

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
            messagebox.showerror("Cannot apply permissions", str(error))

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

    def confirm_save(self, updated, intro="", reasons=None):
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
            on_save=self.save_reviewed,
            intro=intro,
            reasons=reasons,
            check_links=self.check_new_links,
            show_links=self.list_links
        )
        claude_theme.style_widgets(self.review, self.palette)

    def save_reviewed(self, updated):
        saved = self.save_settings(updated)

        if saved and self.update_usage():
            self.remind_restart()
        elif saved:
            messagebox.showinfo(
                "Permissions saved",
                f"Successfully saved permissions to:\n\n"
                f"{self.settings_path}\n\n{self.usage.get()}",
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
                "No settings file selected."
            )
            return False

        try:
            self.validate_destination(path)

            # Detect external changes before overwriting.
            current = path.read_bytes() if path.exists() else None

            if current != self.original_bytes:
                raise ValueError(
                    "Another program changed the settings file.\n"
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
                    "The saved settings could not be verified."
                )

            record_save(
                backup_folder(path), needs_restart(self.data, updated)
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
        claude_theme.open_centered(window, (750, 600))
