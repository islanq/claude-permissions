"""How global (user), shared and personal settings combine."""

import os
import random
import re
import unittest

from pathlib import Path, PurePosixPath
from unittest import mock

from claude_rules import (
    RULE_TYPES, Source, diff_rules, find_conflicts, folder_access,
    remove_rules
)
from tests.helpers import AppTestCase


HOME = PurePosixPath("/h")
PROJECT = PurePosixPath("/p")
BASES = {"User": HOME / ".claude", "Shared": PROJECT, "Personal": PROJECT}


def matches(rule, base, path):
    """Match a rule against a path using a regular expression.

    Deliberately shares no code with claude_rules, so that each can catch
    mistakes in the other.
    """

    pattern = re.fullmatch(r"\w+\((.*)\)", rule)[1]

    if pattern.startswith("//"):
        pattern = pattern[1:]
    elif pattern.startswith("~/"):
        pattern = f"{HOME}/{pattern[2:]}"
    elif pattern.startswith("/"):
        pattern = f"{base}{pattern}"
    else:
        pattern = f"{PROJECT}/**/{pattern}"

    expression = re.escape(pattern)
    expression = expression.replace(r"/\*\*/", "/(?:[^/]+/)*")
    expression = re.sub(r"/\\\*\\\*$", "/.+", expression)
    expression = expression.replace(r"\*", "[^/]*")

    # Matching a folder also matches everything in it.
    return re.fullmatch(f"{expression}(?:/.*)?", path) is not None


def decision(sources, tool, path):
    for action in RULE_TYPES:
        for source in sources:
            for rule in source.permissions.get(action, []):
                applies = rule.startswith(tool) or (
                    action == "deny" and rule.startswith("Read")
                )

                if applies and matches(rule, source.base, path):
                    return action

    return None


class RandomRules(unittest.TestCase):

    PATTERNS = (
        "//**", "//p/**", "//p/a/**", "//p/a/*", "//p/a", "//p/a/x.env",
        "//**/*.env", "//p/**/*.env", "//h/**", "/**", "/a/**", "/a/b/*",
        "/*.env", "/**/*.env", "/a/x.env", "~/.claude/**", "~/a/**", "x.env",
        "*.env",
    )
    PATHS = [
        f"{root}{folder}/{name}"
        for root in ("/p", "/h", "/h/.claude", "/q")
        for folder in ("", "/a", "/a/b", "/c")
        for name in ("x.env", "y.txt")
    ]

    def random_sources(self, generator):
        return [
            Source(label, {
                action: [
                    f"{generator.choice(('Read', 'Edit'))}"
                    f"({generator.choice(self.PATTERNS)})"
                    for _ in range(generator.randrange(3))
                ]
                for action in RULE_TYPES
            }, base)
            for label, base in BASES.items()
        ]

    def test_removing_a_rule_without_effect_never_changes_access(self):
        generator = random.Random(7)
        found = 0

        for _ in range(1500):
            sources = self.random_sources(generator)
            conflicts = find_conflicts(sources, HOME, PROJECT)
            found += len(conflicts)

            cleaned = [
                source._replace(permissions=remove_rules(
                    {"permissions": source.permissions},
                    {
                        (c.action, c.rule) for c in conflicts
                        if c.label == source.label
                    }
                )["permissions"])
                for source in sources
            ]

            for path in self.PATHS:
                for tool in ("Read", "Edit"):
                    self.assertEqual(
                        decision(sources, tool, path),
                        decision(cleaned, tool, path),
                        (tool, path, sources, conflicts)
                    )

        self.assertGreater(found, 500)

    def test_folder_summary_agrees_with_every_file_inside(self):
        generator = random.Random(8)
        checked = 0

        for _ in range(1500):
            sources = self.random_sources(generator)
            access = folder_access(
                sources, HOME, PROJECT, PROJECT / "a", True
            )

            for tool, match in (("Read", access.read), ("Edit", access.edit)):
                for path in self.PATHS:
                    if not path.startswith("/p/a/"):
                        continue

                    actual = decision(sources, tool, path)

                    if not access.inside:
                        self.assertEqual(
                            actual, match and match.action, (path, sources)
                        )
                        checked += 1
                    elif match:
                        # Rules inside can only be stricter.
                        self.assertLessEqual(
                            RULE_TYPES.index(actual),
                            RULE_TYPES.index(match.action)
                        )

        # Guards against a generator change that tests almost nothing.
        self.assertGreater(checked, 300)


class EveryScopePair(unittest.TestCase):

    def test_stronger_action_wins_in_either_direction(self):
        for weak_label in BASES:
            for strong_label in BASES:
                for strong, weak in (
                    ("deny", "ask"), ("deny", "allow"), ("ask", "allow")
                ):
                    permissions = {label: {} for label in BASES}
                    permissions[strong_label][strong] = ["Read(//p/**)"]
                    permissions[weak_label][weak] = ["Read(//p/a/**)"]

                    conflicts = find_conflicts([
                        Source(label, permissions[label], base)
                        for label, base in BASES.items()
                    ], HOME, PROJECT)

                    with self.subTest(
                        strong=(strong_label, strong), weak=(weak_label, weak)
                    ):
                        self.assertEqual(
                            [(c.label, c.action, c.by_label, c.by_action)
                             for c in conflicts],
                            [(weak_label, weak, strong_label, strong)]
                        )


class RuleEdits(unittest.TestCase):

    def test_diff_lists_removed_and_added_rules(self):
        self.assertEqual(
            diff_rules(
                {"permissions": {"deny": ["A"], "allow": ["B"]}},
                {"permissions": {"deny": ["C"], "allow": ["B"]}}
            ),
            [("-", "deny", "A"), ("+", "deny", "C")]
        )

    def test_remove_rules_leaves_the_original_alone(self):
        data = {"permissions": {"deny": ["A", "B"]}}

        self.assertEqual(
            remove_rules(data, {("deny", "A"), ("allow", "B")}),
            {"permissions": {"deny": ["B"]}}
        )
        self.assertEqual(data, {"permissions": {"deny": ["A", "B"]}})


class SettingsLocations(AppTestCase):

    def test_config_folder_variable_moves_global_settings(self):
        folder = self.home / "elsewhere"
        folder.mkdir()
        os.environ["CLAUDE_CONFIG_DIR"] = str(folder)
        app = self.open_app(project=False)

        self.assertEqual(app.settings_path, folder / "settings.json")
        self.assertTrue(
            app.save_settings({"permissions": {"deny": ["Read(/x)"]}})
        )
        self.assertFalse((self.home / ".claude").exists())
        self.assertIn(
            "elsewhere", app.rules.visible_rows()[0].path
        )

    def test_each_scope_uses_its_own_file(self):
        app = self.open_app()

        for scope, path in (
            ("Personal", self.project / ".claude" / "settings.local.json"),
            ("Shared", self.project / ".claude" / "settings.json"),
            ("Global", self.home / ".claude" / "settings.json"),
        ):
            app.scope.set(scope)
            app.change_scope()
            with self.subTest(scope):
                self.assertEqual(app.settings_path, path)

    def test_home_opened_as_shared_project_writes_absolute_rules(self):
        # That file is also the global one, where /path means ~/.claude/path.
        (self.home / "docs").mkdir()
        self.project = self.home
        app = self.open_app()
        app.scope.set("Shared")
        app.change_scope()

        pattern, = app.patterns_for(self.home / "docs")
        self.assertTrue(pattern.startswith("//"), pattern)

        app.custom_extensions.set("png")
        app.type_preset("Block", "No change")
        (_, rule), = app.proposed_type_changes()
        self.assertTrue(rule.startswith("Read(//"), rule)

        app.scope.set("Personal")
        app.change_scope()
        self.assertEqual(app.patterns_for(self.home / "docs"), ["/docs/**"])


class ReviewCorrections(AppTestCase):

    def review(self, app, **permissions):
        app.confirm_save({"permissions": permissions})
        return app.review

    def test_no_conflict_shows_no_corrections(self):
        dialog = self.review(self.open_app(), allow=["Read(/a)"])

        self.assertEqual(dialog.conflicts, [])
        self.assertFalse(dialog.conflict_panel.winfo_manager())
        self.assertEqual(dialog.save_button.cget("text"), "Save changes")

    def test_dropping_an_ineffective_new_rule(self):
        self.write_settings(self.home, {"deny": ["Read(~/**)", "Read(/x)"]})
        self.write_settings(self.home, {"deny": ["Read"]})
        app = self.open_app()
        dialog = self.review(app, allow=["Read(/a)", "Edit(/b)", "WebSearch"])

        self.assertEqual(len(dialog.conflicts), 2)
        self.assertEqual(dialog.save_button.cget("text"), "Save anyway")
        # The global rule is in another file, so it cannot be removed here.
        self.assertTrue(dialog.stronger_button.instate(["disabled"]))

        dialog.drop_unused()

        self.assertEqual(
            dialog.pending, {"permissions": {"allow": ["WebSearch"]}}
        )
        self.assertEqual(dialog.save_button.cget("text"), "Save changes")

    def test_removing_the_stronger_rule_instead(self):
        self.write_settings(
            self.project, {"deny": ["Read(/**)"]}, "settings.local.json"
        )
        app = self.open_app()
        dialog = self.review(app, deny=["Read(/**)"], allow=["Read(/a)"])
        dialog.remove_stronger()

        self.assertEqual(
            dialog.pending, {"permissions": {"deny": [], "allow": ["Read(/a)"]}}
        )
        self.assertIn("more access", dialog.message.get())

    def test_removing_one_rule_can_reveal_the_next_conflict(self):
        self.write_settings(self.home, {"ask": ["Read"]})
        app = self.open_app()
        dialog = self.review(app, deny=["Read(/**)"], allow=["Read(/a)"])
        dialog.remove_stronger()

        self.assertEqual(
            [(c.by_label, c.by_action) for c in dialog.conflicts],
            [("Global", "ask")]
        )

    def test_correcting_only_the_selected_conflict(self):
        app = self.open_app()
        dialog = self.review(
            app, deny=["Read(/**)"], allow=["Read(/a)", "Read(/b)"]
        )
        first = dialog.conflict_list.get_children()[0]
        dialog.conflict_list.selection_set(first)
        dialog.drop_unused()

        self.assertEqual(
            dialog.pending["permissions"]["allow"], ["Read(/b)"]
        )

    def test_removing_a_rule_that_was_never_saved_adds_no_access(self):
        dialog = self.review(
            self.open_app(), deny=["Read(/**)"], allow=["Read(/a)"]
        )
        dialog.remove_stronger()

        self.assertEqual(dialog.message.get(), "")

    def test_long_paths_are_shortened_so_the_scope_stays_visible(self):
        name = "long folder name " * 8 + "/end.txt"
        dialog = self.review(
            self.open_app(), deny=["Read(/**)"], allow=[f"Read(/{name})"]
        )
        text = dialog.conflict_list.item("0", "values")[0]

        self.assertLess(len(text), 75)
        self.assertIn("…", text)
        self.assertTrue(text.endswith("end.txt  (Personal)"), text)

    def test_undo_restores_the_requested_changes(self):
        app = self.open_app()
        requested = {"deny": ["Read(/**)"], "allow": ["Read(/a)"]}
        dialog = self.review(app, **requested)
        dialog.drop_unused()
        dialog.undo()

        self.assertEqual(dialog.pending, {"permissions": requested})
        self.assertEqual(len(dialog.conflicts), 1)

    def test_nothing_left_to_save_disables_saving(self):
        self.write_settings(self.home, {"deny": ["Read"]})
        dialog = self.review(self.open_app(), allow=["Read(/a)"])
        dialog.drop_unused()

        self.assertEqual(dialog.save_button.cget("state"), "disabled")
        dialog.save()
        self.assertFalse((self.project / ".claude").exists())

    def test_rule_disabled_in_another_file_can_be_avoided_here(self):
        self.write_settings(self.project, {"allow": ["Read(/a)"]})
        dialog = self.review(self.open_app(), deny=["Read(/**)", "WebFetch"])

        self.assertTrue(dialog.drop_button.instate(["disabled"]))
        dialog.remove_stronger()
        self.assertEqual(
            dialog.pending, {"permissions": {"deny": ["WebFetch"]}}
        )

    def test_saving_writes_the_corrected_rules(self):
        app = self.open_app()
        dialog = self.review(app, deny=["Read(/**)"], allow=["Read(/a)"])
        dialog.drop_unused()
        dialog.save()

        self.assertEqual(
            app.data, {"permissions": {"deny": ["Read(/**)"], "allow": []}}
        )
        self.assertFalse(dialog.winfo_exists())

    def test_shared_allow_mentions_workspace_trust(self):
        app = self.open_app()
        self.assertNotIn(
            "trust", self.review(app, allow=["Read(/a)"]).message.get()
        )

        app.scope.set("Shared")
        app.change_scope()
        self.assertIn(
            "trust", self.review(app, allow=["Read(/a)"]).message.get()
        )

    def test_overview_can_remove_existing_unused_rules(self):
        self.write_settings(
            self.project,
            {"deny": ["Read(/**)"], "allow": ["Read(/a)", "WebSearch"]},
            "settings.local.json"
        )
        app = self.open_app()

        with mock.patch.object(app, "confirm_save") as confirm:
            app.remove_unused_rules()

        self.assertEqual(confirm.call_args.args[0]["permissions"], {
            "deny": ["Read(/**)"], "allow": ["WebSearch"]
        })


class ModalWindows(AppTestCase):

    def test_dialogs_take_control_once_visible(self):
        app = self.open_app()
        app.deiconify()
        app.update()

        for open_dialog in (
            lambda: app.confirm_save({"permissions": {"allow": ["Read(/a)"]}}),
            app.open_manual_dialog
        ):
            open_dialog()
            dialog = app.winfo_children()[-1]
            dialog.wait_visibility()
            app.update()

            self.assertEqual(app.grab_current(), dialog)
            dialog.destroy()


if __name__ == "__main__":
    unittest.main()
