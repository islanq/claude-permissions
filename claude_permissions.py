import json
import os
import shutil
import tempfile
import tkinter as tk

from datetime import datetime
from pathlib import Path
from tkinter import ttk, filedialog, messagebox
from tkinter.scrolledtext import ScrolledText


ACTIONS = ("Unchanged", "Default", "Allow", "Ask", "Deny")
RULE_TYPES = ("deny", "ask", "allow")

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

Immediate children
    Uses a single wildcard for the immediate level.
    Directory matching can affect traversal.

Individual files
    Applies to the selected file path.

CONFIGURATION FILES

Personal
    .claude/settings.local.json
    Intended for personal project preferences.

Shared
    .claude/settings.json
    Intended for project-wide settings.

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


class PermissionManager(tk.Tk):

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

        self.configure_style()
        self.create_menu()
        self.create_layout()

    def configure_style(self):
        style = ttk.Style(self)

        if "vista" in style.theme_names():
            style.theme_use("vista")

        style.configure("Treeview", rowheight=25)
        style.configure(
            "Title.TLabel",
            font=("Segoe UI", 16, "bold")
        )
        style.configure(
            "Heading.TLabel",
            font=("Segoe UI", 10, "bold")
        )

    def create_menu(self):
        menu = tk.Menu(self)

        file_menu = tk.Menu(menu, tearoff=False)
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
        menu.add_cascade(label="File", menu=file_menu)

        permissions = tk.Menu(menu, tearoff=False)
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
        menu.add_cascade(label="Permissions", menu=permissions)

        self.configure(menu=menu)
        self.bind("<Control-o>", lambda event: self.open_project())
        self.bind("<F5>", lambda event: self.reload_settings())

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

        ttk.Separator(self).pack(fill="x")

        ttk.Label(
            self,
            textvariable=self.status,
            padding=(15, 7)
        ).pack(fill="x")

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
            text="Include all subfolders recursively",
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
        self.preview.pack(fill="both", expand=True)

        ttk.Button(
            right,
            text="Review and apply permissions",
            command=self.apply_rules
        ).pack(fill="x", pady=(12, 0))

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
            columns=("action", "rule"),
            show="headings",
            selectmode="extended"
        )

        self.rules.heading("action", text="Permission")
        self.rules.heading("rule", text="Tool / Path pattern")

        self.rules.column("action", width=110, stretch=False)
        self.rules.column("rule", width=650)

        self.rules.tag_configure("deny", foreground="#B42318")
        self.rules.tag_configure("allow", foreground="#087443")
        self.rules.tag_configure("ask", foreground="#996000")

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
                "Shows explicit rules in this file only. "
                "Other settings sources may also apply."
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
                is_link = (
                    path.is_symlink()
                    or getattr(path, "is_junction", lambda: False)()
                )

                is_folder = path.is_dir()

                label = path.name

                if is_link:
                    label += "  [Link]"
                elif is_folder:
                    label = "[+] " + label

                item = self.tree.insert(
                    parent,
                    "end",
                    text=label
                )

                self.paths[item] = path

                if is_folder and not is_link:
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
            if (
                item.is_symlink()
                or getattr(item, "is_junction", lambda: False)()
                or item.resolve() != item
            ):
                raise ValueError(
                    "Linked settings destinations are not supported."
                )

    def refresh_overview(self):
        self.rules.delete(*self.rules.get_children())

        if self.settings_path is None:
            self.summary.set("No valid settings loaded.")
            return

        permissions = self.data.get("permissions", {})
        counts = []

        for action in RULE_TYPES:
            values = permissions.get(action, [])
            counts.append(f"{action.title()}: {len(values)}")

            for rule in values:
                self.rules.insert(
                    "",
                    "end",
                    values=(action.title(), rule),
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

    def pattern_for(self, path):
        if (
            path.is_symlink()
            or getattr(path, "is_junction", lambda: False)()
            or path.resolve(strict=True) != path
        ):
            raise ValueError(f"Linked paths are unsupported: {path}")

        relative = path.relative_to(self.project).as_posix()

        if relative == ".":
            relative = ""

        if any(char in relative for char in "*?[]()!\\\r\n"):
            raise ValueError(
                f"Unsupported pattern characters in: {relative}"
            )

        pattern = "/" + relative

        if path.is_dir():
            suffix = "**" if self.recursive.get() else "*"
            pattern = pattern.rstrip("/") + "/" + suffix

        return pattern

    def proposed_changes(self):
        changes = []

        for path in self.selected_paths():
            pattern = self.pattern_for(path)

            for tool, action in (
                ("Read", self.read_action.get()),
                ("Edit", self.edit_action.get())
            ):
                if action != "Unchanged":
                    changes.append(
                        (action.lower(), f"{tool}({pattern})")
                    )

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

            updated = json.loads(json.dumps(self.data))
            permissions = updated.setdefault("permissions", {})

            for action, rule in changes:
                for key in RULE_TYPES:
                    if key in permissions:
                        permissions[key] = [
                            existing
                            for existing in permissions[key]
                            if existing != rule
                        ]

                if action != "default":
                    permissions.setdefault(action, []).append(rule)

            if not permissions and "permissions" not in self.data:
                updated.pop("permissions", None)

            self.confirm_save(updated)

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
            action, rule = self.rules.item(item, "values")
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
            foreground="#185ABD",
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

        box.tag_configure("added", foreground="#087443")
        box.tag_configure("removed", foreground="#B42318")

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
            text=f"{len(lines)} pending changes"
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
                timestamp = datetime.now().strftime(
                    "%Y%m%d-%H%M%S-%f"
                )

                backup = path.with_name(
                    f"{path.name}.{timestamp}.bak"
                )

                shutil.copy2(path, backup)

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


if __name__ == "__main__":
    app = PermissionManager()
    app.mainloop()