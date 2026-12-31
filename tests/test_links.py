"""Links and junctions around blocked and allowed places."""

import os
import unittest

from pathlib import Path
from unittest import mock

from claude_dialogs import LinksDialog
from claude_links import LinkCheck
from claude_rules import Source, absolute_location
from tests.helpers import AppTestCase


def make_link(link, target):
    """Make a junction on Windows, which needs no special rights."""

    if os.name == "nt":
        import _winapi
        _winapi.CreateJunction(str(target), str(link))
    else:
        link.symlink_to(target, target_is_directory=True)


class LinkTestCase(AppTestCase):

    check_links = True

    def setUp(self):
        super().setUp()
        self.private = self.home / "private"
        self.shared = self.home / "shared"

        for folder in (self.private, self.shared):
            folder.mkdir()
            (folder / "a.txt").touch()

    @staticmethod
    def rule(tool, path, end="/**"):
        return f"{tool}({absolute_location(path)}{end})"

    def find(self, only=None, **permissions):
        check = LinkCheck(
            [Source("Global", permissions, self.home / ".claude")],
            self.home, self.project, only
        )
        check.run()
        self.assertTrue(check.complete)
        return check.findings


class Findings(LinkTestCase):

    def test_a_link_out_of_a_blocked_folder(self):
        """The block does not cover the real place."""

        (self.private / "deep").mkdir()
        make_link(self.private / "deep" / "out", self.shared)
        found, = self.find(deny=[self.rule("Read", self.private)])
        self.assertTrue(found.serious)
        self.assertEqual(found.link, self.private / "deep" / "out")
        self.assertEqual(found.target, self.shared)
        self.assertEqual(found.fix, ("deny", self.rule("Read", self.shared)))
        self.assertIn("not blocked", found.text)

        # Nothing left to say once the real place is blocked too.
        self.assertEqual(self.find(deny=[
            self.rule("Read", self.private), self.rule("Read", self.shared)
        ]), [])

    def test_a_link_into_a_blocked_folder(self):
        """Claude Code checks where a link leads, so it stays blocked."""

        make_link(self.shared / "in", self.private)
        found, = self.find(
            allow=[self.rule("Read", self.shared)],
            deny=[self.rule("Read", self.private)]
        )
        self.assertFalse(found.serious)
        self.assertIn("stays blocked", found.text)
        self.assertIsNone(found.fix)

    def test_an_allowed_folder_with_a_link_elsewhere(self):
        make_link(self.shared / "out", self.private)
        found, = self.find(allow=[self.rule("Edit", self.shared)])
        self.assertFalse(found.serious)
        self.assertEqual(found.fix, ("allow", self.rule("Edit", self.private)))
        self.assertEqual(self.find(allow=[
            self.rule("Edit", self.shared), self.rule("Edit", self.private)
        ]), [])

    def test_a_rule_written_through_a_link(self):
        make_link(self.home / "alias", self.private)
        found = self.find(deny=[self.rule("Read", self.home / "alias")])

        # Elsewhere, Claude Code applies such a block to both places.
        self.assertEqual(len(found), os.name == "nt")

        if found:
            self.assertTrue(found[0].serious)
            self.assertEqual(
                found[0].fix, ("deny", self.rule("Read", self.private))
            )

        found, = self.find(allow=[
            self.rule("Read", self.home / "alias", "/**/*.txt")
        ])
        self.assertFalse(found.serious)
        self.assertEqual(found.fix, (
            "allow", self.rule("Read", self.private, "/**/*.txt")
        ))

    def test_links_that_change_nothing(self):
        (self.private / "real").mkdir()
        make_link(self.private / "inside", self.private / "real")
        make_link(self.private / "loop", self.private)
        self.assertEqual(
            self.find(deny=[self.rule("Read", self.private)]), []
        )

    def test_a_file_with_a_second_name(self):
        os.link(self.private / "a.txt", self.shared / "b.txt")
        found, = self.find(
            deny=[self.rule("Read", self.private / "a.txt", "")]
        )
        self.assertTrue(found.serious)
        self.assertIsNone(found.fix)

    def test_one_line_for_reading_and_editing(self):
        make_link(self.private / "out", self.shared)
        rules = [self.rule(tool, self.private) for tool in ("Read", "Edit")]
        self.assertEqual(len(self.find(deny=rules)), 1)

    def test_only_some_rules(self):
        make_link(self.private / "out", self.shared)
        self.assertEqual(self.find(
            only=set(), deny=[self.rule("Read", self.private)]
        ), [])

    def test_strange_rules_and_missing_places(self):
        self.assertEqual(self.find(
            deny=["Read", "Read(//**/.env)", "Read(.env)", "Bash(git *)",
                  "Read(!//c/a)", "Read(//q/none/**)", "Edit()",
                  self.rule("Read", self.home / "none")],
            allow=["Edit(./**)", "WebSearch"]
        ), [])

    def test_it_stops_in_time(self):
        with mock.patch("claude_links.MAX_SECONDS", 0):
            check = LinkCheck([Source("Global", {
                "deny": [self.rule("Read", self.home)]
            }, self.home)], self.home, None)
            check.run()

        self.assertFalse(check.complete)


class Awareness(LinkTestCase):

    def dialog(self, parent):
        return next((window for window in parent.winfo_children()
                     if isinstance(window, LinksDialog)), None)

    def review(self, app, path):
        app.add_manual_path(str(path), True)
        app.read_action.set("Block")
        app.apply_rules()
        return app.review

    def test_saving_a_block_with_a_way_around_it(self):
        make_link(self.private / "out", self.shared)
        app = self.open_app()
        review = self.review(app, self.private)

        # Shown once before saving, even if the user was quick.
        review.save()
        dialog = self.dialog(review)
        self.assertIsNotNone(dialog)
        self.assertNotIn("deny", app.data.get("permissions", {}))
        self.assertIn(str(self.shared), dialog.explanation.get())

        dialog.fix_button.invoke()
        self.assertFalse(dialog.winfo_exists())
        review.save()
        self.assertEqual(len(app.data["permissions"]["deny"]), 2)
        self.assertIn(
            self.rule("Read", self.shared), app.data["permissions"]["deny"]
        )

    def test_the_user_may_leave_it(self):
        make_link(self.private / "out", self.shared)
        app = self.open_app()
        review = self.review(app, self.private)
        review.save()
        self.dialog(review).destroy()
        self.assertTrue(review.link_row.winfo_manager())
        review.save()
        self.assertEqual(len(app.data["permissions"]["deny"]), 1)

    def test_no_interruption_without_links(self):
        app = self.open_app()
        self.review(app, self.private).save()
        self.assertEqual(len(app.data["permissions"]["deny"]), 1)

    def test_an_unfinished_check_says_so(self):
        app = self.open_app()

        with mock.patch("claude_links.MAX_SECONDS", 0):
            review = self.review(app, self.private)
            review.link_check.join()

        review.announce_links()
        self.assertTrue(review.link_row.winfo_manager())
        self.assertIn("not enough time", review.link_label.cget("text"))
        self.assertFalse(review.link_button.winfo_manager())
        review.save()
        self.assertEqual(len(app.data["permissions"]["deny"]), 1)

    def test_rules_for_the_current_project_in_global_settings(self):
        app = self.open_app()
        app.load_system()
        dialog = app.open_general_settings()
        dialog.project_files.set(True)
        dialog.review()
        app.review.save()
        self.assertIn("Edit(./**)", app.data["permissions"]["allow"])
        app.check_links()
        app.link_check.join(5)
        self.assertTrue(app.link_check.complete)

    def test_checking_saved_rules(self):
        make_link(self.private / "out", self.shared)
        self.write_settings(
            self.home, {"deny": [self.rule("Read", self.private)]}
        )
        app = self.open_app()
        app.load_system()
        app.check_links()
        app.link_check.join(5)
        app.show_links()
        self.dialog(app).fix_button.invoke()
        self.assertIn(
            self.rule("Read", self.shared),
            app.review.result()["permissions"]["deny"]
        )

    def test_rules_in_another_file_are_only_named(self):
        make_link(self.private / "out", self.shared)
        self.write_settings(
            self.home, {"deny": [self.rule("Read", self.private)]}
        )
        app = self.open_app()
        app.check_links()
        app.link_check.join(5)
        app.show_links()
        dialog = self.dialog(app)
        self.assertEqual(str(dialog.fix_button.state()), "('disabled',)")
        self.assertIn("Global", dialog.explanation.get())

    def test_checking_finds_nothing(self):
        app = self.open_app()
        app.check_links()
        app.link_check.join(5)
        app.show_links()
        self.assertIsNone(self.dialog(app))
        self.assertIn("No links", self.dialogs[-1][0])

    def test_a_highlighted_link_names_the_real_place(self):
        make_link(self.project / "alias", self.private)
        app = self.open_app()
        self.highlight(app, self.project / "alias")
        text = app.folder_summary.inside_text.get()
        self.assertIn(str(self.private), text)
        self.assertIn("either", text)


if __name__ == "__main__":
    unittest.main()
