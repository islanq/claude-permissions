import json
import unittest

from tests.helpers import AppTestCase


class FolderRules(AppTestCase):

    def setUp(self):
        super().setUp()
        folder = self.project / "Reports (x86)"
        (folder / "nested").mkdir(parents=True)
        (folder / "a.txt").touch()
        (folder / "nested" / "b.txt").touch()
        self.folder = folder

    def rules(self, app, action="Deny"):
        self.select(app, self.folder)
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

    def test_wildcard_characters_are_still_rejected(self):
        folder = self.project / "a[1]"
        folder.mkdir()

        with self.assertRaisesRegex(ValueError, "Unsupported"):
            self.open_app().patterns_for(folder)


class SensitiveFiles(AppTestCase):

    def test_preset_covers_common_secret_files(self):
        app = self.open_app()
        app.select_sensitive()
        app.type_preset("Deny", "Unchanged")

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
        self.select(app, folder)
        app.type_scope.set("Selected drives and folders")
        app.custom_extensions.set("png")
        app.type_preset("Deny", "Unchanged")

        self.assertEqual(
            app.proposed_type_changes(),
            [("deny", "Read(/Reports (x86)/**/*.png)")]
        )

    def test_top_level_only_skips_names_inside_subfolders(self):
        app = self.open_app()
        app.select_sensitive()
        app.type_recursive.set(False)
        app.type_preset("Deny", "Unchanged")

        rules = {rule for _, rule in app.proposed_type_changes()}

        self.assertIn("Read(/.env)", rules)
        self.assertNotIn("Read(/.aws/credentials)", rules)


class ConflictWarnings(AppTestCase):

    def test_new_allow_blocked_by_user_settings_is_reported(self):
        self.write_settings(self.home, {"deny": ["Read"]})
        app = self.open_app()

        warnings = app.new_warnings(
            {"permissions": {"allow": ["Read(/src/**)"]}}
        )

        self.assertEqual(len(warnings), 1)
        self.assertIn("Read(/src/**)", warnings[0])
        self.assertIn("User", warnings[0])

    def test_new_deny_that_disables_other_project_file_is_reported(self):
        self.write_settings(self.project, {"allow": ["Read(/src/**)"]})
        app = self.open_app()

        warnings = app.new_warnings({"permissions": {"deny": ["Read(/**)"]}})

        self.assertEqual(len(warnings), 1)
        self.assertIn("Shared", warnings[0])

    def test_existing_conflict_shows_in_overview_not_as_new_warning(self):
        self.write_settings(
            self.project,
            {"deny": ["Read(/**)"], "allow": ["Read(/a)"]},
            "settings.local.json"
        )
        app = self.open_app()

        self.assertEqual(app.new_warnings(app.data), [])

        notes = [
            app.rules.item(item, "values")[2]
            for item in app.rules.get_children()
        ]
        self.assertEqual(notes[0], "")
        self.assertIn("Read(/**)", notes[1])

    def test_unreadable_other_settings_are_reported(self):
        path = self.write_settings(self.home, {})
        path.write_text("{broken", encoding="utf-8")
        app = self.open_app()

        warnings = app.new_warnings({"permissions": {"allow": ["Read(/a)"]}})

        self.assertEqual(len(warnings), 1)
        self.assertIn("Could not check User settings", warnings[0])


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
