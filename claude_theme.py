"""Light and dark appearance for the Tkinter interface."""

import ctypes
import json
import math
import os
import sys
import tkinter as tk

from tkinter import font, scrolledtext, ttk

import claude_icons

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

# The font size of normal text, which MINIMUM_SIZE is meant for.
NORMAL_TEXT = {"win32": 9, "darwin": 13}.get(sys.platform, 10)

# Room for the window's own frame and the taskbar.
SCREEN_MARGIN = (16, 80)

THEMES = ("System", "Light", "Dark")

# How the rules list shows each permission: whole rows or a small marker.
RULE_COLORS = ("Rows", "Markers")

# Allowed values for each saved preference. The first is the default.
PREFERENCES = {
    "theme": THEMES, "rule_colors": RULE_COLORS,
    "records_notice": ("Show", "Hide"),
    "restart_reminder": ("On", "Off")
}

LIGHT = {
    "dark": False,
    "window": "#F0F0F0",
    "field": "#FFFFFF",
    "text": "#000000",
    "muted": "#5B6472",
    "accent": "#185ABD",
    "border": "#C4C8CE",
    "edge": "#767D87",
    "button": "#E3E5E8",
    "hover": "#D5D9DE",
    "selected": "#0A64C2",
    "primary_hover": "#084F9A",
    "selected_text": "#FFFFFF",
    "deny": "#B42318",
    "ask": "#8A5700",
    "allow": "#087443",
    "caution": "#F2C14E",
    "caution_hover": "#FFD269",
    "caution_text": "#1F1A00",
}

DARK = {
    "dark": True,
    "window": "#1F2227",
    "field": "#17191D",
    "text": "#E6E8EB",
    "muted": "#A0A7B2",
    "accent": "#7DB4FF",
    "border": "#3D434C",
    "edge": "#77808C",
    "button": "#2F343B",
    "hover": "#3B424B",
    "selected": "#2A5EA8",
    "primary_hover": "#3569B5",
    "selected_text": "#FFFFFF",
    "deny": "#FF8A80",
    "ask": "#F2C14E",
    "allow": "#6FD69B",
    "caution": "#F2C14E",
    "caution_hover": "#FFD269",
    "caution_text": "#1F1A00",
}

# Text and tree tags, mapped to the palette colour each one uses.
TAG_COLORS = {
    "deny": "deny",
    "ask": "ask",
    "allow": "allow",
    "warning": "ask",
    "skipped": "muted",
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

    _style_controls(root, style, palette, native)

    style.configure("Treeview", rowheight=25)
    style.configure("Title.TLabel", font=(UI_FONT, 16, "bold"))
    style.configure(
        "Context.TLabel", font=(UI_FONT, 20, "bold"),
        foreground=palette["accent"]
    )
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

    # "Page" links are inside a text, which has its own background.
    for name, color in (
        ("Link.TButton", "window"), ("Page.Link.TButton", "field")
    ):
        style.configure(name, background=palette[color])
        style.map(name, background=[("active", palette[color])])

    style.configure("Line.TFrame", background=palette["border"])
    style.configure("Muted.TLabel", foreground=palette["muted"])
    style.configure("Accent.TLabel", foreground=palette["accent"])

    for action in ("deny", "ask", "allow"):
        style.configure(
            f"{action.title()}.TLabel", foreground=palette[action]
        )

    # Something to look at before going on.
    style.configure(
        "Caution.TLabel", font=(UI_FONT, 12, "bold"),
        foreground=palette["ask"]
    )

    # Whether Claude uses the settings, below the app's name.
    for name in ("deny", "ask", "allow", "muted"):
        style.configure(
            f"{name.title()}Status.TLabel", foreground=palette[name],
            font=(UI_FONT, 10, "bold")
        )

    style_widgets(root, palette)


def minimum_size(root):
    """Return MINIMUM_SIZE, enlarged for larger text if the screen allows."""

    current = font.nametofont("TkDefaultFont", root)
    normal = current.copy()
    normal.configure(size=NORMAL_TEXT)
    sample = "The quick brown fox jumps over the lazy dog"

    growth = (
        current.measure(sample) / normal.measure(sample),
        current.metrics("linespace") / normal.metrics("linespace")
    )
    screen = (root.winfo_screenwidth(), root.winfo_screenheight())

    return tuple(
        max(usual, min(math.ceil(usual * factor), available - margin))
        for usual, factor, available, margin in zip(
            MINIMUM_SIZE, growth, screen, SCREEN_MARGIN
        )
    )


def centered(size, parent, screen):
    """Return (x, y) for a window over the middle of its parent.

    parent and screen are (x, y, width, height). The window stays on screen.
    """

    return tuple(
        max(start, min(
            place + (length - own) // 2, start + available - own
        ))
        for own, place, length, start, available in zip(
            size, parent[:2], parent[2:], screen[:2], screen[2:]
        )
    )


def open_centered(window):
    """Show a new window over the one that opened it.

    Otherwise the system puts it in a corner of the screen.
    """

    parent = window.master.winfo_toplevel()

    # Not visible until it is in place, so that it does not jump.
    window.withdraw()
    window.update_idletasks()

    # A size that was asked for only applies once the window is visible.
    asked = window.geometry().split("+")[0].split("x")
    size = [
        max(int(length), least) if int(length) > 1 else needed
        for length, least, needed in zip(
            asked, window.minsize(),
            (window.winfo_reqwidth(), window.winfo_reqheight())
        )
    ]

    # All screens together, because the app may be on any of them.
    screen = (
        window.winfo_vrootx(), window.winfo_vrooty(),
        window.winfo_vrootwidth() or window.winfo_screenwidth(),
        (window.winfo_vrootheight() or window.winfo_screenheight())
        - SCREEN_MARGIN[1]
    )
    place = (
        parent.winfo_rootx(), parent.winfo_rooty(),
        parent.winfo_width(), parent.winfo_height()
    ) if parent.winfo_viewable() else screen

    window.geometry("+{}+{}".format(*centered(size, place, screen)))
    window.deiconify()


def keep_controls_visible(split, controls, padding):
    """Widen the left pane when its buttons do not fit after a resize."""

    def adjust():
        needed = controls.winfo_reqwidth() + 2 * padding

        if split.winfo_exists() and split.sashpos(0) < needed:
            split.sashpos(0, needed)

    split.bind("<Configure>", lambda event: split.after_idle(adjust))


def set_window_icon(root):
    """Give this window and all later ones the app's own icon."""

    if os.name == "nt":
        # Otherwise the taskbar groups the app under Python, with its icon.
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            "claude-permission-manager"
        )

    images = [
        _image(root, claude_icons.app_icon(size))
        for size in claude_icons.WINDOW_SIZES
    ]
    root.iconphoto(True, *images)

    # Tk forgets images that Python no longer holds.
    return images


def _image(root, png):
    return tk.PhotoImage(master=root, data=png)


def checkbox_images(root, palette):
    """Draw the tree's checkboxes as {checked: image}."""

    return {
        checked: _image(root, claude_icons.check_box(palette, checked))
        for checked in (False, True)
    }


def marker_images(root, palette):
    """Draw the mark for each permission."""

    return {
        action: _image(root, claude_icons.access_mark(action, palette))
        for action in ("deny", "ask", "allow")
    }


class PrimaryButton(tk.Button):
    """A colored button, which turns yellow when there is a caution."""

    def __init__(self, parent, **options):
        # Native ttk buttons ignore colors. style_widgets() sets them.
        super().__init__(
            parent, font=(UI_FONT, 10, "bold"), relief="flat", borderwidth=0,
            highlightthickness=2, padx=18, pady=5, **options
        )
        self.palette = None
        self.caution = False

    def set_caution(self, caution):
        self.caution = caution

        if self.palette:
            self.recolor(self.palette)

    def recolor(self, palette):
        self.palette = palette
        back, hover, text = (
            ("caution", "caution_hover", "caution_text") if self.caution
            else ("selected", "primary_hover", "selected_text")
        )
        self.configure(
            background=palette[back],
            foreground=palette[text],
            activebackground=palette[hover],
            activeforeground=palette[text],
            disabledforeground=palette["muted"],
            highlightbackground=palette["window"],
            highlightcolor=palette["text"]
        )


def primary_button(parent, **options):
    """The one button that carries out what a screen is for."""

    return PrimaryButton(parent, **options)


def _control_images(palette):
    """Draw the controls that clam draws poorly, by name."""

    return {
        f"{name}-{'on' if on else 'off'}{'' if enabled else '-disabled'}":
            function(palette, on, enabled)
        for name, function in (
            ("check", claude_icons.check_box),
            ("radio", claude_icons.radio_button)
        )
        for on in (False, True) for enabled in (True, False)
    }


def _style_controls(root, style, palette, native):
    # The menus are plain words, as in other apps.
    style.layout("TMenubutton", [("Menubutton.focus", {
        "sticky": "nswe", "children": [("Menubutton.padding", {
            "sticky": "we", "children": [
                ("Menubutton.label", {"side": "left", "sticky": ""})
            ]
        })]
    })])
    style.configure("TMenubutton", padding=(8, 4), width=0)

    if native:
        # Windows draws good check boxes, but dated [+] signs in lists.
        if "Arrow.indicator" not in style.element_names():
            style.element_create(
                "Arrow.indicator", "from", "clam", "Treeitem.indicator"
            )

        style.layout("Treeview.Item", [("Treeitem.padding", {
            "sticky": "nswe", "children": [
                ("Arrow.indicator", {"side": "left", "sticky": ""}),
                ("Treeitem.image", {"side": "left", "sticky": ""}),
                ("Treeitem.text", {"side": "left", "sticky": ""})
            ]
        })])
        return

    # Elements belong to one ttk theme and cannot be replaced, so a change
    # between light and dark redraws the same images.
    images = root.__dict__.setdefault("control_images", {})

    for name, png in _control_images(palette).items():
        if name in images:
            images[name].configure(data=png)
        else:
            images[name] = _image(root, png)

    if "Drawn.check" not in style.element_names():
        for name in ("check", "radio"):
            style.element_create(
                f"Drawn.{name}", "image", images[f"{name}-off"],
                ("disabled", "selected", images[f"{name}-on-disabled"]),
                ("disabled", images[f"{name}-off-disabled"]),
                ("selected", images[f"{name}-on"]),
                sticky="w"
            )

    for widget, name in (
        ("TCheckbutton", "check"), ("TRadiobutton", "radio")
    ):
        prefix = widget.removeprefix("T")
        style.layout(widget, [(f"{prefix}.padding", {
            "sticky": "nswe", "children": [
                (f"Drawn.{name}", {"side": "left", "sticky": ""}),
                (f"{prefix}.focus", {
                    "side": "left", "sticky": "w",
                    "children": [(f"{prefix}.label", {"sticky": "nswe"})]
                })
            ]
        })])
        style.map(widget, background=[("active", palette["window"])])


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
        lightcolor=window,
        darkcolor=window,
        arrowcolor=text,
        insertcolor=text,
        focuscolor=palette["accent"],
        selectbackground=palette["selected"],
        selectforeground=palette["selected_text"]
    )
    style.map(".", foreground=[("disabled", palette["muted"])])

    for name in ("TButton", "TMenubutton", "TScrollbar", "TCombobox"):
        style.configure(
            name, background=button, lightcolor=button, darkcolor=button
        )
        style.map(name, background=[("active", hover)])

    style.configure("TButton", padding=4)
    style.configure("TScrollbar", gripcount=0)
    style.configure("TMenubutton", background=window)

    # Fields need a clear edge, because their color is close to the window.
    for name in ("TEntry", "TCombobox"):
        style.configure(name, bordercolor=palette["edge"])
        style.map(
            name, bordercolor=[("focus", palette["accent"])],
            lightcolor=[("focus", palette["accent"])]
        )

    style.map(
        "TCombobox",
        background=[("active", hover)],
        fieldbackground=[("readonly", field)],
        foreground=[("readonly", text)],
        selectbackground=[("readonly", field)],
        selectforeground=[("readonly", text)]
    )

    style.configure("Treeview", background=field, foreground=text)
    style.map("Treeview", background=selected, foreground=selected_text)
    style.configure("Treeview.Heading", background=button)
    style.map("Treeview.Heading", background=[("active", hover)])

    style.configure("TNotebook.Tab", background=button, padding=(6, 4))
    style.map(
        "TNotebook.Tab",
        background=[("selected", window), ("active", hover)],
        lightcolor=[("selected", window), ("", button)],
        bordercolor=[("", border)]
    )


def style_widgets(widget, palette):
    """Colour the classic Tk widgets that ttk styles do not reach."""

    # Some widgets do this themselves, such as diagrams.
    if hasattr(widget, "recolor"):
        widget.recolor(palette)

    elif isinstance(widget, (tk.Tk, tk.Toplevel)):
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
