"""The file tree shows each item's permissions before it is clicked."""

import unittest

from claude_rules import BLOCK_READS, BLOCK_WRITES, absolute_location
from tests.helpers import AppTestCase
from tests.test_links import make_link


class TreeStatus(AppTestCase):

    def setUp(self):
        super().setUp()

        for name in ("src", "docs", "keys"):
            (self.project / name).mkdir()

        (self.project / ".env").touch()
        (self.project / "a.txt").touch()

    def status(self, app, name):
        """Return the color and the word for an item in the project."""

        path = self.project / name if isinstance(name, str) else name
        item = self.find_item(app, path)
        tags = app.tree.item(item, "tags")
        return (
            tags[0] if tags else "", app.tree.set(item, "status")
        )

    def open_with(self, **permissions):
        self.write_settings(self.project, permissions, "settings.local.json")
        return self.open_app()

    def test_each_permission(self):
        app = self.open_with(
            deny=["Read(/keys/**)", "Edit(/docs/**)"],
            ask=["Edit(/a.txt)"], allow=["Read(/src/**)", "Edit(/src/**)"]
        )
        self.assertEqual(self.status(app, "keys"), ("deny", "Blocked"))
        self.assertEqual(self.status(app, "docs"), ("deny", "Edits blocked"))
        self.assertEqual(self.status(app, "a.txt"), ("ask", "Edits ask first"))
        self.assertEqual(self.status(app, "src"), ("allow", "Allowed"))
        self.assertEqual(self.status(app, ".env"), ("", ""))

    def test_only_reading_or_editing_is_allowed(self):
        app = self.open_with(allow=["Read(/src/**)", "Edit(/docs/**)"])
        self.assertEqual(self.status(app, "src"), ("allow", "Read allowed"))
        self.assertEqual(self.status(app, "docs"), ("allow", "Edits allowed"))

    def test_other_rules_inside_a_folder(self):
        app = self.open_with(
            deny=["Read(/src/private/**)", "Read(.env)", "Read(//**/*.pem)"],
            allow=["Read(/src/**)", "Edit(/src/**)"]
        )
        self.assertEqual(self.status(app, "src"), ("allow", "Allowed, mixed"))
        self.assertEqual(
            self.status(app, self.project), ("", "Rules inside")
        )

        # A name that could be anywhere says nothing about each folder.
        self.assertEqual(self.status(app, "docs"), ("", ""))
        self.assertEqual(self.status(app, ".env"), ("deny", "Blocked"))

    def test_every_settings_file_counts(self):
        self.write_settings(
            self.home, {"deny": [f"Read({absolute_location(self.project)}"
                                 "/src/**)"]}
        )
        app = self.open_with(allow=["Read(/src/**)"])
        self.assertEqual(self.status(app, "src"), ("deny", "Blocked"))

    def test_it_follows_a_saved_change(self):
        app = self.open_app()
        self.check(app, self.project / "src")
        app.read_action.set("Block")
        app.apply_rules()
        self.assertEqual(self.status(app, "src"), ("", ""))
        app.review.save()
        self.assertEqual(self.status(app, "src"), ("deny", "Blocked"))

    def test_folders_that_are_opened_later(self):
        (self.project / "src" / "deep").mkdir()
        app = self.open_with(deny=["Read(/src/deep/**)"])
        item = self.find_item(app, self.project / "src")
        app.tree.focus(item)
        app.expand_folder(None)
        self.assertEqual(self.status(app, "src/deep"), ("deny", "Blocked"))

    def test_added_paths(self):
        app = self.open_with(deny=["Read(/later/**)"])
        app.add_manual_path(str(self.project / "later"), True)
        self.assertEqual(self.status(app, "later"), ("deny", "Blocked"))

    def test_a_link_follows_the_real_place(self):
        private = self.home / "private"
        private.mkdir()
        make_link(self.project / "alias", private)
        place = absolute_location(private)
        app = self.open_with(allow=["Read(/alias/**)"])
        self.assertEqual(self.status(app, "alias"), ("", ""))
        app = self.open_with(
            allow=["Read(/alias/**)"], deny=[f"Read({place}/**)"]
        )
        self.assertEqual(self.status(app, "alias"), ("deny", "Blocked"))

    def test_settings_that_block_other_places(self):
        other = self.home / "other"
        other.mkdir()
        rule = f"Read({absolute_location(other)}/**)"

        for setting, expected in (
            (BLOCK_READS, ("deny", "Blocked")),
            (BLOCK_WRITES, ("deny", "Edits blocked"))
        ):
            with self.subTest(setting):
                app = self.open_with(**{setting: True, "allow": [rule]})
                app.add_manual_path(str(other), True)
                self.assertEqual(self.status(app, other), expected)
                self.assertEqual(self.status(app, "src"), ("", ""))

        # Each folder could be a project of its own there.
        self.write_settings(self.home, {BLOCK_READS: True, "allow": [rule]})
        app = self.open_app()
        app.load_system()
        app.add_manual_path(str(other), True)
        self.assertEqual(self.status(app, other), ("", "Project only"))

    def test_a_long_path_leaves_room_for_the_rule_preview(self):
        deep = self.project / ("a" * 40) / ("b" * 40)
        deep.mkdir(parents=True)
        place = deep.relative_to(self.project).as_posix()
        app = self.open_with(allow=[f"Read(/{place}/**)"])
        app.add_manual_path(str(deep), True)
        app.update()
        text = app.folder_summary.read_text.get()
        self.assertLess(len(text), 90)
        self.assertIn("…", text)

    def test_drives_keep_their_color_without_rules(self):
        app = self.open_app()
        item = next(i for i, p in app.paths.items() if p == self.home)
        self.assertEqual(app.tree.item(item, "tags"), ("drive",))


if __name__ == "__main__":
    unittest.main()
