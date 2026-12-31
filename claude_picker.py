"""A window to choose several files and folders at once.

The system's own window can choose several files or one folder, not both.
"""

import tkinter as tk

from tkinter import ttk

from claude_theme import primary_button
from claude_views import count_of, make_modal


class PathPicker(tk.Toplevel):

    def __init__(self, parent, places, images, is_link, on_choose):
        """Show places, as (name, folder). images has the check boxes."""

        super().__init__(parent)

        self.images = images
        self.is_link = is_link
        self.on_choose = on_choose
        self.paths = {}
        self.checked = set()
        self.message = tk.StringVar()

        self.title("Choose files and folders")
        self.geometry("620x560")
        self.minsize(460, 360)
        self.transient(parent)

        body = ttk.Frame(self, padding=18)
        body.pack(fill="both", expand=True)

        ttk.Label(
            body, text="Check everything you want to add",
            style="Heading.TLabel"
        ).pack(anchor="w")
        ttk.Label(
            body, text="You can check files and folders in different places.",
            style="Muted.TLabel"
        ).pack(anchor="w", pady=(4, 10))

        buttons = ttk.Frame(body)
        buttons.pack(side="bottom", fill="x", pady=(12, 0))

        ttk.Label(
            buttons, textvariable=self.message, style="Deny.TLabel",
            wraplength=330
        ).pack(side="left")
        self.choose_button = primary_button(buttons, command=self.choose)
        self.choose_button.pack(side="right")
        ttk.Button(
            buttons, text="Cancel", command=self.close
        ).pack(side="right", padx=8)

        scroll = ttk.Scrollbar(body)
        self.tree = ttk.Treeview(
            body, show="tree", selectmode="extended",
            yscrollcommand=scroll.set
        )
        scroll.configure(command=self.tree.yview)
        scroll.pack(side="right", fill="y")
        self.tree.pack(fill="both", expand=True)

        for name, folder in places:
            self.insert("", folder, name, folder=True)

        self.tree.bind("<Button-1>", self.click)
        self.tree.bind("<space>", self.toggle_selected)
        self.tree.bind(
            "<<TreeviewOpen>>", lambda event: self.load(self.tree.focus())
        )
        self.bind("<Escape>", lambda event: self.close())

        # Help would open behind this window, where it cannot be used.
        self.bind("<F1>", lambda event: "break")
        self.protocol("WM_DELETE_WINDOW", self.close)

        # The first place is where the user works, so open it.
        first = self.tree.get_children()[0]
        self.load(first)
        self.tree.item(first, open=True)
        self.tree.focus(first)
        self.tree.selection_set(first)

        self.update_button()
        make_modal(self)
        self.tree.focus_set()

    def insert(self, parent, path, name, folder):
        item = self.tree.insert(
            parent, "end", text=name, image=self.images[False]
        )
        self.paths[item] = path

        if folder:
            # Shows the arrow. Folders load when they are opened.
            self.tree.insert(item, "end", text="Loading...")

        return item

    def load(self, item):
        children = self.tree.get_children(item)

        if len(children) != 1 or children[0] in self.paths:
            return

        self.message.set("")

        try:
            entries = [
                (path, path.is_dir()) for path in self.paths[item].iterdir()
                if not self.is_link(path)
            ]
        except OSError as error:
            self.message.set(f"Cannot open this folder: {error.strerror}")
            entries = []

        self.tree.delete(children[0])

        for path, folder in sorted(
            entries, key=lambda entry: (not entry[1], entry[0].name.casefold())
        ):
            self.insert(item, path, path.name, folder)

    def click(self, event):
        item = self.tree.identify_row(event.y)

        if item not in self.paths or "image" not in (
            self.tree.identify_element(event.x, event.y)
        ):
            return None

        self.tree.focus_set()
        self.tree.focus(item)
        self.tree.selection_set(item)
        self.toggle([item])
        return "break"

    def toggle_selected(self, event):
        self.toggle([
            item for item in self.tree.selection() if item in self.paths
        ])
        return "break"

    def toggle(self, items):
        """Check these rows, or uncheck them if all are checked."""

        if self.checked.issuperset(items):
            self.checked.difference_update(items)
        else:
            self.checked.update(items)

        for item in items:
            self.tree.item(item, image=self.images[item in self.checked])

        self.update_button()

    def chosen(self):
        """Return {path: whether it is a folder}, each path once."""

        return {
            self.paths[item]: self.paths[item].is_dir()
            for item in self.paths if item in self.checked
        }

    def update_button(self):
        count = len({self.paths[item] for item in self.checked})
        self.choose_button.configure(
            text=f"Add {count_of(count, 'item')}" if count else "Add",
            state="normal" if count else "disabled"
        )

    def choose(self):
        chosen = list(self.chosen().items())
        self.close()
        self.on_choose(chosen)

    def close(self):
        parent = self.master
        self.destroy()

        # The window behind this one was blocked, and is modal itself.
        parent.grab_set()
        parent.focus_set()
