"""Common patterns, and full access to the project folder."""

import unittest

from pathlib import PurePosixPath, PureWindowsPath
from unittest import mock

from claude_dialogs import GeneralSettingsDialog, RecipesDialog
from claude_recipes import BROKER, RECIPES, broker_commands, project_rules
from tests.helpers import AppTestCase


def recipe(title):
    return next(item for item in RECIPES if title in item.title)


class Rules(unittest.TestCase):

    def test_broker_runs_only_its_own_script(self):
        rules = broker_commands(
            PureWindowsPath("C:/Users/Sam/.claude/skills/x/broker.py")
        )
        self.assertIn('Bash(py -3 "C:/Users/Sam/.claude/skills/x/broker.py" *)',
                      rules)
        self.assertTrue(any(rule.startswith("PowerShell(") for rule in rules))

        for rule in rules:
            # Nothing may stand between the program and its script.
            self.assertRegex(rule, r'^\w+\(py -3 "[^*"]+" \*\)$')

        rules = broker_commands(PurePosixPath("/home/sam/broker.py"))
        self.assertEqual(rules, ['Bash(python3 "/home/sam/broker.py" *)'])

    def test_broker_reads_settings_in_the_projects(self):
        changes = [
            recipe("ask you for access").build(
                "//p/Agents", level, False, PurePosixPath("/b.py")
            ) for level in (0, 1)
        ]
        self.assertIn(
            ("allow", "Read(//p/Agents/**/.claude/settings.local.json)"),
            changes[0]
        )
        self.assertNotIn(
            ("allow", "Read(//p/Agents/**/.claude/settings.json)"), changes[0]
        )
        self.assertIn(
            ("allow", "Read(//p/Agents/**/.claude/settings.json)"), changes[1]
        )

        # Claude Code ignores such a rule, so it would only mislead.
        for change in changes:
            self.assertFalse(any("Edit(" in rule for _, rule in change))

    def test_project_rules_follow_the_file(self):
        self.assertEqual(project_rules(True), ["Read(./**)", "Edit(./**)"])
        self.assertEqual(project_rules(False), ["Read(/**)", "Edit(/**)"])

    def test_every_pattern_is_complete(self):
        for item in RECIPES:
            with self.subTest(item.title):
                changes = item.build(
                    "//d/x", 0, True, PurePosixPath("/b.py")
                )
                self.assertTrue(changes)
                self.assertTrue(item.text.endswith("."))

                for action, rule in changes:
                    self.assertIn(action, ("allow", "ask", "deny"))
                    self.assertRegex(rule, r"^\w+(\(.+\))?$")


class Window(AppTestCase):

    def open(self, title, everywhere=True):
        self.app = self.open_app()

        if everywhere:
            self.app.load_system()

        self.app.open_recipes()
        self.dialog = next(
            window for window in self.app.winfo_children()
            if isinstance(window, RecipesDialog)
        )
        self.dialog.choose(title)
        return self.dialog

    def install_broker(self):
        path = self.home / ".claude" / BROKER
        path.parent.mkdir(parents=True)
        path.touch()

    def test_broker(self):
        self.install_broker()
        dialog = self.open("Let agents ask you for access")
        self.assertEqual(str(dialog.review_button.cget("state")), "disabled")
        dialog.folder.set(str(self.home / "work"))
        self.assertIn("settings.local.json", dialog.preview.get())
        self.assertIn(".claude", dialog.care.get())
        dialog.review_button.invoke()
        allowed = self.app.review.result()["permissions"]["allow"]
        self.assertTrue(any("permission_broker.py" in r for r in allowed))
        self.assertTrue(any("settings.local.json" in r for r in allowed))

    def test_broker_needs_the_skill(self):
        dialog = self.open("Let agents ask you for access")
        dialog.folder.set(str(self.home))
        self.assertIn("not installed", dialog.error.get())
        self.assertEqual(str(dialog.review_button.cget("state")), "disabled")

    def test_wrong_folder_is_explained(self):
        dialog = self.open("Keep a folder private")
        dialog.folder.set("work")
        self.assertTrue(dialog.error.get())
        self.assertEqual(str(dialog.review_button.cget("state")), "disabled")
        dialog.folder.set(str(self.home / "work"))
        self.assertEqual(dialog.error.get(), "")

    def test_general_setting_for_the_project_folder(self):
        for everywhere, rule in ((True, "Edit(./**)"), (False, "Edit(/**)")):
            with self.subTest(everywhere=everywhere):
                app = self.open_app()

                if everywhere:
                    app.load_system()

                dialog = app.open_general_settings()
                self.assertFalse(dialog.project_files.get())
                dialog.project_files.set(True)
                dialog.review()
                app.review.save()
                self.assertIn(rule, app.data["permissions"]["allow"])

                dialog = app.open_general_settings()
                self.assertTrue(dialog.project_files.get())
                dialog.project_files.set(False)
                self.assertNotIn(
                    rule, dialog.result()["permissions"]["allow"]
                )
                dialog.destroy()

    def test_the_global_rule_shows_for_an_open_project(self):
        self.write_settings(self.home, {"allow": ["Edit(./**)"]})
        app = self.open_app()
        self.highlight(app, self.project)
        self.assertIn("Allowed", app.folder_summary.edit_text.get())


if __name__ == "__main__":
    unittest.main()
