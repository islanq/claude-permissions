from pathlib import Path
from unittest import mock

from claude_permission_map import ITEMS_PER_PAGE
from claude_rules import absolute_location
from tests.helpers import AppTestCase


class PermissionMapTests(AppTestCase):

    def open_map(self, app):
        app.tabs.select(app.map_tab)
        app.update()
        return app.permission_map

    def test_tool_filter_and_explorer_navigation_share_the_same_rows(self):
        doc = self.project / "doc.txt"
        doc.touch()
        (self.project / "other.txt").touch()
        self.write_settings(self.project, {
            "allow": ["Read(/doc.txt)"],
            "ask": ["Edit(/doc.txt)"],
        }, "settings.local.json")
        app = self.open_app()
        item = self.find_item(app, doc)
        self.check(app, self.project / "other.txt")
        checked = app.checked.copy()
        self.assertIsNone(app.permission_map)

        with mock.patch.object(Path, "iterdir",
                               side_effect=AssertionError("unexpected scan")):
            view = self.open_map(app)
            self.assertEqual(view.items.set(item, "decision"), "Allowed")
            view.tool.set("Edit")
            view.change_filter()
            self.assertEqual(view.items.set(item, "decision"), "Asks first")
            view.apply_filter("Asks first")
            self.assertEqual(view.items.get_children(), (item,))
            view.items.selection_set(item)
            app.update()
            self.assertIn(
                "Edit(/doc.txt) (Personal settings)",
                view.details.get("1.0", "end")
            )
            view.open_explorer()
            app.update()

        self.assertEqual(app.tree.focus(), item)
        self.assertEqual(app.checked, checked)

    def test_open_folder_loads_one_level_and_can_return_to_parent(self):
        folder = self.project / "src"
        child = folder / "deep"
        child.mkdir(parents=True)
        (child / "file.txt").touch()
        app = self.open_app()
        view = self.open_map(app)
        item = self.find_item(app, folder)
        view.select_tile(item)
        view.open_selected()

        self.assertEqual([row.name for row in view.rows], ["deep"])
        self.assertEqual(view.coverage.get(), "1 loaded item.")
        self.assertNotIn(child / "file.txt", app.paths.values())
        view.breadcrumbs.invoke(0)
        self.assertEqual(view.folder, app.project_item)
        self.assertEqual([row.name for row in view.rows], ["src"])

    def test_global_folder_is_unopened_until_explicitly_loaded(self):
        app = self.open_app(project=False)
        drive = app.tree.get_children(app.tree.get_children()[0])[0]
        app.tree.focus(drive)
        with mock.patch.object(Path, "iterdir", side_effect=PermissionError):
            view = self.open_map(app)
            self.assertIn("have not been loaded", view.coverage.get())
            view.load.invoke()
        self.assertIn("could not be read", view.coverage.get())
        self.assertFalse(view.rows)

    def test_partial_listing_keeps_loaded_items_and_marks_coverage(self):
        folder = self.project / "src"
        folder.mkdir()
        (folder / "first.txt").touch()
        unavailable = folder / "second.txt"
        unavailable.touch()
        app = self.open_app()
        view = self.open_map(app)
        original = app.is_folder

        def is_folder(path):
            if path == unavailable:
                raise PermissionError("could not read an entry")
            return original(path)

        view.select_tile(self.find_item(app, folder))
        with mock.patch.object(app, "is_folder", side_effect=is_folder):
            view.open_selected()
        self.assertEqual([row.name for row in view.rows], ["first.txt"])
        self.assertIn("listing is incomplete", view.coverage.get())

    def test_link_uses_target_rule_and_cannot_be_opened_in_map(self):
        target = self.home / "target"
        target.mkdir()
        link = self.project / "link"
        link.mkdir()
        rule = f"Read({absolute_location(target)}/**)"
        self.write_settings(self.home, {"deny": [rule]})
        self.write_settings(self.project, {
            "allow": ["Read(/link/**)", "Edit(/link/**)"]
        }, "settings.local.json")
        with mock.patch("claude_permissions.is_link",
                        side_effect=lambda path: path == link), mock.patch(
            "claude_permissions.real_place", return_value=target
        ):
            app = self.open_app()
        view = self.open_map(app)
        item = self.find_item(app, link)
        view.select_tile(item)
        self.assertEqual(view.items.set(item, "decision"), "Blocked")
        self.assertTrue(view.open.instate(["disabled"]))
        details = view.details.get("1.0", "end")
        self.assertIn(f"{rule} (Global settings)", details)
        self.assertIn("The link target limits this decision", details)

    def test_reload_and_save_distinguish_unreadable_rules_from_default(self):
        file = self.project / "example.txt"
        file.touch()
        shared = self.write_settings(self.project, {}, "settings.json")
        app = self.open_app()
        view = self.open_map(app)
        item = self.find_item(app, file)

        self.assertEqual(view.items.set(item, "decision"), "No matching rule")
        shared.write_text("invalid", encoding="utf-8")
        app.reload_settings()
        self.assertIn("Incomplete settings", view.sources.get())
        self.assertIn("Could not check Shared settings", view.details.get("1.0", "end"))

        shared.write_text("{}", encoding="utf-8")
        self.assertTrue(app.save_settings({
            "permissions": {"deny": ["Read(/example.txt)"]}
        }))
        self.assertNotIn("Incomplete settings", view.sources.get())
        self.assertEqual(view.items.set(item, "decision"), "Blocked")

    def test_paging_keeps_totals_and_updates_both_views(self):
        for index in range(ITEMS_PER_PAGE + 2):
            (self.project / f"file{index:03}.txt").touch()
        app = self.open_app()
        view = self.open_map(app)

        self.assertEqual(len(view.items.get_children()), ITEMS_PER_PAGE)
        view.next.invoke()
        self.assertEqual(len(view.items.get_children()), 2)
        self.assertEqual(len(view.tiles.rows), 2)
        self.assertIn(str(ITEMS_PER_PAGE + 2), view.counts.get())
        self.assertTrue(view.next.instate(["disabled"]))

    def test_canvas_renders_and_recolors_at_the_minimum_window_size(self):
        (self.project / "file.txt").touch()
        app = self.open_app()
        app.geometry("{}x{}".format(*app.minsize()))
        app.deiconify()
        view = self.open_map(app)
        app.update()

        self.assertEqual(len(view.tiles.drawn_items), 1)
        self.assertGreater(view.items.winfo_height(), 25)
        self.assertEqual(view.bar.winfo_width(), view.tiles.winfo_width())
        for mode in ("Light", "Dark"):
            app.theme.set(mode)
            app.apply_theme()
            app.update()
            self.assertEqual(
                view.tiles.cget("background"), app.palette["window"]
            )
