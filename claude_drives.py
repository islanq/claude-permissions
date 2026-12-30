import ctypes
import os
import string
import tkinter as tk

from pathlib import Path
from tkinter import ttk, filedialog, messagebox

from claude_permissions import PermissionManager


DRIVE_TYPES = {
    0: "Unknown",
    1: "Unavailable",
    2: "Removable",
    3: "Local Disk",
    4: "Network Drive",
    5: "Optical Drive",
    6: "RAM Disk",
}


class SystemPermissionManager(PermissionManager):

    def __init__(self):
        self.global_mode = True
        self.drive_items = set()

        super().__init__()

        self.title("Claude Permission Manager — System Explorer")
        self.geometry("1200x780")

        self.configure_toolbar()
        self.load_system()

    def configure_toolbar(self):
        header = next(
            widget for widget in self.winfo_children()
            if isinstance(widget, ttk.Frame)
        )

        toolbar = next(
            widget for widget in header.winfo_children()
            if isinstance(widget, ttk.Frame)
        )

        for widget in toolbar.winfo_children():
            widget.destroy()

        ttk.Button(
            toolbar,
            text="This PC",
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

        ttk.Label(
            toolbar,
            textvariable=self.location
        ).pack(
            side="left",
            padx=15,
            fill="x",
            expand=True
        )

        ttk.Label(
            toolbar,
            text="Configuration scope"
        ).pack(side="left")

        self.scope = tk.StringVar(value="Global")

        self.scope_box = ttk.Combobox(
            toolbar,
            textvariable=self.scope,
            values=("Global", "Personal", "Shared"),
            state="readonly",
            width=12
        )

        self.scope_box.pack(side="left", padx=8)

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
        """Display This PC and all mounted drive letters."""

        self.global_mode = True
        self.scope.set("Global")

        # The inherited settings loader constructs:
        # <project>/.claude/settings.json
        #
        # Using the home directory therefore selects
        # the user-level Claude configuration.

        self.project = Path.home()
        self.config.set("Shared")

        self.location.set(
            "This PC  •  Global user permissions"
        )

        self.tree.delete(*self.tree.get_children())
        self.paths.clear()
        self.drive_items.clear()

        root = self.tree.insert(
            "",
            "end",
            text="This PC",
            open=True
        )

        for drive in self.available_drives():
            item = self.tree.insert(
                root,
                "end",
                text=self.drive_label(drive),
                tags=("drive",)
            )

            self.paths[item] = drive
            self.drive_items.add(item)

            # Lazy loading prevents scanning entire drives.
            self.tree.insert(
                item,
                "end",
                text="Loading..."
            )

        self.tree.tag_configure(
            "drive",
            foreground="#185ABD"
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
            title="Select Claude Code project root"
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

        self.tree.delete(*self.tree.get_children())
        self.paths.clear()
        self.drive_items.clear()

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
            self.status.set(f"Cannot access directory: {error}")

    def pattern_for(self, path):
        """Generate absolute rules for global configuration."""

        if not self.global_mode:
            return super().pattern_for(path)

        is_drive = path == Path(path.anchor)

        if os.name == "nt":
            drive = path.drive

            if len(drive) != 2 or drive[1] != ":":
                raise ValueError(
                    "Only drive-letter paths are supported."
                )

            prefix = f"//{drive[0].lower()}"

            relative = "/".join(path.parts[1:])

        else:
            prefix = "//"
            relative = path.as_posix().lstrip("/")

        if any(char in relative for char in "*?[]()!\\\r\n"):
            raise ValueError(
                f"Unsupported pattern characters: {relative}"
            )

        if is_drive:
            if os.name == "nt":
                return prefix + (
                    "/**" if self.recursive.get() else "/*"
                )

            return "//**" if self.recursive.get() else "//*"

        if (
            path.is_symlink()
            or getattr(path, "is_junction", lambda: False)()
        ):
            raise ValueError(
                f"Linked paths are unsupported: {path}"
            )

        if not path.exists():
            raise ValueError(
                f"Path no longer exists: {path}"
            )

        if os.name == "nt":
            pattern = f"{prefix}/{relative}"
        else:
            pattern = f"//{relative}"

        if path.is_dir():
            pattern += (
                "/**" if self.recursive.get() else "/*"
            )

        return pattern

    def apply_rules(self):
        """Warn before applying drive-wide permissions."""

        drives = [
            path for path in self.selected_paths()
            if path == Path(path.anchor)
        ]

        if self.global_mode and drives:
            names = "\n".join(str(path) for path in drives)

            recursive = (
                "All files and nested directories"
                if self.recursive.get()
                else "Immediate children"
            )

            approved = messagebox.askyesno(
                "Confirm drive-wide permissions",
                f"You selected the following drives:\n\n"
                f"{names}\n\n"
                f"Scope: {recursive}\n"
                f"Read: {self.read_action.get()}\n"
                f"Edit: {self.edit_action.get()}\n\n"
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
            "GLOBAL — All projects"
            if self.global_mode
            else f"PROJECT — {self.config.get()}"
        )

        self.summary.set(
            f"{scope}\n"
            f"{self.summary.get()}"
        )

    def update_preview(self):
        super().update_preview()

        selected = self.selected_paths()

        if not selected:
            return

        if len(selected) == 1:
            self.selection_text.set(str(selected[0]))
        else:
            drives = sum(
                path == Path(path.anchor)
                for path in selected
            )

            self.selection_text.set(
                f"{len(selected)} items selected"
                f"  •  {drives} complete drives"
            )


if __name__ == "__main__":
    app = SystemPermissionManager()
    app.mainloop()