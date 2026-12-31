"""The app's own icon, marks and check boxes, and how readable colors are."""

import struct
import tkinter as tk
import unittest

from tkinter import ttk

import claude_icons

from claude_theme import DARK, LIGHT
from tests.helpers import AppTestCase


def luminance(color):
    parts = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [
        p / 12.92 if p <= 0.04045 else ((p + 0.055) / 1.055) ** 2.4
        for p in parts
    ]
    return sum(w * p for w, p in zip((0.2126, 0.7152, 0.0722), linear))


def contrast(first, second):
    high, low = sorted((luminance(first), luminance(second)), reverse=True)
    return (high + 0.05) / (low + 0.05)


class Colors(unittest.TestCase):

    def test_text_and_controls_are_readable(self):
        text = [
            ("text", "window"), ("text", "field"), ("text", "button"),
            ("muted", "window"), ("muted", "field"), ("accent", "window"),
            ("accent", "field"), ("selected_text", "selected"),
            ("selected_text", "primary_hover"),
            *((action, "field") for action in ("deny", "ask", "allow")),
            *((action, "window") for action in ("deny", "ask", "allow")),
        ]
        controls = [("edge", "window"), ("edge", "field")]

        for palette in (LIGHT, DARK):
            for pairs, needed in ((text, 4.5), (controls, 3)):
                for front, back in pairs:
                    with self.subTest(front, back=back, dark=palette["dark"]):
                        self.assertGreaterEqual(
                            contrast(palette[front], palette[back]), needed
                        )


class Drawing(unittest.TestCase):

    def test_images_are_valid_png_files_of_the_right_size(self):
        data = claude_icons.app_icon(32)
        self.assertTrue(data.startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertEqual(struct.unpack(">II", data[16:24]), (32, 32))

    def test_marks_differ_in_shape_and_not_only_in_color(self):
        plain = dict.fromkeys(("deny", "ask", "allow", "border"), "#808080")
        plain["border"] = "#202020"
        marks = {
            claude_icons.access_mark(action, plain)
            for action in ("deny", "ask", "allow")
        }
        self.assertEqual(len(marks), 3)


class Icons(AppTestCase):

    def test_every_window_uses_the_apps_own_icon(self):
        app = self.open_app()
        self.assertTrue(app.window_icons)
        self.assertEqual(
            sorted(image.width() for image in app.window_icons),
            sorted(claude_icons.WINDOW_SIZES)
        )

    def test_drawn_controls_survive_theme_changes(self):
        app = self.open_app()
        style = ttk.Style(app)

        for theme in ("Dark", "Light", "Dark", "Light"):
            app.set_theme(theme)
            self.assertNotIn(
                "indicator", str(style.layout("TMenubutton")).lower()
            )

        app.set_theme("Dark")

        for name in ("TCheckbutton", "TRadiobutton"):
            self.assertIn("Drawn", str(style.layout(name)))

    def test_folders_still_open_with_the_arrow(self):
        (self.project / "src").mkdir()
        app = self.open_app()
        app.deiconify()
        app.update()

        root = app.tree.get_children()[0]
        x, y, _, height = app.tree.bbox(root)
        element = app.tree.identify_element(x + 9, y + height // 2)
        self.assertTrue(element.endswith("indicator"), element)

    def test_main_buttons_stand_out_and_follow_the_theme(self):
        app = self.open_app()

        for theme, palette in (("Dark", DARK), ("Light", LIGHT)):
            app.set_theme(theme)

            for button in (app.apply_button, app.type_apply_button):
                self.assertIsInstance(button, tk.Button)
                self.assertEqual(
                    str(button.cget("background")), palette["selected"]
                )
