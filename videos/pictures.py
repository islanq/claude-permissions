"""Picture the real app, step by step, for the demos in the help videos.

All folders and rules are made up. Real settings are neither read nor saved.
Usage, from the main folder on Windows: py -3.14 videos/pictures.py <clip>
"""
import ctypes
import json
import os
import sys

from ctypes import wintypes
from pathlib import Path
from unittest import mock

from PIL import ImageGrab

sys.path.insert(0, os.getcwd())
OUT = Path(__file__).parent
HOME = Path("C:/Users/Sam")
PROJECT = HOME / "photo-site"

mock.patch.object(Path, "home", return_value=HOME).start()
os.environ.pop("CLAUDE_CONFIG_DIR", None)

import claude_drives  # noqa: E402
import claude_filetypes  # noqa: E402
import claude_permissions  # noqa: E402
import claude_theme  # noqa: E402

user32 = ctypes.windll.user32


class Studio:
    """The app with made-up data, and the pictures taken of it."""

    def __init__(self, clip, folders=(), files=(), personal=None, everywhere=None):
        self.out = OUT / clip
        self.out.mkdir(exist_ok=True)
        self.spots = {}
        self.data = {"settings.local.json": personal, "settings.json": everywhere}
        self.fake_folders({PROJECT} | {PROJECT / name for name in folders},
                          {PROJECT / name for name in files})

        exists = Path.exists
        Path.exists = lambda path, **kwargs: (
            self.read(path)[0] is not None or exists(path, **kwargs)
        )

        claude_theme.save_preference = lambda *args: None
        claude_permissions.read_settings = self.read
        claude_permissions.running_claude = lambda *args, **kwargs: []
        window = claude_drives.SystemPermissionManager
        window.available_drives = staticmethod(lambda: [Path("C:/"), Path("D:/")])
        window.drive_label = staticmethod(
            lambda path: "Local Disk (C:)" if str(path)[0] == "C" else "Removable (D:)"
        )
        claude_filetypes.FileTypePermissionManager.group_title = lambda self, group: group

        self.app = claude_filetypes.FileTypePermissionManager()
        self.app.show_records_notice = False
        self.app.set_theme("Light")
        self.app.geometry("1250x820+20+20")

    @staticmethod
    def fake_folders(folders, files):
        is_dir, iterdir, resolve = Path.is_dir, Path.iterdir, Path.resolve
        made_up = folders | files
        Path.is_dir = lambda path, **kwargs: path in folders or is_dir(path, **kwargs)
        Path.iterdir = lambda path: (
            iter(sorted(item for item in made_up if item.parent == path))
            if path in folders else iterdir(path)
        )
        Path.resolve = lambda path, **kwargs: (
            path if path in made_up else resolve(path, **kwargs)
        )

    def read(self, path):
        rules = self.data.get(path.name)

        if path == PROJECT / ".claude" / "settings.json" or not rules:
            return None, {}

        text = json.dumps({"permissions": rules})
        return text.encode(), json.loads(text)

    def open_project(self):
        with mock.patch("tkinter.filedialog.askdirectory", return_value=str(PROJECT)):
            self.app.open_project()

    # Pictures

    def settle(self, window):
        window.attributes("-topmost", True)

        for _ in range(8):
            self.app.applied_label.configure(text="")
            self.app.update()
            self.app.after(40)

    @staticmethod
    def grab(window):
        return ImageGrab.grab(window=user32.GetParent(window.winfo_id()))

    def shoot(self, name, window=None):
        window = window or self.app
        self.settle(window)
        self.grab(window).save(self.out / f"{name}.png")

    def spot(self, name, widget, window=None):
        window = window or self.app
        window.update()
        self.spots[name] = [
            widget.winfo_rootx() - window.winfo_rootx(),
            widget.winfo_rooty() - window.winfo_rooty(),
            widget.winfo_width(), widget.winfo_height()
        ]

    def finish(self):
        (self.out / "spots.json").write_text(json.dumps(self.spots, indent=1) + "\n")
        self.app.destroy()

    # Finding and using things

    def widgets(self, root=None):
        root = root or self.app
        yield root

        for child in root.winfo_children():
            yield from self.widgets(child)

    def find(self, text, root=None):
        for widget in self.widgets(root):
            if "text" in widget.keys() and widget.winfo_viewable() \
                    and text in str(widget.cget("text")):
                return widget

        raise LookupError(text)

    def choices(self, option, root=None):
        return next(
            widget for widget in self.widgets(root)
            if widget.winfo_class() == "TCombobox" and widget.winfo_viewable()
            and option in widget.cget("values")
        )

    def dropdown(self, name, box, window=None):
        """Picture an open list of choices, which is a window of its own."""

        window = window or self.app
        self.settle(window)
        picture = self.grab(window)
        box.tk.call("ttk::combobox::Post", box)
        self.settle(window)
        popup = str(box.tk.call("ttk::combobox::PopdownWindow", box))
        x = int(box.tk.call("winfo", "rootx", popup)) - window.winfo_rootx()
        y = int(box.tk.call("winfo", "rooty", popup)) - window.winfo_rooty()
        handle = int(str(box.tk.call("winfo", "id", popup)), 16)
        part = ImageGrab.grab(window=user32.GetParent(handle) or handle)
        picture.paste(part, (x, y))
        picture.save(self.out / f"{name}.png")
        self.spots[name] = [x, y, part.width, part.height, len(box.cget("values"))]
        box.tk.call("ttk::combobox::Unpost", box)
        self.settle(window)

    def menu(self, name, title, entry):
        """Picture an open menu, and note where one of its entries is."""

        bar = self.app.menu_bar
        button = next(b for b in bar.buttons if b.cget("text") == title)
        self.settle(self.app)
        self.spot(title, button)
        picture = self.grab(self.app)
        menu = self.app.nametowidget(button.cget("menu"))

        def take():
            handle, area = user32.FindWindowW("#32768", None), wintypes.RECT()
            user32.GetWindowRect(handle, ctypes.byref(area))
            part = ImageGrab.grab(window=handle)
            x, y = area.left - self.app.winfo_rootx(), area.top - self.app.winfo_rooty()
            picture.paste(part, (x, y))
            picture.save(self.out / f"{name}.png")
            index = next(
                i for i in range(menu.index("end") + 1)
                if menu.type(i) != "separator" and entry in menu.entrycget(i, "label")
            )
            top = menu.yposition(index)
            self.spots[entry] = [x, y + top, part.width, 24]
            user32.EndMenu()

        middle = (button.winfo_rootx() + 5, button.winfo_rooty() + 5)

        with mock.patch.object(bar, "winfo_pointerxy", return_value=middle):
            self.app.after(500, take)
            self.app.tk.call("ttk::menubutton::Popdown", button)
            self.settle(self.app)

    def review(self, name, action):
        """Picture the window that an action opens, then cancel it."""

        def take():
            window = next(
                child for child in self.app.winfo_children()
                if child.winfo_class() == "Toplevel" and child.winfo_viewable()
            )
            self.shoot(name, window)
            self.spot("save", self.find("Save", window), window)
            window.destroy()

        self.app.after(900, take)
        action()

        for _ in range(35):
            self.app.update()
            self.app.after(40)

    def row(self, name, tree, item):
        tree.see(item)
        self.app.update()
        x, y, width, height = tree.bbox(item)
        self.spots[name] = [
            tree.winfo_rootx() - self.app.winfo_rootx() + x,
            tree.winfo_rooty() - self.app.winfo_rooty() + y, width, height
        ]

    def folder(self, name):
        return next(i for i, path in self.app.paths.items() if path == PROJECT / name)

    def check(self, name):
        item = self.folder(name)
        self.row(name, self.app.tree, item)
        self.app.tree.selection_set(item)
        self.app.set_checked(item, True)
        self.app.update_preview()

    def rules_tab(self):
        """Open the list of rules, and return its rows as {location: item}."""

        tabs = self.app.tabs
        columns = [
            x for x in range(tabs.winfo_width())
            if str(tabs.tk.call(tabs, "identify", "tab", x, 12)) == "1"
        ]
        self.spots["rules tab"] = [
            tabs.winfo_rootx() - self.app.winfo_rootx() + columns[0],
            tabs.winfo_rooty() - self.app.winfo_rooty(), len(columns), 24
        ]
        tabs.select(1)
        self.app.update()
        self.rules = next(
            widget for widget in self.widgets(self.app.overview)
            if widget.winfo_class() == "Treeview"
        )
        rows, waiting = {}, list(self.rules.get_children())

        while waiting:
            item = waiting.pop()
            rows[self.rules.item(item, "text").strip()] = item
            waiting += self.rules.get_children(item)

        return rows


def who_is_it_for(clip):
    studio = Studio(
        clip, ("photos", "private", "src", "tests"), ("package.json", "README.md"),
        {"deny": ["Read(/private/**)"], "allow": ["Read(/src/**)", "Edit(/src/**)"]}
    )
    app = studio.app
    studio.open_project()
    studio.shoot("1-personal")
    scope = studio.choices("Shared")
    studio.spot("scope", scope)
    studio.dropdown("2-menu", scope)
    scope.set("Shared")
    app.config.set("Shared")
    app.reload_settings()
    studio.shoot("3-shared")
    studio.check("private")
    studio.shoot("4-checked")
    read = studio.choices("Block")
    studio.spot("read", read)
    studio.dropdown("5-choices", read)
    app.read_action.set("Block")
    app.update_preview()
    studio.shoot("6-block")
    studio.spot("apply", app.apply_button)
    studio.review("7-review", app.apply_rules)
    studio.finish()


def ignored_allow(clip):
    studio = Studio(clip, everywhere={
        "deny": ["Read(//d/**)"], "allow": ["Read(//d/Photos/**)"]
    })
    studio.app.load_system()
    studio.shoot("1-files")
    rows = studio.rules_tab()
    studio.shoot("2-rules")
    block = next(item for name, item in rows.items() if name == "D:\\"
                 and not studio.rules.get_children(item))
    allow = next(item for name, item in rows.items() if "Photos" in name)
    studio.row("allow", studio.rules, allow)
    studio.row("block", studio.rules, block)
    studio.rules.selection_set(block)
    studio.shoot("3-selected")
    studio.spot("remove", studio.find("Remove selected rules"))
    studio.review("4-review", studio.app.remove_rules)
    studio.finish()


def look_dont_touch(clip):
    studio = Studio(
        clip, ("notes", "photos", "src"), ("package.json", "README.md"),
        {"allow": ["Read(/src/**)", "Edit(/src/**)"]}
    )
    app = studio.app
    studio.open_project()
    studio.shoot("1-files")
    studio.check("notes")
    studio.shoot("2-checked")
    button = studio.find("Block edits")
    studio.spot("block edits", button)
    button.invoke()
    studio.shoot("3-preset")
    studio.spot("apply", app.apply_button)
    studio.review("4-review", app.apply_rules)
    studio.data["settings.local.json"]["deny"] = ["Edit(/notes/**)"]
    studio.open_project()
    studio.shoot("5-saved")
    studio.row("saved", app.tree, studio.folder("notes"))
    studio.finish()


def no_rule(clip):
    studio = Studio(clip, everywhere={})
    app = studio.app
    app.load_system()
    studio.shoot("1-app")
    studio.menu("2-menu", "Settings", "General Claude")
    window = app.open_general_settings()
    studio.shoot("3-general", window)
    mode = studio.choices("Plan", window)
    studio.spot("mode", mode, window)
    studio.dropdown("4-modes", mode, window)
    studio.spot("review", studio.find("Review changes", window), window)
    print(mode.cget("values"))
    mode.set("Plan")
    mode.event_generate("<<ComboboxSelected>>")
    studio.shoot("5-plan", window)
    window.destroy()
    studio.finish()


def colors(clip):
    studio = Studio(
        clip, ("backups", "docs", "exports", "photos", "src", "src/api", "src/secrets"),
        (".env", "package.json", "README.md"),
        {"deny": ["Read(.env)", "Read(/backups/**)", "Edit(/docs/**)", "Read(/src/secrets/**)"],
         "ask": ["Read(/exports/**)", "Edit(/exports/**)"],
         "allow": ["Read(/README.md)", "Edit(/README.md)"]}
    )
    app = studio.app
    studio.open_project()
    studio.shoot("1-files")

    for name in ("backups", "docs", "exports", "photos", "src", "README.md"):
        studio.row(name, app.tree, studio.folder(name))

    item = studio.folder("docs")
    app.tree.selection_set(item)
    app.update_folder_summary()
    studio.shoot("2-docs")
    studio.finish()


def locked_out(clip):
    studio = Studio(clip, everywhere={"deny": ["Read(//c/**)"]})
    studio.app.load_system()
    studio.shoot("1-app")
    studio.menu("2-menu", "Permissions", "Apply recommended")
    studio.review("3-review", studio.app.apply_recommended_access)
    studio.finish()


def programs(clip):
    studio = Studio(clip, everywhere={})
    studio.app.load_system()
    window = studio.app.open_general_settings()
    studio.shoot("1-general", window)
    studio.spot("sandbox", studio.find("sandbox", window), window)
    studio.finish()


def mistake(clip):
    studio = Studio(
        clip, ("photos", "src", "tests"), ("package.json", "README.md"),
        {"deny": ["Read(/photos/**)"], "allow": ["Read(/src/**)", "Edit(/src/**)"]}
    )
    app = studio.app
    studio.open_project()
    studio.shoot("1-files")
    rows = studio.rules_tab()
    studio.shoot("2-rules")
    rule = next(item for name, item in rows.items() if "photos" in name)
    studio.row("rule", studio.rules, rule)
    studio.rules.selection_set(rule)
    studio.shoot("3-selected")
    studio.spot("remove", studio.find("Remove selected rules"))
    studio.review("4-review", app.remove_rules)
    studio.data["settings.local.json"].pop("deny")
    app.reload_settings()
    app.tabs.select(0)
    studio.shoot("5-fixed")
    studio.row("photos", app.tree, studio.folder("photos"))
    studio.finish()


CLIPS = {
    "who-is-it-for": who_is_it_for, "ignored-allow": ignored_allow,
    "look-dont-touch": look_dont_touch, "no-rule": no_rule, "colors": colors,
    "locked-out": locked_out, "programs": programs, "mistake": mistake
}

if __name__ == "__main__":
    CLIPS[sys.argv[1]](sys.argv[1])
