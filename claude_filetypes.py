import re
import tkinter as tk

from tkinter import ttk, messagebox

from claude_drives import SystemPermissionManager
from claude_permissions import ACTIONS
from claude_rules import apply_changes
from claude_theme import MONO_FONT, ScrolledText, keep_controls_visible


FILE_TYPES = {
    "Images": (
        "jpg jpeg png webp bmp gif tif tiff heic heif "
        "avif jxl svg ico"
    ),
    "RAW Photography": (
        "cr2 cr3 nef arw dng raf rw2 orf pef"
    ),
    "Video": (
        "mp4 mkv avi mov webm wmv m4v mpg mpeg flv"
    ),
    "Audio": (
        "mp3 wav flac aac ogg m4a wma opus"
    ),
    "AI Models": (
        "safetensors ckpt gguf pt pth onnx pickle pkl"
    ),
    "Documents": (
        "pdf doc docx odt rtf epub"
    ),
    "Spreadsheets": (
        "xlsx xls xlsm csv ods"
    ),
    "Presentations": (
        "ppt pptx odp"
    ),
    "Archives": (
        "zip rar 7z tar gz bz2 xz zst"
    ),
    "Databases": (
        "db sqlite sqlite3 sql mdb accdb"
    ),
    "Credentials": (
        "pem key pfx p12 ppk jks keystore kdbx"
    ),
    "Executables": (
        "exe dll msi com sys"
    ),
    "Source Code": (
        "py pyw js jsx ts tsx c cpp h hpp cs "
        "java rs go php rb swift"
    ),
    "Scripts": (
        "ps1 bat cmd sh ahk vbs"
    ),
    "Configuration": (
        "json yaml yml toml ini xml cfg conf"
    ),
    "Text & Logs": (
        "txt md log rst"
    ),
    "Design Files": (
        "psd psb ai eps xcf kra blend"
    ),
}

# Secrets that an extension cannot identify.
FILE_NAMES = {
    "Secret Files": (
        ".env .env.* .netrc _netrc .npmrc .pypirc .pgpass .htpasswd "
        ".git-credentials id_rsa id_dsa id_ecdsa id_ed25519 "
        ".aws/credentials .docker/config.json .kube/config"
    ),
}

CATEGORIES = {
    **{
        name: [f"*.{extension}" for extension in extensions.split()]
        for name, extensions in FILE_TYPES.items()
    },
    **{name: names.split() for name, names in FILE_NAMES.items()},
}


class FileTypePermissionManager(SystemPermissionManager):

    def __init__(self):
        super().__init__()

        self.title("Claude Permission Manager")
        self.geometry("1250x820")

        self.type_read = tk.StringVar(value="Unchanged")
        self.type_edit = tk.StringVar(value="Unchanged")

        self.type_scope = tk.StringVar(
            value="Entire configuration scope"
        )

        self.type_recursive = tk.BooleanVar(value=True)
        self.custom_extensions = tk.StringVar()
        self.type_status = tk.StringVar()

        self.category_vars = {}

        self.create_filetype_tab()

        self.custom_extensions.trace_add(
            "write",
            self.update_type_preview
        )

        self.tabs.bind(
            "<<NotebookTabChanged>>",
            self.update_type_preview,
            add="+"
        )

        self.update_type_preview()
        self.apply_theme()

    def create_filetype_tab(self):
        self.type_tab = ttk.Frame(self.tabs, padding=12)

        self.tabs.add(
            self.type_tab,
            text="  File types  "
        )

        split = ttk.Panedwindow(
            self.type_tab,
            orient="horizontal"
        )
        split.pack(fill="both", expand=True)

        left = ttk.Frame(split, padding=8)
        right = ttk.Frame(split, padding=12)

        split.add(left, weight=3)
        split.add(right, weight=2)

        ttk.Label(
            left,
            text="File type categories",
            style="Heading.TLabel"
        ).pack(anchor="w", pady=(0, 8))

        self.type_controls = ttk.Frame(left)
        self.type_controls.pack(fill="x", pady=(0, 8))
        keep_controls_visible(split, self.type_controls, 8)

        ttk.Button(
            self.type_controls,
            text="Select all",
            command=lambda: self.select_categories(True)
        ).pack(side="left")

        ttk.Button(
            self.type_controls,
            text="Clear all",
            command=lambda: self.select_categories(False)
        ).pack(side="left", padx=5)

        ttk.Button(
            self.type_controls,
            text="Media",
            command=self.select_media
        ).pack(side="left")

        ttk.Button(
            self.type_controls,
            text="Sensitive files",
            command=self.select_sensitive
        ).pack(side="left", padx=5)

        category_frame = ttk.Frame(left)
        category_frame.pack(fill="both", expand=True)

        canvas = tk.Canvas(
            category_frame,
            highlightthickness=0
        )

        scrollbar = ttk.Scrollbar(
            category_frame,
            orient="vertical",
            command=canvas.yview
        )

        content = ttk.Frame(canvas)

        window = canvas.create_window(
            (0, 0),
            window=content,
            anchor="nw"
        )

        content.bind(
            "<Configure>",
            lambda event: canvas.configure(
                scrollregion=canvas.bbox("all")
            )
        )

        self.extension_labels = []

        def fit_width(event):
            canvas.itemconfigure(window, width=event.width)

            # Leave room for the indent and row padding.
            for label in self.extension_labels:
                label.configure(wraplength=event.width - 60)

        canvas.bind("<Configure>", fit_width)

        canvas.configure(yscrollcommand=scrollbar.set)

        scrollbar.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)

        for category, names in CATEGORIES.items():
            variable = tk.BooleanVar(value=False)
            self.category_vars[category] = variable

            row = ttk.Frame(content, padding=(5, 5))
            row.pack(fill="x")

            ttk.Checkbutton(
                row,
                text=category,
                variable=variable,
                command=self.update_type_preview
            ).pack(anchor="w")

            label = ttk.Label(
                row,
                text="  ".join(
                    name.removeprefix("*") for name in names
                ),
                style="Muted.TLabel"
            )
            label.pack(anchor="w", padx=22)
            self.extension_labels.append(label)

            ttk.Frame(content, height=1, style="Line.TFrame").pack(
                fill="x"
            )

        custom = ttk.LabelFrame(
            left,
            text="Custom extensions",
            padding=10
        )
        custom.pack(fill="x", pady=(12, 0))

        ttk.Entry(
            custom,
            textvariable=self.custom_extensions
        ).pack(fill="x")

        ttk.Label(
            custom,
            text="Example: .png, .jpg, .safetensors, .tar.gz",
            style="Muted.TLabel"
        ).pack(anchor="w", pady=(5, 0))

        ttk.Label(
            right,
            text="Apply permissions",
            style="Heading.TLabel"
        ).pack(anchor="w", pady=(0, 10))

        self.make_dropdown(
            right,
            "Location",
            self.type_scope,
            (
                "Entire configuration scope",
                "Checked drives and folders"
            )
        )

        ttk.Checkbutton(
            right,
            text="Include subfolders recursively",
            variable=self.type_recursive,
            command=self.update_type_preview
        ).pack(anchor="w", pady=10)

        self.make_dropdown(
            right,
            "Read / Search",
            self.type_read,
            ACTIONS
        )

        self.make_dropdown(
            right,
            "Edit / Create / Write",
            self.type_edit,
            ACTIONS
        )

        presets = ttk.LabelFrame(
            right,
            text="Permission presets",
            padding=8
        )
        presets.pack(fill="x", pady=12)

        for label, read, edit in (
            ("Block", "Deny", "Deny"),
            ("No edits", "Unchanged", "Deny"),
            ("Ask", "Ask", "Ask"),
            ("Reset", "Default", "Default")
        ):
            ttk.Button(
                presets,
                text=label,
                command=lambda r=read, e=edit: self.type_preset(r, e)
            ).pack(side="left", expand=True, fill="x", padx=2)

        ttk.Label(
            right,
            textvariable=self.type_status,
            wraplength=390
        ).pack(anchor="w", pady=5)

        ttk.Label(
            right,
            text="Generated rules",
            style="Heading.TLabel"
        ).pack(anchor="w", pady=(10, 5))

        self.type_preview = ScrolledText(
            right,
            font=(MONO_FONT, 10),
            wrap="none",
            height=12,
            state="disabled"
        )

        self.type_apply_button = ttk.Button(
            right,
            text="Review and apply file type permissions",
            command=self.apply_type_rules
        )
        self.type_apply_button.pack(side="bottom", fill="x", pady=(12, 0))
        self.type_preview.pack(fill="both", expand=True)

    def make_dropdown(self, parent, label, variable, values):
        ttk.Label(
            parent,
            text=label
        ).pack(anchor="w", pady=(8, 3))

        box = ttk.Combobox(
            parent,
            textvariable=variable,
            values=values,
            state="readonly"
        )
        box.pack(fill="x")

        box.bind(
            "<<ComboboxSelected>>",
            self.update_type_preview
        )

    def select_categories(self, selected):
        for variable in self.category_vars.values():
            variable.set(selected)

        if not selected:
            self.custom_extensions.set("")

        self.update_type_preview()

    def select_media(self):
        categories = {
            "Images",
            "RAW Photography",
            "Video",
            "Audio"
        }

        for name, variable in self.category_vars.items():
            variable.set(name in categories)

        self.update_type_preview()

    def select_sensitive(self):
        categories = {
            "Secret Files",
            "Credentials",
            "Databases",
            "Documents",
            "Spreadsheets"
        }

        for name, variable in self.category_vars.items():
            variable.set(name in categories)

        self.update_type_preview()

    def type_preset(self, read, edit):
        self.type_read.set(read)
        self.type_edit.set(edit)
        self.update_type_preview()

    def get_names(self):
        """Return the file name patterns that are selected."""

        names = set()

        for category, variable in self.category_vars.items():
            if variable.get():
                names.update(CATEGORIES[category])

        custom = self.custom_extensions.get().strip()

        if custom:
            for token in re.split(r"[,;\s]+", custom):
                if not token:
                    continue

                if token.startswith("*."):
                    token = token[2:]
                elif token.startswith("."):
                    token = token[1:]

                if not re.fullmatch(
                    r"[A-Za-z0-9_+-]+(?:\.[A-Za-z0-9_+-]+)*",
                    token
                ):
                    raise ValueError(
                        f"Invalid extension: {token}"
                    )

                names.add(f"*.{token}")

        # Names such as .aws/credentials are always inside a subfolder.
        if not self.type_recursive.get():
            names = {name for name in names if "/" not in name}

        return sorted(names)

    def get_type_prefixes(self):
        recursive = self.type_recursive.get()

        if self.type_scope.get() == "Entire configuration scope":

            if self.global_mode:
                if not recursive:
                    raise ValueError(
                        "All-drive matching requires recursion. "
                        "Select individual drives for root-only rules."
                    )

                return ["//**/"]

            base = self.location_for(self.project)
            return [f"{base}/**/" if recursive else f"{base}/"]

        paths = self.selected_paths()

        if not paths:
            raise ValueError(
                "Check drives or folders in File explorer first."
            )

        prefixes = set()

        for path in paths:
            if not self.is_folder(path):
                raise ValueError(
                    f"Check folders or drives only: {path}"
                )

            base = self.location_for(path) + "/"

            if recursive:
                base += "**/"

            prefixes.add(base)

        return sorted(prefixes)

    def proposed_type_changes(self):
        names = self.get_names()

        if not names:
            return []

        prefixes = self.get_type_prefixes()
        changes = set()

        for prefix in prefixes:
            for name in names:
                pattern = f"{prefix}{name}"

                for tool, action in (
                    ("Read", self.type_read.get()),
                    ("Edit", self.type_edit.get())
                ):
                    if action != "Unchanged":
                        changes.add((
                            action.lower(),
                            f"{tool}({pattern})"
                        ))

        return sorted(changes)

    def update_preview(self):
        super().update_preview()
        self.update_type_preview()

    def update_type_preview(self, *args):
        if not hasattr(self, "type_preview"):
            return

        try:
            names = self.get_names()
            changes = self.proposed_type_changes()

            scope = (
                "Global"
                if self.global_mode
                else "Project"
            )

            self.type_status.set(
                f"{scope}  |  "
                f"{len(names)} file patterns  |  "
                f"{len(changes)} rules"
            )

            text = "\n".join(
                f"{action.upper():<9} {rule}"
                for action, rule in changes
            )

            if not text:
                text = (
                    "Select file types and configure "
                    "read or edit permissions."
                )

        except (ValueError, OSError) as error:
            self.type_status.set("Selection requires attention")
            text = str(error)

        self.type_preview.configure(state="normal")
        self.type_preview.delete("1.0", "end")
        self.type_preview.insert("1.0", text)
        self.type_preview.configure(state="disabled")

    def apply_type_rules(self):
        if self.settings_path is None:
            messagebox.showerror(
                "Settings unavailable",
                "Load a valid configuration first."
            )
            return

        try:
            changes = self.proposed_type_changes()

            if not changes:
                messagebox.showinfo(
                    "No changes",
                    "Select extensions and permissions first."
                )
                return

            if (
                self.global_mode
                and self.type_scope.get()
                == "Entire configuration scope"
            ):
                approved = messagebox.askyesno(
                    "Global file type permissions",
                    f"These {len(changes)} rule operations "
                    f"apply across all drives and projects.\n\n"
                    f"Continue to review?",
                    icon="warning"
                )

                if not approved:
                    return

            self.confirm_save(apply_changes(self.data, changes))

        except (ValueError, OSError) as error:
            messagebox.showerror(
                "Cannot apply permissions",
                str(error)
            )
