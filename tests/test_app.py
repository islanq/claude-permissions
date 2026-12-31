import json
import unittest

from pathlib import PurePosixPath, PureWindowsPath

from claude_rules import absolute_location
from tests.helpers import AppTestCase


class FolderRules(AppTestCase):

    def setUp(self):
        super().setUp()
        folder = self.project / "Reports (x86)"
        (folder / "nested").mkdir(parents=True)
        (folder / "a.txt").touch()
        (folder / "nested" / "b.txt").touch()
        self.folder = folder

    def rules(self, app, action="Block"):
        self.check(app, self.folder)
        app.read_action.set(action)
        return app.proposed_changes()

    def test_recursive_rule_accepts_parentheses(self):
        self.assertEqual(
            self.rules(self.open_app()),
            [("deny", "Read(/Reports (x86)/**)")]
        )

    def test_without_subfolders_only_direct_files_get_rules(self):
        app = self.open_app()
        app.recursive.set(False)

        self.assertEqual(
            self.rules(app), [("deny", "Read(/Reports (x86)/a.txt)")]
        )

    def test_reset_without_subfolders_clears_old_single_star_rule(self):
        app = self.open_app()
        app.recursive.set(False)

        self.assertIn(
            ("default", "Read(/Reports (x86)/*)"), self.rules(app, "Default")
        )

    def test_folder_without_direct_files_is_explained(self):
        (self.folder / "a.txt").unlink()
        app = self.open_app()
        app.recursive.set(False)

        with self.assertRaisesRegex(ValueError, "No files directly inside"):
            self.rules(app)

    def test_global_mode_uses_absolute_paths_for_direct_files(self):
        app = self.open_app(project=False)
        app.recursive.set(False)

        patterns = app.patterns_for(self.folder)

        self.assertEqual(len(patterns), 1)
        self.assertTrue(patterns[0].startswith("//"))
        self.assertTrue(patterns[0].endswith("/Reports (x86)/a.txt"))

    def test_names_with_exclamation_marks(self):
        folder = self.project / "!!!SAVE"
        (folder / "!in").mkdir(parents=True)
        (self.project / "!a.txt").touch()
        app = self.open_app()

        # A rule must never start with "!", even without its first slash.
        self.assertEqual(app.patterns_for(folder), ["/?!!SAVE/**"])
        self.assertEqual(
            app.patterns_for(folder / "!in"), ["/?!!SAVE/!in/**"]
        )
        app.recursive.set(False)
        self.assertEqual(app.patterns_for(self.project), ["/?a.txt"])

    def test_exclamation_marks_in_absolute_paths(self):
        for path, expected in (
            (PureWindowsPath("P:/!!!SAVE/!a"), "//p/!!!SAVE/!a"),
            (PureWindowsPath("P:/"), "//p"),
            (PurePosixPath("/!!!SAVE/!a"), "//?!!SAVE/!a"),
            (PurePosixPath("/mnt/!a"), "//mnt/!a"),
            (PurePosixPath("/"), "/"),
        ):
            with self.subTest(path):
                self.assertEqual(absolute_location(path), expected)

    def test_a_folder_with_exclamation_marks_can_be_blocked(self):
        for place in (self.project, self.home):
            with self.subTest(place.name):
                folder = place / "!!!SAVE"
                folder.mkdir()
                app = self.open_app()
                app.add_manual_path(str(folder), True)
                app.read_action.set("Block")
                app.apply_rules()
                app.review.save()
                rule, = app.data["permissions"]["deny"][-1:]
                self.assertNotRegex(rule, r"\(/*!")
                item = app.tree.selection()[0]
                self.assertEqual(app.tree.set(item, "status"), "Blocked")
                self.assertIn(
                    "Blocked", app.folder_summary.read_text.get()
                )

    def test_wildcard_characters_are_still_rejected(self):
        folder = self.project / "a[1]"
        folder.mkdir()

        with self.assertRaisesRegex(ValueError, "Unsupported"):
            self.open_app().patterns_for(folder)


class SensitiveFiles(AppTestCase):

    def test_preset_covers_common_secret_files(self):
        app = self.open_app()
        app.select_sensitive()
        app.type_preset("Block", "No change")

        rules = {rule for _, rule in app.proposed_type_changes()}

        for name in (
            ".env", ".env.*", "id_rsa", "id_ed25519",
            ".aws/credentials", ".git-credentials", "*.pem"
        ):
            self.assertIn(f"Read(/**/{name})", rules)

    def test_selected_folder_with_parentheses(self):
        folder = self.project / "Reports (x86)"
        folder.mkdir()
        app = self.open_app()
        self.check(app, folder)
        app.type_scope.set("Checked drives and folders")
        app.custom_extensions.set("png")
        app.type_preset("Block", "No change")

        self.assertEqual(
            app.proposed_type_changes(),
            [("deny", "Read(/Reports (x86)/**/*.png)")]
        )

    def test_top_level_only_skips_names_inside_subfolders(self):
        app = self.open_app()
        app.select_sensitive()
        app.type_recursive.set(False)
        app.type_preset("Block", "No change")

        rules = {rule for _, rule in app.proposed_type_changes()}

        self.assertIn("Read(/.env)", rules)
        self.assertNotIn("Read(/.aws/credentials)", rules)


class Conflicts(AppTestCase):

    def new_conflicts(self, app, **permissions):
        conflicts, problems = app.new_conflicts({"permissions": permissions})
        self.assertEqual(problems, [])
        return [
            (c.label, c.rule, c.by_label, c.by_rule) for c in conflicts
        ]

    def test_new_allow_blocked_by_user_settings_is_reported(self):
        self.write_settings(self.home, {"deny": ["Read"]})

        self.assertEqual(
            self.new_conflicts(self.open_app(), allow=["Read(/src/**)"]),
            [("Personal", "Read(/src/**)", "Global", "Read")]
        )

    def test_new_deny_that_disables_other_project_file_is_reported(self):
        self.write_settings(self.project, {"allow": ["Read(/src/**)"]})

        self.assertEqual(
            self.new_conflicts(self.open_app(), deny=["Read(/**)"]),
            [("Shared", "Read(/src/**)", "Personal", "Read(/**)")]
        )

    def test_existing_conflict_shows_in_overview_not_as_new(self):
        self.write_settings(
            self.project,
            {"deny": ["Read(/**)"], "allow": ["Read(/a)"]},
            "settings.local.json"
        )
        app = self.open_app()

        self.assertEqual(app.new_conflicts(app.data), ([], []))

        notes = {row.rule: row.note for row in app.rules.visible_rows()}
        self.assertEqual(notes["Read(/**)"], "")
        self.assertIn("Blocked: Read files", notes["Read(/a)"])
        self.assertIn("(Personal)", notes["Read(/a)"])

    def test_unreadable_other_settings_are_reported(self):
        path = self.write_settings(self.home, {})
        path.write_text("{broken", encoding="utf-8")

        _, problems = self.open_app().new_conflicts({})

        self.assertEqual(len(problems), 1)
        self.assertIn("Could not check Global settings", problems[0])


class Backups(AppTestCase):

    def test_backups_stay_outside_project_and_are_limited(self):
        path = self.write_settings(
            self.project, {"allow": ["Read(/0)"]}, "settings.local.json"
        )
        app = self.open_app()

        for number in range(1, 14):
            self.assertTrue(app.save_settings(
                {"permissions": {"allow": [f"Read(/{number})"]}}
            ), self.dialogs)

        self.assertEqual([p.name for p in path.parent.iterdir()], [path.name])

        backups = sorted(
            (self.home / ".claude" / "permission-manager-backups")
            .rglob("*.bak")
        )
        self.assertEqual(len(backups), 10)
        self.assertEqual(
            json.loads(backups[-1].read_text("utf-8")),
            {"permissions": {"allow": ["Read(/12)"]}}
        )


if __name__ == "__main__":
    unittest.main()
