import re
import unittest

from pathlib import Path
from unittest import mock

from claude_diagrams import DIAGRAMS
from claude_help import SOURCES, TOPICS, VIDEOS, parse_line
from claude_theme import DARK, LIGHT
from tests.helpers import AppTestCase


class Menus(AppTestCase):

    def setUp(self):
        super().setUp()
        self.app = self.open_app(project=False)
        self.app.deiconify()
        self.app.update()

        self.bar = self.app.menu_bar
        self.buttons = {
            button.cget("text"): button for button in self.bar.buttons
        }
        self.pointer = (0, 0)
        self.opened = []

        # The real mouse stays where the user left it.
        patcher = mock.patch.object(
            self.bar, "winfo_pointerxy", side_effect=lambda: self.pointer
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def point_at(self, name):
        button = self.buttons[name]
        self.pointer = (
            button.winfo_rootx() + button.winfo_width() // 2,
            button.winfo_rooty() + button.winfo_height() // 2
        )

    def open_and_move(self, *names):
        """Open the first menu, move over the others, then close."""

        for button in self.bar.buttons:
            self.app.nametowidget(button.cget("menu")).configure(
                postcommand=lambda button=button: (
                    self.opened.append(button.cget("text")),
                    self.bar.follow(button)
                )
            )

        self.point_at(names[0])

        for step, name in enumerate(names[1:], 1):
            self.app.after(300 * step, self.point_at, name)

        self.app.after(300 * len(names), self.bar.close)
        self.app.after(300 * len(names) + 200, self.app.quit)
        self.app.after(
            1, self.app.tk.call, "ttk::menubutton::Popdown",
            self.buttons[names[0]]
        )
        self.app.mainloop()

    def test_an_open_menu_follows_the_mouse(self):
        self.open_and_move("File", "Permissions", "Settings", "File")
        self.assertEqual(
            self.opened, ["File", "Permissions", "Settings", "File"]
        )
        self.assertIsNone(self.bar.shown)

    def test_staying_on_the_same_menu_opens_nothing_else(self):
        self.open_and_move("View", "View")
        self.assertEqual(self.opened, ["View"])

    def test_hovering_opens_nothing_while_the_menus_are_closed(self):
        self.point_at("Help")
        self.app.after(200, self.app.quit)
        self.app.mainloop()
        self.assertIsNone(self.bar.shown)


class Sources(unittest.TestCase):

    def test_every_topic_with_facts_about_claude_code_cites_the_docs(self):
        used = set()

        for topic in TOPICS:
            keys = {
                key for line in topic.text.splitlines()
                for key in parse_line(line).sources
            }
            self.assertTrue(keys, topic.title)
            used |= keys

        self.assertEqual(used, set(SOURCES))

    def test_sources_point_at_a_section_of_the_official_docs(self):
        for title, url in SOURCES.values():
            self.assertTrue(title)
            self.assertRegex(
                url, r"^https://code\.claude\.com/docs/en/[a-z-]+#[a-z0-9-]+$"
            )

    def test_every_diagram_is_shown_somewhere(self):
        shown = re.findall(
            r"^\[diagram: (\w+)\]$",
            "\n".join(topic.text for topic in TOPICS), re.MULTILINE
        )
        self.assertEqual(sorted(shown), sorted(DIAGRAMS))


class Videos(unittest.TestCase):

    def test_every_video_is_shown_in_one_place(self):
        shown = [
            parse_line(line).video for topic in TOPICS
            for line in topic.text.splitlines() if parse_line(line).video
        ]
        self.assertEqual(sorted(shown), sorted(VIDEOS))

    def test_the_readme_lists_the_same_videos(self):
        readme = Path(__file__).parents[1] / "README.md"
        listed = re.findall(
            r"^\| \[(.+)\]\((.+\.mp4)\) \| (\d:\d\d) \|",
            readme.read_text(encoding="utf-8"), re.MULTILINE
        )
        self.assertEqual(sorted(listed), sorted(
            (video.title, video.url, video.length)
            for video in VIDEOS.values()
        ))


class HelpPages(AppTestCase):

    def open_topic(self, title):
        app = self.open_app(project=False)
        app.deiconify()
        window = app.open_help(title)
        app.update()
        return app, window.view

    def test_source_links_open_the_section_they_name(self):
        app, view = self.open_topic("Which rule wins")
        links = [
            child for child in view.text.winfo_children()
            if child.winfo_class() == "TButton"
            and not child.cget("text").startswith("\u25b6")
        ]
        self.assertTrue(links)

        with mock.patch("webbrowser.open") as browser:
            links[0].invoke()

        self.assertIn(browser.call_args[0][0], [
            url for _, url in SOURCES.values()
        ])
        self.assertNotIn("[[", view.text.get("1.0", "end"))

    def test_video_links_open_the_video(self):
        app, view = self.open_topic("Permission modes")
        links = [
            child for child in view.text.winfo_children()
            if child.winfo_class() == "TButton"
            and child.cget("text").startswith("\u25b6 Watch")
        ]
        self.assertEqual(len(links), 1)

        with mock.patch("webbrowser.open") as browser:
            links[0].invoke()

        browser.assert_called_once_with(VIDEOS["no-rule"].url)
        self.assertNotIn("[video", view.text.get("1.0", "end"))

    def test_diagrams_fit_and_follow_the_theme(self):
        app, view = self.open_topic("Which settings file wins")

        for theme, palette in (("Dark", DARK), ("Light", LIGHT)):
            app.set_theme(theme)
            app.update()
            diagrams = [
                child for child in view.text.winfo_children()
                if child.winfo_class() == "Canvas"
            ]
            self.assertEqual(len(diagrams), len(DIAGRAMS))

            for diagram in diagrams:
                self.assertEqual(
                    str(diagram.cget("background")), palette["field"]
                )
                left, top, right, bottom = diagram.bbox("all")
                # Tk counts a margin of one pixel around each shape.
                self.assertGreaterEqual(min(left, top), -1)
                self.assertLessEqual(right, diagram.winfo_reqwidth() + 1)
                self.assertLessEqual(bottom, diagram.winfo_reqheight())
                self.assertLessEqual(
                    diagram.winfo_reqwidth(), view.text.winfo_width()
                )


if __name__ == "__main__":
    unittest.main()
