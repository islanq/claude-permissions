"""Light and dark appearance for the Tkinter interface."""

import ctypes
import json
import os
import sys
import tkinter as tk

from tkinter import scrolledtext, ttk

from claude_rules import user_folder


# Fonts that come with each system. Tk quietly substitutes missing ones.
if os.name == "nt":
    UI_FONT, MONO_FONT = "Segoe UI", "Consolas"
    MINIMUM_SIZE = (1040, 740)
else:
    if sys.platform == "darwin":
        UI_FONT, MONO_FONT = "Helvetica Neue", "Menlo"
    else:
        UI_FONT, MONO_FONT = "DejaVu Sans", "DejaVu Sans Mono"

    # The usual fonts are wider and taller than on Windows.
    MINIMUM_SIZE = (1240, 800)

THEMES = ("System", "Light", "Dark")

# How the rules list shows each permission: whole rows or a small marker.
RULE_COLORS = ("Rows", "Markers")

# Allowed values for each saved preference. The first is the default.
PREFERENCES = {"theme": THEMES, "rule_colors": RULE_COLORS}

LIGHT = {
    "dark": False,
    "window": "#F0F0F0",
    "field": "#FFFFFF",
    "text": "#000000",
    "muted": "#5B6472",
    "accent": "#185ABD",
    "border": "#C4C8CE",
    "button": "#E3E5E8",
    "hover": "#D5D9DE",
    "selected": "#0A64C2",
    "selected_text": "#FFFFFF",
    "deny": "#B42318",
    "ask": "#8A5700",
    "allow": "#087443",
}

DARK = {
    "dark": True,
    "window": "#1F2227",
    "field": "#17191D",
    "text": "#E6E8EB",
    "muted": "#A0A7B2",
    "accent": "#7DB4FF",
    "border": "#3D434C",
    "button": "#2F343B",
    "hover": "#3B424B",
    "selected": "#2A5EA8",
    "selected_text": "#FFFFFF",
    "deny": "#FF8A80",
    "ask": "#F2C14E",
    "allow": "#6FD69B",
}

# Text and tree tags, mapped to the palette colour each one uses.
TAG_COLORS = {
    "deny": "deny",
    "ask": "ask",
    "allow": "allow",
    "removed": "deny",
    "warning": "ask",
    "added": "allow",
    "drive": "accent",
    "group": "accent",
}


class ScrolledText(scrolledtext.ScrolledText):
    """The standard widget with a scrollbar that follows the theme."""

    def __init__(self, master=None, **options):
        super().__init__(master, **options)

        self.vbar.destroy()
        self.vbar = ttk.Scrollbar(self.frame, command=self.yview)

        # self.pack() places the frame, so call the Text's own methods to
        # put the scrollbar first. It then stays visible when space is short.
        tk.Pack.pack_forget(self)
        self.vbar.pack(side="right", fill="y")
        tk.Pack.pack_configure(self, side="left", fill="both", expand=True)
        self.configure(yscrollcommand=self.vbar.set)


def preference_path():
    return user_folder() / "permission-manager.json"


def load_preferences():
    """Return every preference, using defaults for missing or bad values."""

    try:
        saved = json.loads(preference_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        saved = {}

    if not isinstance(saved, dict):
        saved = {}

    return {
        name: saved.get(name) if saved.get(name) in allowed else allowed[0]
        for name, allowed in PREFERENCES.items()
    }


def save_preference(name, value):
    path = preference_path()
    preferences = {**load_preferences(), name: value}

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(preferences) + "\n", encoding="utf-8")


def system_is_dark():
    if os.name != "nt":
        return False

    import winreg

    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
        ) as key:
            return winreg.QueryValueEx(key, "AppsUseLightTheme")[0] == 0
    except OSError:
        return False


def palette_for(theme):
    dark = system_is_dark() if theme == "System" else theme == "Dark"
    return DARK if dark else LIGHT


def apply_theme(root, palette):
    """Style the whole application. Safe to call again to switch."""

    style = ttk.Style(root)

    # The native Windows theme ignores custom colours, so dark uses clam.
    native = not palette["dark"] and "vista" in style.theme_names()
    style.theme_use("vista" if native else "clam")

    if not native:
        _style_clam(style, palette)

    style.configure("Treeview", rowheight=25)
    style.configure("Title.TLabel", font=(UI_FONT, 16, "bold"))
    style.configure("Heading.TLabel", font=(UI_FONT, 10, "bold"))

    # A button, so that links also work from the keyboard.
    style.layout("Link.TButton", [("Button.focus", {"children": [
        ("Button.label", {"sticky": "nswe"})
    ]})])
    style.configure(
        "Link.TButton", font=(UI_FONT, 9, "underline"), padding=0, width=-1,
        foreground=palette["accent"]
    )
    style.map("Link.TButton", foreground=[("active", palette["text"])])

    if not native:
        style.configure("Link.TButton", background=palette["window"])
        style.map(
            "Link.TButton", background=[("active", palette["window"])]
        )

    style.configure("Line.TFrame", background=palette["border"])
    style.configure("Muted.TLabel", foreground=palette["muted"])
    style.configure("Accent.TLabel", foreground=palette["accent"])

    for action in ("deny", "ask", "allow"):
        style.configure(
            f"{action.title()}.TLabel", foreground=palette[action]
        )

    style_widgets(root, palette)


def keep_controls_visible(split, controls, padding):
    """Widen the left pane when its buttons do not fit after a resize."""

    def adjust():
        needed = controls.winfo_reqwidth() + 2 * padding

        if split.winfo_exists() and split.sashpos(0) < needed:
            split.sashpos(0, needed)

    split.bind("<Configure>", lambda event: split.after_idle(adjust))


def checkbox_images(root, palette):
    """Draw the tree's checkboxes as {checked: image}."""

    size = 15
    tick = [(3, 7), (4, 8), (5, 9), (6, 10), (7, 9), (8, 8), (9, 7),
            (10, 6), (11, 5)]
    images = {}

    for checked in (False, True):
        # The extra width separates the box from the label.
        image = tk.PhotoImage(master=root, width=size + 5, height=size)
        edge = palette["selected_text" if checked else "muted"]
        fill = palette["selected"] if checked else palette["field"]

        image.put(edge, to=(0, 0, size, size))
        image.put(fill, to=(1, 1, size - 1, size - 1))

        if checked:
            for x, y in tick:
                image.put(
                    palette["selected_text"], to=(x, y - 1, x + 1, y + 1)
                )

        images[checked] = image

    return images


def marker_images(root, palette):
    """Draw a small coloured square for each permission."""

    images = {}

    for action in ("deny", "ask", "allow"):
        # The extra width separates the marker from the label.
        images[action] = tk.PhotoImage(master=root, width=16, height=12)
        images[action].put(palette[action], to=(0, 1, 10, 11))

    return images


def _style_clam(style, palette):
    window, field, text = (
        palette["window"], palette["field"], palette["text"]
    )
    border, button, hover = (
        palette["border"], palette["button"], palette["hover"]
    )
    selected = [("selected", palette["selected"])]
    selected_text = [("selected", palette["selected_text"])]

    style.configure(
        ".",
        background=window,
        foreground=text,
        fieldbackground=field,
        troughcolor=field,
        bordercolor=border,
        lightcolor=border,
        darkcolor=border,
        arrowcolor=text,
        insertcolor=text,
        focuscolor=palette["accent"],
        selectbackground=palette["selected"],
        selectforeground=palette["selected_text"]
    )
    style.map(".", foreground=[("disabled", palette["muted"])])

    for name in ("TButton", "TMenubutton", "TScrollbar", "TCombobox"):
        style.configure(name, background=button)
        style.map(name, background=[("active", hover)])

    style.configure("TButton", padding=4)
    style.configure(
        "TMenubutton", background=window, relief="flat", width=0
    )

    style.map(
        "TCombobox",
        background=[("active", hover)],
        fieldbackground=[("readonly", field)],
        foreground=[("readonly", text)],
        selectbackground=[("readonly", field)],
        selectforeground=[("readonly", text)]
    )

    style.configure(
        "TCheckbutton", indicatorbackground=field, indicatorforeground=text
    )
    style.map(
        "TCheckbutton",
        background=[("active", window)],
        indicatorbackground=selected,
        indicatorforeground=selected_text
    )

    style.configure("Treeview", background=field, foreground=text)
    style.map("Treeview", background=selected, foreground=selected_text)
    style.configure("Treeview.Heading", background=button)
    style.map("Treeview.Heading", background=[("active", hover)])

    style.configure("TNotebook.Tab", background=button, padding=(6, 4))
    style.map("TNotebook.Tab", background=[("selected", window)])


def style_widgets(widget, palette):
    """Colour the classic Tk widgets that ttk styles do not reach."""

    if isinstance(widget, (tk.Tk, tk.Toplevel)):
        widget.configure(background=palette["window"])
        _style_title_bar(widget, palette["dark"])

    elif isinstance(widget, tk.Text):
        widget.configure(
            background=palette["field"],
            foreground=palette["text"],
            insertbackground=palette["text"],
            selectbackground=palette["selected"],
            selectforeground=palette["selected_text"],
            highlightthickness=0,
            relief="flat"
        )

        # The frame around the text acts as its border.
        widget.frame.configure(background=palette["border"], padx=1, pady=1)

    elif isinstance(widget, tk.Canvas):
        widget.configure(background=palette["window"])

    elif isinstance(widget, tk.Menu):
        widget.configure(
            background=palette["field"],
            foreground=palette["text"],
            activebackground=palette["selected"],
            activeforeground=palette["selected_text"],
            selectcolor=palette["text"]
        )

    elif isinstance(widget, ttk.Combobox):
        popup = widget.tk.call("ttk::combobox::PopdownWindow", widget)
        choices = f"{popup}.f.l"

        # Tk 9 on macOS opens a native menu, which has no list to color.
        if int(widget.tk.call("winfo", "exists", choices)):
            widget.tk.call(
                choices, "configure",
                "-background", palette["field"],
                "-foreground", palette["text"],
                "-selectbackground", palette["selected"],
                "-selectforeground", palette["selected_text"]
            )

    if isinstance(widget, (tk.Text, ttk.Treeview)):
        for tag, color in TAG_COLORS.items():
            widget.tag_configure(tag, foreground=palette[color])

    for child in widget.winfo_children():
        style_widgets(child, palette)


def _style_title_bar(window, dark):
    if os.name != "nt":
        return

    window.update_idletasks()

    use_dark = ctypes.c_int(dark)
    handle = ctypes.c_void_p(
        ctypes.windll.user32.GetParent(window.winfo_id())
    )

    # 20 is DWMWA_USE_IMMERSIVE_DARK_MODE. Older Windows ignores it.
    ctypes.windll.dwmapi.DwmSetWindowAttribute(
        handle, 20, ctypes.byref(use_dark), ctypes.sizeof(use_dark)
    )
