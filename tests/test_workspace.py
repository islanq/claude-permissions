"""Where the user works, browsing for paths, and the exported summary."""

import importlib.util
import json
import unittest

from pathlib import Path
from tkinter import font
from unittest import mock

from claude_export import SECRET_TEXT, hide_secrets, read_summary
from claude_picker import PathPicker
from tests.helpers import AppTestCase


class Context(AppTestCase):

    def test_header_names_the_project_and_the_scope(self):
        app = self.open_app()
        self.assertEqual(app.context.get(), "project: Personal settings")
        self.assertIn("project", app.context_details.get())
        self.assertIn("project (Personal)", app.title())

        app.scope.set("Shared")
        app.change_scope()
        self.assertEqual(app.context.get(), "project: Shared settings")
        self.assertIn("everyone", app.context_details.get())

    def test_header_shows_global_mode(self):
        app = self.open_app()
        app.load_system()
        self.assertEqual(app.context.get(), "Global settings")
        self.assertIn("all your projects", app.context_details.get())
        self.assertNotIn("project (", app.title())

    def test_shared_settings_of_the_home_folder_are_global(self):
        self.project = self.home
        app = self.open_app()
        app.scope.set("Shared")
        app.change_scope()
        self.assertEqual(app.context.get(), "Global settings")

    def test_a_long_name_stays_inside_the_window(self):
        self.project = self.home / ("long-project-name-" * 6)
        self.project.mkdir()
        app = self.open_app()
        app.geometry("%dx%d" % app.minsize())
        app.deiconify()
        app.update()

        for label in app.context_labels:
            right = label.winfo_rootx() + label.winfo_reqwidth()
            self.assertLessEqual(right, app.winfo_rootx() + app.winfo_width())
            self.assertGreater(
                label.winfo_rootx(),
                app.title_label.winfo_rootx() + app.title_label.winfo_width()
            )


class SkippedRows(AppTestCase):

    def test_unchecked_changes_are_struck_through(self):
        self.write_settings(self.home, {"deny": ["Read(//c/a)"]})
        app = self.open_app(project=False)
        app.confirm_save({"permissions": {"ask": ["Read(//c/b)"]}})
        table = app.review.changes
        rule = "Read(//c/b)"

        def struck():
            tag, = table.tree.item(table.item_for(rule), "tags")
            name = table.tree.tag_configure(tag, "font")
            return bool(name) and font.Font(
                app, font=name
            ).actual("overstrike")

        self.assertFalse(struck())
        table.toggle([rule])
        self.assertTrue(struck())
        table.toggle([rule])
        self.assertFalse(struck())


class Browse(AppTestCase):

    def setUp(self):
        super().setUp()
        (self.project / "src").mkdir()
        (self.project / "src" / "deep.txt").touch()
        (self.project / "notes.txt").touch()
        self.app = self.open_app()
        self.app.open_manual_dialog()
        self.dialog = next(
            child for child in self.app.winfo_children()
            if child.winfo_class() == "Toplevel" and hasattr(child, "browse")
        )
        self.dialog.browse_button.invoke()
        self.picker = next(
            child for child in self.dialog.winfo_children()
            if isinstance(child, PathPicker)
        )

    def item(self, path):
        for item, candidate in self.picker.paths.items():
            if candidate == path:
                return item

        raise AssertionError(f"{path} is not listed")

    def test_folders_and_files_can_be_chosen_together(self):
        for name in ("src", "notes.txt"):
            self.picker.toggle([self.item(self.project / name)])

        self.assertIn("2", self.picker.choose_button.cget("text"))
        self.picker.choose_button.invoke()

        self.assertEqual(self.app.manual, {
            self.project / "src": True, self.project / "notes.txt": False
        })
        self.assertEqual(
            set(self.app.selected_paths()), set(self.app.manual)
        )
        self.assertFalse(self.dialog.winfo_exists())

    def test_folders_load_when_opened(self):
        path = self.project / "src" / "deep.txt"
        self.assertNotIn(path, self.picker.paths.values())
        self.picker.load(self.item(self.project / "src"))
        self.assertIn(path, self.picker.paths.values())

    def test_nothing_chosen_cannot_be_added(self):
        self.assertEqual(
            str(self.picker.choose_button.cget("state")), "disabled"
        )
        self.picker.close()
        self.assertTrue(self.dialog.winfo_exists())
        self.assertEqual(self.app.manual, {})

    def test_a_path_that_cannot_be_used_is_explained(self):
        bad = self.project / "odd[name].txt"
        bad.touch()
        self.dialog.add_chosen([
            (bad, False), (self.project / "notes.txt", False)
        ])
        self.assertIn("odd[name].txt", self.dialog.error.get())
        self.assertEqual(
            list(self.app.manual), [self.project / "notes.txt"]
        )


class Export(AppTestCase):

    def setUp(self):
        super().setUp()
        self.old = "Edit(//c/Temp/**)"
        self.new = "Edit(//c/temp/claude/project/**)"
        self.write_settings(self.home, {
            "deny": ["Read(~/.ssh/**)"], "defaultMode": "plan"
        })
        self.write_settings(
            self.project, {"allow": [self.old]}, "settings.local.json"
        )
        self.target = self.project / "project.permissions-summary.json"

    def export(self, app):
        with mock.patch(
            "tkinter.filedialog.asksaveasfilename",
            return_value=str(self.target)
        ):
            app.export_permissions()

        return json.loads(self.target.read_text("utf-8"))

    def change(self, app):
        self.assertTrue(app.save_settings(
            {"permissions": {"allow": [self.new]}}
        ))

    @staticmethod
    def allowed(settings):
        return next(
            entry for entry in settings if entry["scope"] == "Personal"
        )["permissions"]["allow"]

    def test_all_scopes_are_exported(self):
        data = self.export(self.open_app())

        self.assertEqual(data["format"], "claude-permission-manager/summary")
        self.assertEqual(data["project"], {
            "name": "project", "folder": str(self.project)
        })
        self.assertEqual(
            [entry["scope"] for entry in data["settings"]],
            ["Global", "Personal", "Shared"]
        )
        self.assertEqual(data["settings"][0]["permissions"], {
            "deny": ["Read(~/.ssh/**)"], "ask": [], "allow": [],
            "additionalDirectories": [], "general": {"defaultMode": "plan"}
        })
        self.assertFalse(data["settings"][2]["found"])
        self.assertIsNone(data["previous"])

    def test_changes_in_this_session_keep_the_old_permissions(self):
        app = self.open_app()
        self.change(app)
        data = self.export(app)

        self.assertEqual(self.allowed(data["settings"]), [self.new])
        self.assertEqual(data["previous"]["from"], "this session")
        self.assertEqual(
            self.allowed(data["previous"]["settings"]), [self.old]
        )

    def test_a_later_session_uses_the_backup(self):
        self.change(self.open_app())
        data = self.export(self.open_app())

        self.assertEqual(data["previous"]["from"], "last change")
        self.assertRegex(data["previous"]["time"], r"^\d{4}-\d\d-\d\dT")
        self.assertEqual(
            self.allowed(data["previous"]["settings"]), [self.old]
        )

    def test_an_earlier_export_is_what_the_new_one_compares_with(self):
        app = self.open_app()
        first = self.export(app)
        self.change(app)

        # Exporting twice must not lose the comparison.
        for _ in range(2):
            previous = self.export(app)["previous"]
            self.assertEqual(previous["from"], "earlier export")
            self.assertEqual(previous["time"], first["exported"])
            self.assertEqual(self.allowed(previous["settings"]), [self.old])

    def test_an_export_of_another_project_is_not_compared(self):
        app = self.open_app()
        data = self.export(app)
        data["project"]["folder"] = str(self.home)
        self.target.write_text(json.dumps(data), "utf-8")
        self.change(app)
        self.assertEqual(
            self.export(app)["previous"]["from"], "this session"
        )

    def test_unreadable_settings_are_named(self):
        app = self.open_app()
        path = self.project / ".claude" / "settings.json"
        path.write_text("{", "utf-8")
        shared = self.export(app)["settings"][2]
        self.assertTrue(shared["found"])
        self.assertTrue(shared["problem"])

    def test_an_unreadable_file_is_not_a_change(self):
        app = self.open_app()
        path = self.project / ".claude" / "settings.local.json"
        good = path.read_text("utf-8")
        path.write_text("{", "utf-8")
        self.export(app)
        path.write_text(good, "utf-8")
        self.assertIsNone(self.export(app)["previous"])

    def test_the_skill_hides_the_same_secrets(self):
        script = Path(__file__).parent.parent.joinpath(
            "skills", "project-permissions", "scripts",
            "project_permissions.py"
        )
        spec = importlib.util.spec_from_file_location("skill_script", script)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.assertEqual(module.SECRET_TEXT, SECRET_TEXT)

    def test_global_mode_asks_for_a_project(self):
        app = self.open_app(project=False)

        with mock.patch(
            "tkinter.filedialog.askdirectory", return_value=""
        ) as ask, mock.patch("tkinter.filedialog.asksaveasfilename") as save:
            app.export_permissions()

        ask.assert_called_once()
        save.assert_not_called()

    def test_password_text_is_hidden(self):
        rule = "Bash(curl -H 'Authorization: Bearer abc123def456' *)"
        self.assertNotIn("abc123", hide_secrets(rule))
        self.assertEqual(hide_secrets(self.old), self.old)

    def test_other_files_are_not_summaries(self):
        for text in ("{", "[]", "{}", '{"format": 1}'):
            self.target.write_text(text, "utf-8")

            with self.assertRaises(ValueError):
                read_summary(self.target)


if __name__ == "__main__":
    unittest.main()
