import ctypes
import os
import string
import tkinter as tk

from pathlib import Path
from tkinter import ttk, filedialog, messagebox

from claude_permissions import PermissionManager, is_link
from claude_rules import absolute_location


DRIVE_TYPES = {
    0: "Unknown",
    1: "Unavailable",
    2: "Removable",
    3: "Local Disk",
    4: "Network Drive",
    5: "Optical Drive",
    6: "RAM Disk",
}

COMPUTER = "This PC" if os.name == "nt" else "This computer"


class SystemPermissionManager(PermissionManager):

    def __init__(self):
        self.global_mode = True

        super().__init__()

        self.title("Claude Permission Manager — System Explorer")
        self.geometry("1200x780")

        self.load_system()

    def create_toolbar(self, toolbar):
        ttk.Button(
            toolbar,
            text=COMPUTER,
            command=self.load_system
        ).pack(side="left")

        ttk.Button(
            toolbar,
            text="Open project...",
            command=self.open_project
        ).pack(side="left", padx=6)

        ttk.Button(
            toolbar,
            text="Refresh",
            command=self.refresh
        ).pack(side="left")

        self.scope = tk.StringVar(value="Global")

        self.scope_box = ttk.Combobox(
            toolbar,
            textvariable=self.scope,
            values=("Global", "Personal", "Shared"),
            state="readonly",
            width=12
        )

        ttk.Button(
            toolbar,
            text="Open settings folder",
            command=self.open_settings_location
        ).pack(side="right")

        # The location is packed last, so a long path is cut off instead of
        # pushing the scope out of the window.
        self.scope_box.pack(side="right", padx=8)

        ttk.Label(
            toolbar,
            text="Settings scope"
        ).pack(side="right")

        ttk.Label(
            toolbar,
            textvariable=self.location
        ).pack(
            side="left",
            padx=15,
            fill="x",
            expand=True
        )

        self.scope_box.bind(
            "<<ComboboxSelected>>",
            self.change_scope
        )

        self.bind("<F5>", lambda event: self.refresh())

    @staticmethod
    def available_drives():
        """Enumerate Windows drive letters without scanning contents."""

        if os.name != "nt":
            return [Path("/")]

        mask = ctypes.windll.kernel32.GetLogicalDrives()

        return [
            Path(f"{letter}:\\")
            for index, letter in enumerate(string.ascii_uppercase)
            if mask & (1 << index)
        ]

    @staticmethod
    def drive_label(path):
        """Return a display name for each drive."""

        if os.name != "nt":
            return "Filesystem (/)"

        kernel32 = ctypes.windll.kernel32
        drive = str(path)

        drive_type = kernel32.GetDriveTypeW(drive)
        description = DRIVE_TYPES.get(drive_type, "Drive")

        return f"{description} ({path.drive})"

    def load_system(self):
        """Display the computer and all mounted drives."""

        self.global_mode = True
        self.scope.set("Global")

        # Global rules are not tied to a project. The home folder stands in
        # for one, and settings_file() picks the global settings.
        self.project = Path.home()
        self.config.set("Shared")

        self.location.set(
            f"{COMPUTER}  •  Global settings"
        )

        self.reset_tree()

        root = self.tree.insert(
            "",
            0,
            text=COMPUTER,
            open=True
        )

        for drive in self.available_drives():
            item = self.insert_path(
                root, drive, self.drive_label(drive), tags=("drive",)
            )

            # Lazy loading prevents scanning entire drives.
            self.tree.insert(
                item,
                "end",
                text="Loading..."
            )

        self.reload_settings()
        self.tabs.select(0)

    def open_project(self):
        """Switch back to project-specific browsing."""

        original_project = self.project
        original_mode = self.global_mode
        original_config = self.config.get()

        requested_scope = self.scope.get()

        if requested_scope == "Global":
            requested_scope = "Personal"

        folder = filedialog.askdirectory(
            title="Choose the project folder"
        )

        if not folder:
            self.project = original_project
            self.global_mode = original_mode
            self.config.set(original_config)

            self.scope.set(
                "Global" if original_mode else original_config
            )
            return

        self.global_mode = False
        self.scope.set(requested_scope)
        self.config.set(requested_scope)
        self.project = Path(folder).resolve()

        self.location.set(str(self.project))

        self.show_project()
        self.reload_settings()
        self.tabs.select(0)

    def change_scope(self, event=None):
        selected = self.scope.get()

        if selected == "Global":
            self.load_system()

        elif self.global_mode:
            self.open_project()

        else:
            self.config.set(selected)
            self.reload_settings()

    def refresh(self):
        """Refresh drives or the current project."""

        if self.global_mode:
            self.load_system()
            return

        self.show_project()
        self.reload_settings()

    def expand_folder(self, event):
        item = self.tree.focus()

        if item not in self.paths:
            return

        children = self.tree.get_children(item)

        if len(children) != 1:
            return

        if children[0] in self.paths:
            return

        self.tree.delete(children[0])

        try:
            self.populate_folder(item)

            if not self.tree.get_children(item):
                self.status.set(
                    f"Empty or inaccessible: {self.paths[item]}"
                )

        except (PermissionError, OSError) as error:
            self.status.set(f"Cannot open folder: {error}")

    def location_for(self, path):
        """Return an absolute rule path for global configuration."""

        if not self.global_mode:
            return super().location_for(path)

        # Drives and added paths may be disconnected, so do not inspect them.
        if path == Path(path.anchor) or path in self.manual:
            return absolute_location(path)

        if is_link(path):
            raise ValueError(f"Linked paths are unsupported: {path}")

        if not path.exists():
            raise ValueError(f"Path no longer exists: {path}")

        return absolute_location(path)

    def group_title(self, group):
        """Add the kind of drive, or that it is not connected."""

        if os.name != "nt" or not group.endswith(":\\"):
            return group

        drive = Path(group)

        if drive not in self.available_drives():
            return f"{group}   Not connected"

        kind = ctypes.windll.kernel32.GetDriveTypeW(group)
        return f"{group}   {DRIVE_TYPES.get(kind, 'Drive')}"

    def apply_rules(self):
        """Warn before applying drive-wide permissions."""

        drives = [
            path for path in self.selected_paths()
            if path == Path(path.anchor)
        ]

        if self.global_mode and drives:
            names = "\n".join(str(path) for path in drives)

            recursive = (
                "Everything, including subfolders"
                if self.recursive.get()
                else "Files directly inside (no subfolders)"
            )

            approved = messagebox.askyesno(
                "Confirm drive-wide permissions",
                f"You checked the following drives:\n\n"
                f"{names}\n\n"
                f"Applies to: {recursive}\n"
                f"Read files: {self.read_action.get()}\n"
                f"Edit files: {self.edit_action.get()}\n\n"
                f"These rules can affect every Claude Code "
                f"project using your account.\n\n"
                f"Continue to review changes?",
                icon="warning"
            )

            if not approved:
                return

        super().apply_rules()

    def refresh_overview(self):
        super().refresh_overview()

        if self.settings_path is None:
            return

        scope = (
            "Global settings: all projects"
            if self.global_mode
            else f"{self.config.get()} settings: this project"
        )

        self.summary.set(
            f"{scope}\n"
            f"{self.summary.get()}"
        )
