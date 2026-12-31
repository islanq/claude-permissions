import os
import string
import unittest

from pathlib import Path
from unittest import mock

from tests.helpers import AppTestCase


def unused_location():
    """Return a drive or mount point that does not exist here."""

    if os.name != "nt":
        return Path("/mnt/not-connected")

    from claude_drives import SystemPermissionManager

    used = {path.drive for path in SystemPermissionManager.available_drives()}
    letter = next(
        letter for letter in reversed(string.ascii_uppercase)
        if f"{letter}:" not in used
    )
    return Path(f"{letter}:\\")


class Checkboxes(AppTestCase):

    def setUp(self):
        super().setUp()
        (self.project / "a").mkdir()
        (self.project / "b").mkdir()

    def test_only_ticked_rows_are_targets(self):
        app = self.open_app()
        self.highlight(app, self.project / "a")
        self.assertEqual(app.selected_paths(), [])

        self.check(app, self.project / "b")
        self.highlight(app, self.project / "a")
        self.assertEqual(app.selected_paths(), [self.project / "b"])

    def test_clicking_the_box_toggles_it(self):
        app = self.open_app()
        app.deiconify()
        app.update()
        item = self.find_item(app, self.project / "a")
        x, y, width, height = app.tree.bbox(item, "#0")
        middle = y + height // 2
        box = next(
            position for position in range(x, x + width)
            if "image" in app.tree.identify_element(position, middle)
        )

        for expected in ([self.project / "a"], []):
            app.tree.event_generate("<Button-1>", x=box + 4, y=middle)
            app.tree.event_generate("<ButtonRelease-1>", x=box + 4, y=middle)
            app.update()
            self.assertEqual(app.selected_paths(), expected)

    def test_space_toggles_every_highlighted_row(self):
        app = self.open_app()
        app.tree.selection_set([
            self.find_item(app, self.project / name) for name in "ab"
        ])
        app.toggle_highlighted()
        self.assertEqual(len(app.selected_paths()), 2)

        app.toggle_highlighted()
        self.assertEqual(app.selected_paths(), [])

    def test_clear_and_new_scope_untick_everything(self):
        app = self.open_app()
        self.check(app, self.project / "a")
        app.clear_checked()
        self.assertEqual(app.selected_paths(), [])

        self.check(app, self.project / "a")
        app.load_system()
        self.assertEqual(app.selected_paths(), [])


class FolderSummaryPanel(AppTestCase):

    def test_highlighted_folder_shows_access_and_source(self):
        folder = self.project / "src"
        folder.mkdir()
        self.write_settings(self.home, {"deny": ["Edit"]})
        self.write_settings(
            self.project,
            {"allow": ["Read(/src/**)"], "deny": ["Read(/src/keys/**)"]},
            "settings.local.json"
        )
        app = self.open_app()
        self.highlight(app, folder)

        panel = app.folder_summary
        self.assertEqual(panel.title.get(), str(folder))
        self.assertIn("Allowed", panel.read_text.get())
        self.assertIn("Personal", panel.read_text.get())
        self.assertIn("Blocked", panel.edit_text.get())
        self.assertIn("Global", panel.edit_text.get())
        self.assertIn("1 rule", panel.inside_text.get())

    def test_button_opens_only_the_related_rules(self):
        folder = self.project / "src"
        folder.mkdir()
        self.write_settings(
            self.project,
            {"allow": ["Read(/src/**)", "Read(/docs/**)"]},
            "settings.local.json"
        )
        app = self.open_app()
        self.highlight(app, folder)
        app.folder_summary.button.invoke()

        self.assertEqual(app.tabs.index("current"), 1)
        self.assertEqual(
            [row.rule for row in app.rules.visible_rows()], ["Read(/src/**)"]
        )

        app.rules.clear_filters()
        self.assertEqual(len(app.rules.visible_rows()), 2)

    def test_unruled_folder_uses_default(self):
        app = self.open_app()
        self.highlight(app, self.project)

        self.assertIn("Default", app.folder_summary.read_text.get())
        self.assertTrue(
            app.folder_summary.button.instate(["disabled"])
        )


@unittest.skipUnless(os.name == "nt", "drive letters")
class RulesOverview(AppTestCase):

    def open_rules(self):
        self.write_settings(self.home, {
            "deny": ["Read(//d/beta/**)", "Read(//c/zeta/**)"],
            "allow": ["Edit(//c/alpha/**)", "Bash(npm *)"],
        })
        return self.open_app(project=False)

    def rules(self, app):
        return [row.rule for row in app.rules.visible_rows()]

    def test_rules_are_grouped_by_drive_with_native_paths(self):
        app = self.open_rules()
        view = app.rules

        self.assertEqual(
            [group for group, _ in view.visible_groups()],
            ["C:\\", "D:\\", "Other tools"]
        )
        self.assertEqual(
            [row.path for row in view.visible_rows()],
            ["C:\\alpha\\", "C:\\zeta\\", "D:\\beta\\", "npm *"]
        )

    def test_flat_list(self):
        app = self.open_rules()
        app.rules.grouped.set(False)
        app.rules.refresh()

        self.assertEqual(app.rules.visible_groups(), [])
        self.assertEqual(len(app.rules.visible_rows()), 4)

    def test_heading_sorts_and_reverses(self):
        app = self.open_rules()
        app.rules.grouped.set(False)

        app.rules.sort_by("access")
        self.assertEqual(
            [row.action for row in app.rules.visible_rows()],
            ["deny", "deny", "allow", "allow"]
        )
        app.rules.sort_by("access")
        self.assertEqual(app.rules.visible_rows()[0].action, "allow")

        app.rules.sort_by("rule")
        self.assertEqual(self.rules(app)[0], "Bash(npm *)")

    def test_search_matches_native_path_rule_and_permission(self):
        app = self.open_rules()

        for text, expected in (
            ("c:\\ZETA", ["Read(//c/zeta/**)"]),
            ("//d/", ["Read(//d/beta/**)"]),
            ("allow c:", ["Edit(//c/alpha/**)"]),
            ("nothing", []),
            ("", None),
        ):
            app.rules.search.set(text)
            with self.subTest(text):
                if expected is None:
                    self.assertEqual(len(self.rules(app)), 4)
                else:
                    self.assertEqual(self.rules(app), expected)

    def test_collapsed_drive_stays_collapsed_until_searching(self):
        app = self.open_rules()
        app.rules.set_all_open(False)
        app.reload_settings()
        self.assertFalse(any(o for _, o in app.rules.visible_groups()))

        app.rules.search.set("zeta")
        self.assertTrue(all(o for _, o in app.rules.visible_groups()))

        app.rules.search.set("")
        self.assertFalse(any(o for _, o in app.rules.visible_groups()))

    def test_removing_a_drive_removes_only_its_visible_rules(self):
        app = self.open_rules()
        app.rules.search.set("alpha")
        app.rules.tree.selection_set(app.rules.tree.get_children()[0])

        with mock.patch.object(app, "confirm_save") as confirm:
            app.remove_rules()

        self.assertEqual(confirm.call_args.args[0]["permissions"], {
            "deny": ["Read(//d/beta/**)", "Read(//c/zeta/**)"],
            "allow": ["Bash(npm *)"],
        })


@unittest.skipIf(os.name == "nt", "single file system")
class PosixOverview(AppTestCase):

    def test_everything_is_in_one_file_system_group(self):
        self.write_settings(self.home, {
            "deny": ["Read(//srv/b/**)", "Read(~/.ssh/**)"],
            "allow": ["Read(//srv/a)", "WebSearch"],
        })
        app = self.open_app(project=False)

        self.assertEqual(
            [group for group, _ in app.rules.visible_groups()],
            ["/", "Other tools"]
        )
        self.assertEqual(
            {row.path for row in app.rules.visible_rows()},
            {"/srv/b/", f"{self.home}/.ssh/", "/srv/a", "Any use"}
        )

    def test_whole_file_system_rule(self):
        app = self.open_app(project=False)
        self.assertEqual(app.patterns_for(Path("/")), ["//**"])


class ManualEntries(AppTestCase):

    def setUp(self):
        super().setUp()
        self.drive = unused_location()
        self.root = (
            f"//{self.drive.drive[0].lower()}" if os.name == "nt"
            else f"/{self.drive}"
        )

    @unittest.skipUnless(os.name == "nt", "drive letters")
    def test_unavailable_drive_gets_a_folder_rule(self):
        app = self.open_app(project=False)

        self.assertEqual(app.patterns_for(self.drive), [self.root + "/**"])

    @unittest.skipUnless(os.name == "nt", "drive letters")
    def test_applying_replaces_the_old_bare_drive_rule(self):
        self.write_settings(self.home, {"deny": [f"Read({self.root})"]})
        app = self.open_app(project=False)
        app.add_manual_path(str(self.drive))
        app.read_action.set("Block")

        with mock.patch.object(app, "confirm_save") as confirm, \
                mock.patch("tkinter.messagebox.askyesno", return_value=True):
            app.apply_rules()

        self.assertEqual(
            confirm.call_args.args[0]["permissions"]["deny"],
            [f"Read({self.root}/**)"]
        )

    def test_manual_entry_is_ticked_and_makes_rules_in_every_scope(self):
        for project in (True, False):
            app = self.open_app(project=project)
            app.add_manual_path(str(self.drive / "Photos"))
            app.read_action.set("Block")

            with self.subTest(project=project):
                self.assertEqual(
                    app.proposed_changes(),
                    [("deny", f"Read({self.root}/Photos/**)")]
                )

    def test_manual_file(self):
        app = self.open_app()
        app.add_manual_path(str(self.drive / "notes.txt"), folder=False)

        self.assertEqual(
            app.patterns_for(self.drive / "notes.txt"),
            [f"{self.root}/notes.txt"]
        )

    def test_without_subfolders_explains_that_files_are_unknown(self):
        app = self.open_app()
        app.add_manual_path(str(self.drive / "Photos"))
        app.recursive.set(False)
        app.read_action.set("Block")

        with self.assertRaisesRegex(ValueError, "not available"):
            app.proposed_changes()

    def test_entry_survives_refresh_unticked_and_can_be_removed(self):
        app = self.open_app(project=False)
        path = self.drive / "Photos"
        app.add_manual_path(str(path))
        app.refresh()
        self.assertEqual(app.selected_paths(), [])

        self.highlight(app, path)
        app.remove_manual_path()
        self.assertNotIn(path, app.paths.values())

    def test_adding_twice_keeps_one_entry(self):
        app = self.open_app()
        app.add_manual_path(str(self.drive / "Photos"))
        app.add_manual_path(str(self.drive / "Photos") + os.sep)

        self.assertEqual(len(app.manual), 1)

    def test_file_types_accept_manual_folder(self):
        app = self.open_app()
        app.add_manual_path(str(self.drive / "Photos"))
        app.type_scope.set("Checked drives and folders")
        app.custom_extensions.set("raw")
        app.type_preset("Block", "No change")

        self.assertEqual(
            app.proposed_type_changes(),
            [("deny", f"Read({self.root}/Photos/**/*.raw)")]
        )


if __name__ == "__main__":
    unittest.main()
