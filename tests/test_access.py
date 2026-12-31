"""Rules that stop Claude from using its own folder."""

import json
import os
import unittest

from pathlib import Path
from unittest import mock

from claude_rules import (
    BLOCK_READS, Source, absolute_location, blocked_needs, diff_rules,
    recommended_access, remove_rules
)
from tests.helpers import AppTestCase


HOME = Path("C:/Users/me" if os.name == "nt" else "/home/me")
FOLDER = HOME / ".claude"
DRIVE = absolute_location(Path(HOME.anchor)) + "/**"

PRIVATE = [
    "Read(~/.claude/.credentials.json)",
    "Read(~/.claude.json)",
    "Read(~/.ssh/**)",
]


class BlockedNeeds(unittest.TestCase):

    def blocked(self, *deny, **others):
        source = Source("Global", {"deny": list(deny), **others}, FOLDER)
        return dict(blocked_needs(source, HOME, None, FOLDER))

    def test_denying_the_drive_blocks_everything(self):
        needs = self.blocked(f"Read({DRIVE})")[f"Read({DRIVE})"]

        self.assertEqual(len(needs), 4)

    def test_denying_edits_only_affects_what_claude_writes(self):
        self.assertEqual(
            self.blocked(f"Edit({DRIVE})"),
            {f"Edit({DRIVE})": ["memory", "plans"]}
        )

    def test_forms_that_cover_the_folder(self):
        for rule in (
            "Read", "Read(~/**)", "Read(~/.claude/**)", "Read(~/.claude)",
            "Read(//**)", "Read(/**)"
        ):
            self.assertIn(rule, self.blocked(rule), rule)

    def test_one_need(self):
        self.assertEqual(
            self.blocked("Read(~/.claude/projects/**)"),
            {"Read(~/.claude/projects/**)": ["memory", "saved tool results"]}
        )
        self.assertEqual(
            list(self.blocked("Read(~/.claude/skills/**)").values()),
            [["skills and other instructions"]]
        )

    def test_unrelated_rules_are_ignored(self):
        self.assertEqual(self.blocked(
            *PRIVATE, "Read(~/Documents/**)", "Bash(rm *)", "WebFetch",
            "Read(~/.claude/skills/one/**)", "Read(//**/.env)",
            allow=[f"Read({DRIVE})"], ask=[f"Read({DRIVE})"]
        ), {})


class RecommendedAccess(unittest.TestCase):

    def recommend(self, data, blocking, folder=FOLDER):
        return recommended_access(data, blocking, HOME, folder)

    def test_replaces_only_the_blocking_rules(self):
        data = {
            "model": "x",
            "permissions": {
                "deny": ["Read(//z/**)", f"Read({DRIVE})"],
                "allow": ["WebSearch"],
            }
        }
        updated = self.recommend(data, [f"Read({DRIVE})"])

        self.assertEqual(updated, {
            "model": "x",
            "permissions": {
                "deny": ["Read(//z/**)", *PRIVATE],
                "allow": ["WebSearch"],
                BLOCK_READS: True,
            }
        })
        self.assertEqual(len(data["permissions"]["deny"]), 2)

    def test_repeating_it_changes_nothing(self):
        once = self.recommend({}, [])

        self.assertEqual(self.recommend(once, []), once)

    def test_recommendation_does_not_block_claude(self):
        source = Source(
            "Global", self.recommend({}, [])["permissions"], FOLDER
        )
        self.assertEqual(blocked_needs(source, HOME, None, FOLDER), [])

    def test_moved_settings_folder(self):
        folder = HOME / "elsewhere"
        deny = self.recommend({}, [], folder)["permissions"]["deny"]

        location = absolute_location(folder)
        self.assertEqual(deny, [
            f"Read({location}/.credentials.json)",
            f"Read({location}/.claude.json)",
            "Read(~/.ssh/**)",
        ])

    def test_setting_is_listed_and_removable(self):
        updated = self.recommend({}, [])

        self.assertIn(("+", "setting", BLOCK_READS), diff_rules({}, updated))

        without = remove_rules(updated, {("setting", BLOCK_READS)})
        self.assertNotIn(BLOCK_READS, without["permissions"])


class AccessWarning(AppTestCase):

    def setUp(self):
        super().setUp()
        drive = absolute_location(Path(self.home.anchor))
        self.rules = [f"Read({drive}/**)", f"Edit({drive}/**)"]

    def review_drive_deny(self, app):
        app.confirm_save({"permissions": {"deny": self.rules}})
        return app.review

    def global_settings(self):
        path = self.home / ".claude" / "settings.json"
        return json.loads(path.read_text("utf-8"))["permissions"]

    def test_warning_names_what_stops_working(self):
        dialog = self.review_drive_deny(self.open_app(project=False))

        self.assertTrue(dialog.access_panel.winfo_manager())
        self.assertIn("memory", dialog.access_text.get())
        self.assertEqual(dialog.save_button.cget("text"), "Save anyway")

    def test_harmless_rules_show_no_warning(self):
        app = self.open_app()
        app.confirm_save({"permissions": {"deny": ["Read(/secrets/**)"]}})

        self.assertFalse(app.review.access_panel.winfo_manager())

    def test_accepting_replaces_the_rules_after_saving(self):
        dialog = self.review_drive_deny(self.open_app(project=False))
        dialog.accept_button.invoke()

        self.assertFalse((self.home / ".claude" / "settings.json").exists())
        dialog.save()

        self.assertEqual(
            self.global_settings(), {"deny": PRIVATE, BLOCK_READS: True}
        )

    def test_accepting_can_be_undone(self):
        dialog = self.review_drive_deny(self.open_app(project=False))
        dialog.accept_button.invoke()
        dialog.undo()

        self.assertEqual(dialog.pending["permissions"]["deny"], self.rules)
        self.assertTrue(dialog.access_buttons.winfo_manager())

    def test_accepting_warns_about_loosening_saved_rules(self):
        self.write_settings(self.home, {"deny": self.rules})
        app = self.open_app(project=False)
        app.confirm_save({"permissions": {"deny": self.rules, "ask": ["X"]}})
        app.review.accept_button.invoke()

        self.assertIn("more access", app.review.message.get())

    def test_rejecting_keeps_the_rules_and_does_not_ask_again(self):
        app = self.open_app(project=False)
        dialog = self.review_drive_deny(app)
        dialog.keep_button.invoke()

        self.assertFalse(dialog.access_panel.winfo_manager())
        self.assertEqual(dialog.save_button.cget("text"), "Save changes")
        dialog.save()
        self.assertEqual(self.global_settings(), {"deny": self.rules})

        app.confirm_save({"permissions": {"deny": [*self.rules, "X"]}})
        self.assertFalse(app.review.access_panel.winfo_manager())

    def test_links_open_the_official_documentation(self):
        dialog = self.review_drive_deny(self.open_app(project=False))

        with mock.patch("webbrowser.open") as opened:
            for link in dialog.doc_links:
                link.invoke()

        urls = [call.args[0] for call in opened.call_args_list]
        self.assertEqual(len(urls), 3)

        for url in urls:
            self.assertTrue(url.startswith("https://code.claude.com/docs/"))

    def test_links_are_readable_in_both_themes(self):
        app = self.open_app(project=False)

        for theme in ("Light", "Dark"):
            app.set_theme(theme)
            dialog = self.review_drive_deny(app)
            dialog.update()

            for link in dialog.doc_links:
                self.assertGreater(link.winfo_reqwidth(), 100, theme)

            dialog.destroy()

    def test_existing_block_is_mentioned_without_saving(self):
        self.write_settings(self.home, {"deny": self.rules})
        app = self.open_app(project=False)

        self.assertIn("skills", app.summary.get())

    def test_buttons_stay_visible_at_the_smallest_size(self):
        app = self.open_app(project=False)
        app.deiconify()
        app.confirm_save({"permissions": {
            "deny": self.rules, "allow": ["Read(~/a)"]
        }})
        dialog = app.review
        dialog.geometry("{}x{}".format(*dialog.minsize()))
        dialog.update()

        for widget in (
            dialog.accept_button, dialog.keep_button, dialog.save_button,
            dialog.drop_button, *dialog.doc_links
        ):
            bottom = widget.winfo_rooty() + widget.winfo_height()
            right = widget.winfo_rootx() + widget.winfo_width()
            self.assertLessEqual(
                bottom, dialog.winfo_rooty() + dialog.winfo_height()
            )
            self.assertLessEqual(
                right, dialog.winfo_rootx() + dialog.winfo_width()
            )
            self.assertGreaterEqual(
                widget.winfo_height(), widget.winfo_reqheight()
            )

        # The heading and at least two changes.
        self.assertGreater(dialog.changes.tree.winfo_height(), 75)


class RecommendedMenu(AppTestCase):

    def test_menu_offers_it(self):
        app = self.open_app()
        labels = [
            app.permissions_menu.entrycget(index, "label")
            for index in range(app.permissions_menu.index("end") + 1)
            if app.permissions_menu.type(index) != "separator"
        ]
        self.assertIn("Apply recommended Claude access...", labels)

    def test_applies_to_global_settings_after_review(self):
        app = self.open_app()
        app.apply_recommended_access()

        self.assertTrue(app.global_mode)
        self.assertTrue(app.review.access_panel.winfo_manager())
        self.assertFalse(app.review.access_buttons.winfo_manager())
        app.review.save()

        path = self.home / ".claude" / "settings.json"
        saved = json.loads(path.read_text("utf-8"))["permissions"]
        self.assertEqual(saved, {"deny": PRIVATE, BLOCK_READS: True})
        self.assertFalse((self.project / ".claude").exists())

    def test_says_when_it_is_already_applied(self):
        app = self.open_app(project=False)
        app.apply_recommended_access()
        app.review.save()
        self.dialogs.clear()
        app.apply_recommended_access()

        self.assertEqual(len(self.dialogs), 1)

    def test_setting_can_be_removed_from_current_permissions(self):
        self.write_settings(self.home, {BLOCK_READS: True, "deny": ["X"]})
        app = self.open_app(project=False)

        for choice in ("Markers", "Rows"):
            app.rules.sort_by("access")
            app.set_rule_colors(choice)

        for item, row in app.rules.row_items.items():
            if row.action == "setting":
                app.rules.tree.selection_set(item)

        app.remove_rules()
        self.assertEqual(
            app.review.pending, {"permissions": {"deny": ["X"]}}
        )

    def test_folder_summary_mentions_the_block(self):
        self.write_settings(self.home, {BLOCK_READS: True})
        app = self.open_app(project=False)
        self.highlight(app, Path(self.home.anchor))

        self.assertIn(
            "outside the project", app.folder_summary.inside_text.get()
        )


if __name__ == "__main__":
    unittest.main()
