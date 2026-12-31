"""A menu bar that follows the theme and works like a native one."""

import ctypes
import os
import tkinter as tk

from ctypes import wintypes
from tkinter import ttk


# Fast enough to feel instant, in milliseconds.
CHECK_EVERY = 30

POPUP_MENU_OPEN = 0x10


class GuiThreadInfo(ctypes.Structure):
    """GUITHREADINFO, which says whether a native menu is open."""

    _fields_ = [
        ("size", wintypes.DWORD), ("flags", wintypes.DWORD),
        *((name, wintypes.HWND) for name in (
            "active", "focus", "capture", "menu_owner", "move_size", "caret"
        )),
        ("caret_area", wintypes.RECT)
    ]


class MenuBar(ttk.Frame):
    """Menu buttons. While one menu is open, the mouse opens the others.

    An open menu takes all mouse events, so the bar checks where the mouse
    is instead of waiting for them.
    """

    def __init__(self, parent):
        # The native Windows menu bar cannot be dark, so use buttons.
        super().__init__(parent, padding=(10, 4, 10, 0))

        self.buttons = []
        self.shown = None
        self.timer = None

    def add(self, label):
        button = ttk.Menubutton(self, text=label)
        button.pack(side="left")
        self.buttons.append(button)

        menu = tk.Menu(
            button, tearoff=False, postcommand=lambda: self.follow(button)
        )
        button.configure(menu=menu)
        return menu

    def follow(self, button):
        """Watch the mouse from the moment this button's menu opens."""

        if self.timer:
            self.after_cancel(self.timer)

        self.shown = button
        self.timer = self.after(CHECK_EVERY, self.check)

    def check(self):
        self.timer = None

        if not self.is_open():
            self.shown = None
            return

        button = self.button_under_mouse()

        if button and button is not self.shown and self.close():
            self.after(1, self.open, button)
            return

        self.timer = self.after(CHECK_EVERY, self.check)

    def open(self, button):
        # Windows can show only one menu, so wait until the last is gone.
        if self.is_open():
            self.after(1, self.open, button)
            return

        self.shown.state(["!active", "!pressed"])
        button.state(["active"])
        self.tk.call("ttk::menubutton::Popdown", button)

    def close(self):
        """Close the open menu. Return False while that is not possible."""

        if os.name == "nt":
            return bool(ctypes.windll.user32.EndMenu())

        # Tk still tracks the click that opened the menu.
        if self.getint(self.getvar("ttk::menubutton::State(pulldown)")):
            return False

        self.tk.call("tk::MenuUnpost", "")
        return True

    def is_open(self):
        if self.shown is None:
            return False

        if os.name != "nt":
            return self.nametowidget(self.shown.cget("menu")).winfo_ismapped()

        info = GuiThreadInfo(size=ctypes.sizeof(GuiThreadInfo))
        user32 = ctypes.windll.user32
        thread = ctypes.windll.kernel32.GetCurrentThreadId()
        user32.GetGUIThreadInfo(thread, ctypes.byref(info))
        return bool(info.flags & POPUP_MENU_OPEN)

    def button_under_mouse(self):
        x, y = self.winfo_pointerxy()

        for button in self.buttons:
            left, top = button.winfo_rootx(), button.winfo_rooty()

            if (
                left <= x < left + button.winfo_width()
                and top <= y < top + button.winfo_height()
            ):
                return button

        return None
