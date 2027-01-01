"""Window positions, cautions, command rules and the permissions list."""

import base64
import os
import tkinter as tk
import unittest
import zlib

from pathlib import Path
from unittest import mock

import claude_icons

from claude_commands import command_rule, read_command
from claude_links import LinkCheck
from claude_rules import Source
from claude_theme import centered
from claude_views import fit_column
from tests.helpers import AppTestCase
from tests.test_broker import broker


SCREEN = (0, 0, 1920, 1080)


class Positions(unittest.TestCase):

    def test_over_the_middle_of_the_parent(self):
        self.assertEqual(
            centered((400, 200), (500, 300, 1000, 600), SCREEN), (800, 500)
        )

    def test_it_stays_on_the_screen(self):
        self.assertEqual(
            centered((800, 600), (1700, 900, 300, 200), SCREEN), (1120, 480)
        )
        self.assertEqual(
            centered((800, 600), (-100, -50, 300, 200), SCREEN), (0, 0)
        )

    def test_a_screen_on_the_left(self):
        self.assertEqual(
            centered((400, 200), (-1900, 100, 1000, 600),
                     (-1920, 0, 3840, 1080)),
            (-1600, 300)
        )


class Windows(AppTestCase):

    def test_every_window_opens_over_the_app(self):
        self.write_settings(self.home, {"allow": ["Bash(npm test)"]})
        app = self.open_app()
        app.geometry("1100x750+300+120")
        app.deiconify()
        app.update()

        for name in (
            "open_help", "view_json", "open_recipes", "open_commands",
            "open_general_settings", "open_manual_dialog"
        ):
            before = set(app.winfo_children())
            getattr(app, name)()
            app.update()
            window, = (
                child for child in app.winfo_children()
                if child not in before and isinstance(child, tk.Toplevel)
            )

            with self.subTest(name):
                self.assertTrue(window.winfo_viewable())
                # In the middle, unless the screen is too small for that.
                middle = app.winfo_rootx() + (
                    app.winfo_width() - window.winfo_width()
                ) / 2
                last = app.winfo_screenwidth() - window.winfo_width()
                self.assertAlmostEqual(
                    window.winfo_x(), max(0, min(middle, last)), delta=12
                )
                self.assertGreater(window.winfo_y(), 0)

            window.destroy()


def pixels(png):
    """Return the header and the unpacked pixels of a PNG from the app."""

    start = png.index(b"IDAT")
    length = int.from_bytes(png[start - 4:start])
    return png[:start - 4], zlib.decompress(png[start + 4:start + 4 + length])


class RequestIcon(unittest.TestCase):

    def test_it_is_the_icon_of_the_app(self):
        # The skill also works without the app, so it has its own copy.
        # Python versions pack the same pixels differently.
        for size, data in broker.ICONS.items():
            self.assertEqual(
                pixels(base64.b64decode(data)),
                pixels(claude_icons.app_icon(size))
            )


class SaveButton(AppTestCase):

    def review(self, rules):
        app = self.open_app()
        app.confirm_save({"permissions": rules})
        app.update()
        return app, app.review

    def test_plain_changes_keep_the_usual_color(self):
        app, review = self.review({"allow": ["Read(/docs/**)"]})
        self.assertEqual(
            review.save_button.cget("background"), app.palette["selected"]
        )

    def test_it_is_yellow_when_a_link_leaves_something_open(self):
        app, review = self.review({"deny": ["Read(//c/x/**)"]})
        found = mock.Mock(serious=True)
        review.link_check = mock.Mock(findings=[found], complete=True)
        review.link_check.is_alive.return_value = False
        review.announce_links()
        self.assertEqual(
            review.save_button.cget("background"), app.palette["caution"]
        )
        self.assertEqual(
            str(review.link_label.cget("style")), "Caution.TLabel"
        )

        # It follows a change of the theme.
        app.set_theme("Dark" if not app.palette["dark"] else "Light")
        self.assertEqual(
            review.save_button.cget("background"), app.palette["caution"]
        )

        # Changing the rules starts over.
        review.link_check.findings = []
        review.update_caution()
        self.assertEqual(
            review.save_button.cget("background"), app.palette["selected"]
        )

    def test_a_link_to_a_covered_place_is_no_caution(self):
        app, review = self.review({"deny": ["Read(//c/x/**)"]})
        review.link_check = mock.Mock(
            findings=[mock.Mock(serious=False)], complete=True
        )
        review.link_check.is_alive.return_value = False
        review.announce_links()
        self.assertEqual(
            review.save_button.cget("background"), app.palette["selected"]
        )


class CommandRules(unittest.TestCase):

    def test_rules(self):
        for arguments, rule in (
            (("PowerShell", "Get-Command cto", False),
             "PowerShell(Get-Command cto)"),
            (("Bash", " npm test ", True), "Bash(npm test *)"),
            (("Bash", "npm *", True), "Bash(npm *)"),
        ):
            self.assertEqual(command_rule(*arguments), rule)

        for command in ("", "  ", "one\ntwo"):
            with self.assertRaises(ValueError):
                command_rule("Bash", command, False)

    def test_a_whole_rule_can_be_pasted(self):
        self.assertEqual(
            read_command("PowerShell(Get-Command cto)", "Bash"),
            ("PowerShell", "Get-Command cto")
        )
        self.assertEqual(read_command("echo (1)", "Bash"),
                         ("Bash", "echo (1)"))


class CommandsWindow(AppTestCase):

    def open_commands(self):
        self.write_settings(self.home, {
            "allow": ["Bash(npm test)", "Read(//c/x/**)"],
            "deny": ["PowerShell(Stop-Computer *)"]
        })
        app = self.open_app(project=False)
        return app, app.open_commands()

    def add(self, window, shell, command, access, more=False):
        window.shell.set(shell)
        window.command.set(command)
        window.access.set(access)
        window.more.set(more)
        window.add()

    def test_it_lists_the_saved_commands_only(self):
        _, window = self.open_commands()
        self.assertEqual(window.entries, {
            "Bash(npm test)": "allow", "PowerShell(Stop-Computer *)": "deny"
        })
        self.assertEqual(window.changes(), [])
        self.assertEqual(str(window.review_button.cget("state")), "disabled")

    def test_several_changes_are_reviewed_together(self):
        app, window = self.open_commands()
        self.add(window, "PowerShell", "Get-Command cto", "Allow")
        self.add(window, "Bash", "git push", "Ask first", more=True)
        self.add(window, "Bash", "npm test", "Ask first")
        window.table.selection_set("PowerShell(Stop-Computer *)")
        window.remove()

        with mock.patch.object(app, "confirm_save") as confirm:
            window.review()

        permissions = confirm.call_args.args[0]["permissions"]
        self.assertEqual(permissions["allow"],
                         ["Read(//c/x/**)", "PowerShell(Get-Command cto)"])
        self.assertEqual(permissions["ask"],
                         ["Bash(npm test)", "Bash(git push *)"])
        self.assertEqual(permissions["deny"], [])

    def test_removing_twice_keeps_a_saved_rule(self):
        _, window = self.open_commands()
        self.add(window, "Bash", "new", "Allow")

        for rule in ("Bash(npm test)", "Bash(new)"):
            window.table.selection_set(rule)
            window.remove()

        self.assertNotIn("Bash(new)", window.entries)
        self.assertEqual(window.changes(), [("default", "Bash(npm test)")])

        window.table.selection_set("Bash(npm test)")
        window.remove()
        self.assertEqual(window.changes(), [])

    def test_it_warns_about_every_command(self):
        _, window = self.open_commands()
        window.access.set("Allow")
        window.command.set("*")
        self.assertIn("every", window.meaning.get())

        window.command.set("")
        self.assertTrue(window.add_button.instate(["disabled"]))


class PermissionsList(AppTestCase):

    def open_rules(self):
        self.write_settings(self.home, {
            "deny": ["Read(//srv/a/**)"],
            "allow": ["Edit(//srv/b/**)", "Bash(npm *)", "Read(//srv/c/**)"],
        })
        return self.open_app(project=False).rules

    def test_groups(self):
        view = self.open_rules()

        for choice, groups in (
            ("Permission", ["Read files", "Edit files", "Run commands"]),
            ("Access", ["Blocked", "Allowed"]),
            ("Nothing", [])
        ):
            view.group_by.set(choice)
            view.refresh()
            with self.subTest(choice):
                self.assertCountEqual(
                    [group for group, _ in view.visible_groups()], groups
                )
                self.assertEqual(len(view.visible_rows()), 4)

    def test_collapsed_groups_belong_to_their_grouping(self):
        view = self.open_rules()
        view.group_by.set("Access")
        view.refresh()
        view.set_all_open(False)
        view.group_by.set("Permission")
        view.refresh()
        self.assertTrue(all(o for _, o in view.visible_groups()))
        view.group_by.set("Access")
        view.refresh()
        self.assertFalse(any(o for _, o in view.visible_groups()))

    def test_filters_work_together_and_clear(self):
        view = self.open_rules()
        view.filters["tool"].set("Read files")
        view.filters["access"].set("Allowed")
        view.refresh()
        self.assertEqual([row.rule for row in view.visible_rows()],
                         ["Read(//srv/c/**)"])
        self.assertIn("1 of 4", view.count.get())

        view.clear_filters()
        self.assertEqual(len(view.visible_rows()), 4)

    def test_a_filter_without_rules_resets(self):
        view = self.open_rules()
        view.filters["tool"].set("Run commands")
        view.set_rows([row for row in view.all_rows if row.tool != "Bash"])
        self.assertEqual(view.filters["tool"].get(),
                         "All permissions")
        self.assertEqual(len(view.visible_rows()), 3)

    def test_only_rules_with_no_effect(self):
        self.write_settings(self.home, {
            "deny": ["Read(//srv/a/**)"],
            "allow": ["Read(//srv/a/b/**)", "Read(//srv/c/**)"],
        })
        view = self.open_app(project=False).rules
        view.unused.set(True)
        view.refresh()
        self.assertEqual([row.rule for row in view.visible_rows()],
                         ["Read(//srv/a/b/**)"])

    def test_links_are_shown_but_are_not_rules(self):
        view = self.open_rules()
        view.set_links({
            ("deny", "Read(//srv/a/**)"): [
                (Path("/srv/a/link"), Path("/else"), "Still open", True)
            ]
        })
        self.assertEqual(len(view.visible_rows()), 4)
        item, = (i for i, row in view.row_items.items()
                 if row.rule == "Read(//srv/a/**)")
        link, = view.tree.get_children(item)
        self.assertIn("Still open", view.tree.item(link, "values"))

        # Removing what is selected must not reach the rule through a link.
        view.tree.selection_set(link)
        self.assertEqual(view.selected_rows(), [])

    def test_double_click_on_a_separator_fits_the_column(self):
        view = self.open_rules()
        app = view.winfo_toplevel()
        app.geometry("1250x820")
        app.deiconify()
        app.tabs.select(1)
        app.update()
        tree = view.tree
        before = view.sort_column, view.descending
        tree.column("tool", width=60)
        app.update()
        edge = tree.column("#0", "width") + 60

        for x in (edge - 2, edge + 2):
            tree.column("tool", width=60)
            app.update()
            self.assertEqual(tree.identify_region(x, 8), "separator")

            # Far apart in time, so that each pair is its own double click.
            for event in ("<Button-1>", "<ButtonRelease-1>") * 2:
                tree.event_generate(event, x=x, y=8, time=x * 10_000)
            app.update()
            with self.subTest(x - edge):
                self.assertGreater(tree.column("tool", "width"), 70)

        self.assertEqual((view.sort_column, view.descending), before)

    def test_fitting_a_column(self):
        view = self.open_rules()
        view.group_by.set("Nothing")
        view.refresh()
        view.tree.column("rule", width=40)
        fit_column(view.tree, "rule")
        fitted = view.tree.column("rule", "width")
        self.assertGreater(fitted, 80)

        view.all_rows[0] = view.all_rows[0]._replace(rule="x" * 120)
        view.refresh()
        fit_column(view.tree, "rule")
        self.assertGreater(view.tree.column("rule", "width"), fitted)


class AllLinks(AppTestCase):

    check_links = True

    def make_link(self, link, target):
        if os.name == "nt":
            import _winapi
            _winapi.CreateJunction(str(target), str(link))
        else:
            link.symlink_to(target)

    def test_covered_links_are_listed_too(self):
        outside = self.home / "outside"
        outside.mkdir()
        self.make_link(self.project / "out", outside)
        (self.project / "real").mkdir()
        self.make_link(self.project / "inside", self.project / "real")

        source = Source(
            "Personal", {"allow": ["Read(/**)"]}, self.project
        )
        check = LinkCheck([source], self.home, self.project)
        check.run()
        self.assertEqual(
            {(item.link.name, item.target.name, item.result)
             for item in check.links},
            {("out", "outside", "May still ask"),
             ("inside", "real", "Covered too")}
        )

    def test_the_checkbox_shows_them(self):
        outside = self.home / "outside"
        outside.mkdir()
        self.make_link(self.project / "out", outside)
        self.write_settings(
            self.project, {"deny": ["Read(/**)"]}, "settings.local.json"
        )
        app = self.open_app()
        app.rules.links_shown.set(True)
        app.show_rule_links()

        for _ in range(200):
            app.update()
            if app.rules.links:
                break
            app.after(20)

        (found,), = app.rules.links.values()
        self.assertEqual(found[2:], ("Still open", True))

        app.rules.links_shown.set(False)
        app.show_rule_links()
        self.assertEqual(app.rules.links, {})


if __name__ == "__main__":
    unittest.main()
