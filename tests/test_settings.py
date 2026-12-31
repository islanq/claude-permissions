"""General settings, project imports, help, and choosing files."""

import json
import os
import unittest

from pathlib import Path
from unittest import mock

from claude_help import DOCS_MENU, TOPICS
from claude_import import merge_import, read_import
from claude_rules import (
    BLOCK_READS, BLOCK_WRITES, Change, change_setting, diff_rules,
    directory_key, general_settings, keep_original, list_changes,
    remove_rules
)
from claude_settings import OPTIONS
from tests.helpers import AppTestCase


FORMAT = {"format": "claude-permission-manager/project", "version": 1}


class SettingLogic(unittest.TestCase):

    def test_values_are_read_from_every_place(self):
        data = {
            "disableAutoMode": "disable", "sandbox": {"enabled": True},
            "permissions": {
                BLOCK_WRITES: True, BLOCK_READS: False,
                "defaultMode": "plan", "additionalDirectories": ["../a"]
            }
        }
        self.assertEqual(general_settings(data), {
            BLOCK_WRITES: True, "disableAutoMode": True,
            "sandbox.enabled": True, "defaultMode": "plan",
            directory_key("../a"): True
        })
        self.assertEqual(
            general_settings({"permissions": {"disableAutoMode": "disable"}}),
            {"disableAutoMode": True}
        )
        self.assertEqual(general_settings({"sandbox": [], "permissions": {
            "additionalDirectories": "x", "defaultMode": 3
        }}), {})

    def test_changing_and_removing_leaves_other_settings_alone(self):
        data = {"model": "x", "sandbox": {"network": {}}}
        changed = change_setting(data, "sandbox.enabled", True)
        changed = change_setting(changed, "defaultMode", "plan")

        self.assertEqual(changed, {
            "model": "x", "sandbox": {"network": {}, "enabled": True},
            "permissions": {"defaultMode": "plan"}
        })
        self.assertEqual(remove_rules(changed, {
            ("setting", "sandbox.enabled"), ("setting", "defaultMode")
        }), data)
        self.assertEqual(data, {"model": "x", "sandbox": {"network": {}}})

    def test_changes_show_both_values_and_can_be_skipped(self):
        folder = directory_key("../a")
        before = {"permissions": {
            "defaultMode": "plan", BLOCK_READS: False,
            "additionalDirectories": ["../z"]
        }}
        after = {"permissions": {
            "defaultMode": "acceptEdits", BLOCK_READS: True,
            "additionalDirectories": ["../z", "../a"]
        }}
        changes = list_changes(before, after)

        self.assertIn(
            Change("defaultMode", ("mode:plan",), ("mode:acceptEdits",)),
            changes
        )
        self.assertIn(Change(folder, (), ("directory",)), changes)
        self.assertIn(("+", "setting", BLOCK_READS), diff_rules(before, after))
        self.assertEqual(
            keep_original(before, after, {c.rule for c in changes}), before
        )
        self.assertEqual(
            keep_original({}, after, {folder, BLOCK_READS, "defaultMode"}),
            {"permissions": {"additionalDirectories": ["../z"]}}
        )


class ImportFile(unittest.TestCase):

    def read(self, data):
        text = data if isinstance(data, str) else json.dumps(data)

        with mock.patch.object(Path, "read_bytes", return_value=text.encode()):
            return read_import(Path("x.json"))

    def test_bad_files_are_explained(self):
        def rules(**permissions):
            return {**FORMAT, "permissions": permissions}

        for data in (
            "{", "[]", {"permissions": {}},
            {**FORMAT, "version": 2, "permissions": {}},
            {**FORMAT, "version": True, "permissions": {}},
            {**FORMAT, "permissions": {}, "hooks": {}},
            rules(defaultMode="bypassPermissions"),
            rules(allow="Edit(/a)"), rules(allow=[1]),
            rules(allow=["Bash(rm *)"]), rules(allow=["Edit"]),
            rules(allow=["Edit(//c/**)"]), rules(deny=["Read(~/a)"]),
            rules(allow=["Edit(/a/../../b)"]), rules(deny=["Write(/a)"]),
            rules(allow=["Edit(/a)"], deny=["Edit(/a)"]),
            rules(additionalDirectories=["/"]),
            rules(additionalDirectories=["C:\\"]),
            rules(additionalDirectories=["~"]),
            rules(blockReadsOutsideWorkingDirectories="yes"),
            {**FORMAT, "permissions": {}, "reasons": {"a": 1}},
        ):
            with self.assertRaises(ValueError, msg=str(data)):
                self.read(data)

    def test_import_never_loosens_an_existing_rule(self):
        imported = self.read({**FORMAT, "permissions": {
            "allow": ["Edit(/a/**)", "Edit(/b/**)"], "deny": ["Read(/.env)"],
            "additionalDirectories": ["../lib"], BLOCK_READS: True
        }, "reasons": {"../lib": "Used"}})
        updated, kept = merge_import(
            {"permissions": {"ask": ["Edit(/a/**)", "Read(/.env)"]}}, imported
        )

        self.assertEqual(updated["permissions"], {
            "ask": ["Edit(/a/**)"], "allow": ["Edit(/b/**)"],
            "deny": ["Read(/.env)"], "additionalDirectories": ["../lib"],
            BLOCK_READS: True
        })
        self.assertEqual(kept, ["Edit(/a/**)"])
        self.assertEqual(imported.reasons, {directory_key("../lib"): "Used"})


class GeneralSettings(AppTestCase):

    def saved(self):
        path = self.home / ".claude" / "settings.json"
        return json.loads(path.read_text("utf-8"))

    def test_choices_are_reviewed_then_saved(self):
        self.write_settings(self.home, {"deny": ["Read(~/a)"]})
        app = self.open_app(project=False)
        dialog = app.open_general_settings()
        dialog.switches[BLOCK_WRITES].set(True)
        dialog.mode.set(dialog.mode_labels["plan"])
        dialog.add_directory(str(self.project))
        dialog.review()

        table = app.review.changes
        self.assertEqual(len(table.rows), 3)
        self.assertEqual(
            table.tree.set(table.item_for("defaultMode"), "after"), "Plan"
        )
        app.review.save()
        self.assertEqual(self.saved(), {"permissions": {
            "deny": ["Read(~/a)"], BLOCK_WRITES: True, "defaultMode": "plan",
            "additionalDirectories": [str(self.project)]
        }})

        dialog = app.open_general_settings()
        self.assertTrue(dialog.switches[BLOCK_WRITES].get())
        dialog.switches[BLOCK_WRITES].set(False)
        dialog.remove_directories([str(self.project)])
        dialog.mode.set(dialog.mode_labels[None])
        dialog.review()
        app.review.save()
        self.assertEqual(
            self.saved(), {"permissions": {"deny": ["Read(~/a)"]}}
        )

    def test_modes_that_a_project_cannot_set_are_only_offered_globally(self):
        app = self.open_app()
        self.assertNotIn("auto", app.open_general_settings().mode_labels)
        app.load_system()
        self.assertIn("auto", app.open_general_settings().mode_labels)

    def test_saved_settings_are_listed_and_can_be_removed(self):
        self.write_settings(self.home, {
            "defaultMode": "acceptEdits", BLOCK_WRITES: True
        })
        app = self.open_app(project=False)
        rows = {row.rule: row for row in app.rules.visible_rows()}

        self.assertEqual(rows["defaultMode"].access, "Accept edits")
        self.assertEqual(rows[BLOCK_WRITES].tool, "Edit")

    def test_every_setting_links_to_the_official_docs(self):
        for option in OPTIONS:
            self.assertTrue(
                option.doc.startswith("https://code.claude.com/docs/en/")
            )


class ProjectImport(AppTestCase):

    def import_file(self, app, permissions, **extra):
        path = self.home / "import.json"
        path.write_text(json.dumps(
            {**FORMAT, "permissions": permissions, **extra}
        ), "utf-8")

        with mock.patch(
            "tkinter.filedialog.askopenfilename", return_value=str(path)
        ):
            app.import_permissions()

    def test_import_is_reviewed_with_reasons_and_saved_to_the_project(self):
        (self.project / "src").mkdir()
        app = self.open_app()
        self.import_file(
            app, {"allow": ["Edit(/src/**)"]}, project="Demo",
            reasons={"Edit(/src/**)": "Main\nsource"}
        )

        self.assertIn("Main source", app.review.changes.explanation.get())
        self.assertIn("Demo", app.review.intro.get())
        app.review.save()
        saved = self.project / ".claude" / "settings.local.json"
        self.assertEqual(
            json.loads(saved.read_text("utf-8"))["permissions"],
            {"allow": ["Edit(/src/**)"]}
        )

    def test_import_for_another_project_is_noticed(self):
        app = self.open_app()
        self.import_file(app, {"allow": ["Edit(/missing/**)"]})
        self.assertIn("not in this project", app.review.intro.get())

    def test_import_from_the_global_view_asks_for_the_project(self):
        app = self.open_app(project=False)

        with mock.patch(
            "tkinter.filedialog.askdirectory", return_value=str(self.project)
        ):
            self.import_file(app, {"deny": ["Read(/.env)"]})

        self.assertEqual(app.project, self.project)
        self.assertEqual(app.review.label, "Personal")

    def test_folders_that_hold_the_project_or_the_home_are_refused(self):
        app = self.open_app()

        for folder in (
            str(self.home), str(self.home.parent), "..", "../home", "."
        ):
            self.dialogs.clear()
            self.import_file(app, {"additionalDirectories": [folder]})
            self.assertEqual(len(self.dialogs), 1, folder)

        self.assertFalse(hasattr(app, "review"))

    def test_allowing_the_whole_project_is_pointed_out(self):
        app = self.open_app()
        self.import_file(app, {"allow": ["Edit(/**)"]})
        self.assertIn("whole project", app.review.intro.get())

    def test_file_from_the_skill_can_be_imported(self):
        """The example in the skill's instructions must stay valid."""

        skill = Path(__file__).parents[1] / "skills" / "project-permissions"
        text = (skill / "SKILL.md").read_text("utf-8")
        example = json.loads(text.split("```json")[1].split("```")[0])
        app = self.open_app()
        self.import_file(
            app, example["permissions"], project=example["project"],
            reasons=example["reasons"]
        )
        self.assertEqual(
            {change.rule for change in app.review.changes.rows},
            set(app.review.changes.reasons)
        )

    def test_bad_import_changes_nothing(self):
        app = self.open_app()
        self.import_file(app, {"allow": ["Bash(*)"]})
        self.assertEqual(len(self.dialogs), 1)
        self.assertFalse(hasattr(app, "review"))


class ChooseFiles(AppTestCase):

    def choose(self, app, *paths):
        with mock.patch(
            "tkinter.filedialog.askopenfilenames",
            return_value=tuple(path.as_posix() for path in paths)
        ):
            app.choose_files()

    def test_chosen_files_are_the_targets(self):
        inside = self.project / "a.txt"
        outside = self.home / "b.txt"
        inside.touch()
        outside.touch()
        app = self.open_app()
        self.choose(app, inside, outside)
        app.read_action.set("Block")

        rules = [rule for _, rule in app.proposed_changes()]
        self.assertEqual(len(rules), 2)
        self.assertIn("Read(/a.txt)", rules)
        self.assertTrue(all("*" not in rule for rule in rules))

    def test_unsupported_names_are_explained(self):
        bad = self.project / "a[1].txt"
        bad.touch()
        app = self.open_app()
        self.choose(app, bad)

        self.assertEqual(app.selected_paths(), [])
        self.assertIn("a[1].txt", self.dialogs[0][1])

    def test_cancelling_changes_nothing(self):
        app = self.open_app()
        self.choose(app)
        self.assertEqual(app.manual, {})


class HelpAndLocation(AppTestCase):

    def test_help_opens_at_a_topic_even_over_a_dialog(self):
        app = self.open_app(project=False)
        dialog = app.open_general_settings()
        window = app.open_help("Permission modes")

        self.assertEqual(window.master, dialog)
        self.assertIn("Plan", window.view.text.get("1.0", "end"))
        self.assertIs(app.open_help(), window)

        for topic in TOPICS:
            window.view.show(topic.title)
            self.assertGreater(len(window.view.text.get("1.0", "end")), 100)

    def test_help_menu_links_to_the_official_docs(self):
        self.assertTrue(DOCS_MENU)

        for _, url in DOCS_MENU:
            self.assertTrue(url.startswith("https://code.claude.com/docs/en/"))

    def test_settings_location_opens_without_creating_anything(self):
        app = self.open_app()

        with mock.patch("claude_permissions.show_in_folder") as show:
            app.open_settings_location()
            # .claude does not exist yet, so its parent is shown.
            show.assert_called_once_with(self.project)
            self.assertFalse((self.project / ".claude").exists())

            path = self.write_settings(
                self.project, {}, "settings.local.json"
            )
            app.open_settings_location()
            show.assert_called_with(path)


if __name__ == "__main__":
    unittest.main()
