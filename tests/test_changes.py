"""The table of pending changes in the review window."""

import json
import os
import unittest

from pathlib import Path

from claude_rules import (
    BLOCK_READS, Change, absolute_location, keep_original, list_changes
)
from claude_views import explain_change, reach
from tests.helpers import AppTestCase


class ChangeLogic(unittest.TestCase):

    def test_moving_a_rule_is_one_change(self):
        before = {"permissions": {"ask": ["Read(/a)"], "deny": ["Edit(/b)"]}}
        after = {"permissions": {
            "deny": ["Edit(/b)", "Read(/a)"], BLOCK_READS: True
        }}

        self.assertEqual(list_changes(before, after), [
            Change("Read(/a)", ("ask",), ("deny",)),
            Change(BLOCK_READS, (), ("setting",)),
        ])

    def test_skipped_changes_keep_the_original_order(self):
        before = {"permissions": {"deny": ["A", "B", "C"], "ask": ["D"]}}
        after = {"model": "x", "permissions": {
            "deny": ["C", "D", "E"], BLOCK_READS: True
        }}
        kept = keep_original(before, after, {"A", "D", BLOCK_READS})

        self.assertEqual(kept, {"model": "x", "permissions": {
            "deny": ["A", "C", "E"], "ask": ["D"]
        }})

    def test_skipping_nothing_changes_nothing(self):
        after = {"permissions": {"deny": ["B", "A"]}}

        self.assertEqual(
            keep_original({"permissions": {"deny": ["A"]}}, after, set()),
            after
        )

    def test_reach(self):
        for rule, expected in (
            ("Read(//c/**)", "All subfolders and files"),
            ("Edit(/src/*)", "All subfolders and files"),
            ("Read(//**/*.env)", "Matching files"),
            ("Read(/a.txt)", "This file or folder"),
            ("Read", "All files"),
            ("Bash(npm test)", "Matching uses"),
            ("WebSearch", "Every use"),
        ):
            self.assertEqual(reach(rule), expected, rule)

    def test_explanations(self):
        def explain(tool, rule, before, after, blocked=False):
            return explain_change(
                Change(rule, before, after), tool, "C:\\", blocked
            )

        text = explain("Read", "Read(//c/**)", ("ask",), ("deny",))
        self.assertIn(
            "Changes reading C:\\ from asks first to blocked.", text
        )
        self.assertIn("all its subfolders and files", text)
        self.assertIn("Editing is blocked there too", text)

        text = explain("Edit", "Edit(//c/**)", (), ("deny",))
        self.assertIn("Blocks editing C:\\.", text)
        self.assertIn("does not affect reading", text)

        text = explain("Read", "Read(//c/**)", ("deny",), ())
        self.assertIn("Stops blocking reading C:\\.", text)
        self.assertIn("permission mode", text)

        text = explain("Read", "Read(//c/**)", ("deny",), (), blocked=True)
        self.assertIn("still cannot read", text)

        text = explain("Read", BLOCK_READS, (), ("setting",))
        self.assertIn("outside the project", text)
        self.assertIn("does not apply to", text)


class ChangeTable(AppTestCase):

    def setUp(self):
        super().setUp()
        self.drive = absolute_location(Path(self.home.anchor))
        self.rules = [f"Read({self.drive}/**)", f"Edit({self.drive}/**)"]
        self.write_settings(self.home, {"deny": self.rules})
        self.app = self.open_app(project=False)
        self.app.apply_recommended_access()
        self.dialog = self.app.review
        self.table = self.dialog.changes

    def saved(self):
        path = self.home / ".claude" / "settings.json"
        return json.loads(path.read_text("utf-8"))["permissions"]

    def cells(self, rule):
        return self.table.tree.set(self.table.item_for(rule))

    def test_rows_use_plain_words_and_native_paths(self):
        cells = self.cells(self.rules[0])

        self.assertEqual(cells["path"], self.home.anchor)
        self.assertEqual(cells["tool"], "Read files")
        self.assertEqual(cells["before"], "Blocked")
        self.assertEqual(self.cells(self.rules[1])["tool"], "Edit files")
        self.assertEqual(self.cells(self.rules[1])["after"], "Default")
        self.assertEqual(cells["reach"], "All subfolders and files")
        self.assertEqual(cells["apply"], "☑ Yes")

    def test_headings_read_like_a_sentence(self):
        tree = self.table.tree

        self.assertEqual(
            [tree.heading(name, "text") for name in tree["columns"]],
            ["Location", "Applies to", "Permission", "Now", "After saving",
             "Apply?"]
        )

    def test_unblocked_drive_does_not_look_open_while_reads_are_blocked(self):
        self.assertEqual(self.cells(self.rules[0])["after"], "Project only")

        # Without the setting, nothing in this file blocks reading any more.
        self.table.toggle([BLOCK_READS])
        self.assertEqual(self.cells(self.rules[0])["after"], "Default")

    def test_key_explains_the_words_in_use(self):
        self.assertIn("Default:", self.table.key.get())
        self.assertIn("Project only:", self.table.key.get())

        self.app.confirm_save({"permissions": {
            "deny": [*self.rules, "Read(~/a)"]
        }})
        key = self.app.review.changes.key.get()
        self.assertIn("Default:", key)
        self.assertNotIn("Project only:", key)

    def test_known_files_and_folders_are_named_as_such(self):
        (self.home / "a.txt").write_text("", "utf-8")
        (self.home / "folder").mkdir()

        for name, expected in (
            ("a.txt", "Only this file"),
            ("folder", "All subfolders and files"),
            ("missing", "This file or folder"),
        ):
            path = str(self.home / name)
            self.assertEqual(reach(f"Read(~/{name})", path), expected)

    def test_long_paths_keep_the_file_name(self):
        self.app.confirm_save({"permissions": {
            "deny": [f"Read(~/{'long folder name ' * 5}/end.txt)"]
        }})
        table = self.app.review.changes
        rule = next(c.rule for c in table.rows if "end.txt" in c.rule)
        path = table.tree.set(table.item_for(rule), "path")

        self.assertTrue(path.endswith("end.txt"), path)
        self.assertLess(len(path), 50)

    def test_blocking_setting_is_coloured_like_other_blocks(self):
        item = self.table.item_for(BLOCK_READS)

        self.assertEqual(self.table.tree.item(item, "tags"), ("deny",))

    def test_selected_row_is_explained(self):
        self.assertTrue(self.table.explanation.get())

        self.table.tree.selection_set(self.table.item_for(self.rules[1]))
        self.table.update()

        self.assertIn("editing", self.table.explanation.get())
        self.assertIn(self.rules[1], self.table.explanation.get())

    def test_every_column_sorts_both_ways(self):
        for column in self.table.tree["columns"]:
            self.table.sort_by(column)
            tree = self.table.tree
            values = [
                tree.set(item, column).casefold()
                for item in tree.get_children()
            ]
            self.assertEqual(values, sorted(values), column)

            self.table.sort_by(column)
            values = [
                tree.set(item, column).casefold()
                for item in tree.get_children()
            ]
            self.assertEqual(values, sorted(values, reverse=True), column)

    def test_unticked_change_is_not_saved(self):
        self.table.toggle([self.rules[1]])

        self.assertEqual(self.cells(self.rules[1])["apply"], "☐ No")
        self.assertIn(" of ", self.dialog.count.get())
        self.dialog.save()

        saved = self.saved()
        self.assertIn(self.rules[1], saved["deny"])
        self.assertNotIn(self.rules[0], saved["deny"])
        self.assertTrue(saved[BLOCK_READS])

    def test_unticking_everything_disables_saving(self):
        rules = [change.rule for change in self.table.rows]
        self.table.toggle(rules)

        self.assertEqual(self.dialog.save_button.cget("state"), "disabled")

        self.table.toggle(rules)
        self.assertEqual(self.dialog.save_button.cget("state"), "normal")

    def test_keeping_a_blocking_rule_brings_the_warning_back(self):
        self.table.toggle([self.rules[0]])
        self.assertEqual(
            [rule for rule, _ in self.dialog.blocked], [self.rules[0]]
        )

        self.dialog.accept_button.invoke()
        self.assertEqual(self.dialog.blocked, [])
        self.assertEqual(self.cells(self.rules[0])["apply"], "☑ Yes")

    def test_clicking_the_last_column_toggles_only_that_row(self):
        self.app.deiconify()
        self.dialog.update()
        tree = self.table.tree
        item = self.table.item_for(self.rules[1])

        for column, skipped in (("path", set()), ("apply", {self.rules[1]})):
            x, y, width, height = tree.bbox(item, column)
            position = {"x": x + width // 2, "y": y + height // 2}
            tree.event_generate("<Button-1>", **position)
            tree.event_generate("<ButtonRelease-1>", **position)
            self.dialog.update()
            self.assertEqual(self.dialog.skipped, skipped)

    def test_space_toggles_the_selected_rows(self):
        self.table.tree.selection_set(self.table.item_for(self.rules[1]))
        self.table.toggle_selected()
        self.assertEqual(self.dialog.skipped, {self.rules[1]})

        # The selection survives, so pressing it again reverts the choice.
        self.table.toggle_selected()
        self.assertEqual(self.dialog.skipped, set())

    def test_skipping_a_conflicting_rule_removes_the_conflict(self):
        self.app.confirm_save({"permissions": {
            "deny": self.rules, "allow": ["Read(~/a)"]
        }})
        dialog = self.app.review
        self.assertEqual(len(dialog.conflicts), 1)

        dialog.changes.toggle(["Read(~/a)"])
        self.assertEqual(dialog.conflicts, [])


if __name__ == "__main__":
    unittest.main()
