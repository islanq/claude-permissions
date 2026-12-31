import faulthandler
import json
import os
import tempfile
import tkinter as tk
import unittest

from pathlib import Path
from tkinter import font
from unittest import mock


class AppTestCase(unittest.TestCase):
    """Run the real app against a throwaway home folder and project."""

    # Off by default, as rules for made-up paths could match real folders.
    check_links = False

    def setUp(self):
        # A window that never settles would otherwise hang the whole run.
        faulthandler.dump_traceback_later(60, exit=True)
        self.addCleanup(faulthandler.cancel_dump_traceback_later)

        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)

        root = Path(temporary.name).resolve()
        self.home = root / "home"
        self.project = root / "project"
        self.home.mkdir()
        self.project.mkdir()

        # Never read or write the real user's settings.
        patcher = mock.patch.object(Path, "home", return_value=self.home)
        patcher.start()
        self.addCleanup(patcher.stop)

        patcher = mock.patch.dict(os.environ)
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop("CLAUDE_CONFIG_DIR", None)
        os.environ.pop("CLAUDECODE", None)

        # Claude may well be running while the tests do.
        patcher = mock.patch(
            "claude_permissions.running_claude", return_value=[]
        )
        self.running = patcher.start()
        self.addCleanup(patcher.stop)

        if not self.check_links:
            patcher = mock.patch("claude_permissions.PermissionManager"
                                 ".check_new_links", return_value=None)
            patcher.start()
            self.addCleanup(patcher.stop)

        self.dialogs = []

        for name in ("showerror", "showinfo", "showwarning"):
            patcher = mock.patch(
                f"tkinter.messagebox.{name}",
                side_effect=lambda *a, **k: self.dialogs.append(a)
            )
            patcher.start()
            self.addCleanup(patcher.stop)

    def use_text_size(self, percent=110):
        """Open windows as if this were the system's text size."""

        start = tk.Tk.__init__

        def start_with_text_size(root, *args, **options):
            start(root, *args, **options)

            for name in font.names(root):
                if name.startswith("Tk"):
                    named = font.nametofont(name, root)
                    size = named.actual("size")
                    named.configure(size=round(size * percent / 100))

        patcher = mock.patch.object(tk.Tk, "__init__", start_with_text_size)
        patcher.start()
        self.addCleanup(patcher.stop)

    def need_screen(self, app, width, height):
        """Skip a test whose window cannot fit on this screen."""

        if (app.winfo_screenwidth() < width
                or app.winfo_screenheight() < height):
            self.skipTest(f"needs a {width} x {height} screen")

    def open_app(self, project=True):
        from claude_filetypes import FileTypePermissionManager

        app = FileTypePermissionManager()
        self.addCleanup(app.destroy)
        app.withdraw()

        if project:
            with mock.patch(
                "tkinter.filedialog.askdirectory",
                return_value=str(self.project)
            ):
                app.open_project()

        return app

    def highlight(self, app, path):
        """Select a row, which shows its permissions."""

        item = self.find_item(app, path)
        app.tree.focus(item)
        app.tree.selection_set(item)
        app.update()

    def check(self, app, path):
        """Tick a row, which makes it a target for new rules."""

        app.set_checked(self.find_item(app, path), True)

    @staticmethod
    def find_item(app, path):
        for item, candidate in app.paths.items():
            if candidate == path:
                return item

        raise AssertionError(f"{path} is not in the tree")

    @staticmethod
    def write_settings(folder, permissions, name="settings.json"):
        path = folder / ".claude" / name
        path.parent.mkdir(exist_ok=True)
        path.write_text(
            json.dumps({"permissions": permissions}),
            encoding="utf-8"
        )
        return path
