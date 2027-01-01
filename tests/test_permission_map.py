from pathlib import Path
from unittest import mock

from claude_permission_map import ITEMS_PER_PAGE, decision_color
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
        view.up.invoke()
        self.assertEqual(view.folder, app.project_item)
        self.assertEqual([row.name for row in view.rows], ["src"])

    def test_focused_global_folder_loads_as_soon_as_the_map_opens(self):
        app = self.open_app(project=False)
        drive = app.tree.get_children(app.tree.get_children()[0])[0]
        app.tree.focus(drive)
        with mock.patch.object(Path, "iterdir", autospec=True,
                               side_effect=PermissionError) as listing:
            view = self.open_map(app)
        listing.assert_called_once_with(app.paths[drive])
        self.assertIn("could not be read", view.coverage.get())
        self.assertFalse(view.rows)

    def test_choose_folder_opens_it_without_leaving_the_map(self):
        chosen = self.home / "documents"
        child = chosen / "reports"
        child.mkdir(parents=True)
        (child / "summary.txt").touch()
        app = self.open_app(project=False)
        with mock.patch.object(Path, "iterdir") as listing:
            view = self.open_map(app)
        listing.assert_not_called()
        self.assertTrue(view.start.winfo_manager())

        with mock.patch("tkinter.filedialog.askdirectory",
                        return_value=str(chosen)):
            view.start_choose.invoke()

        self.assertEqual(app.tabs.select(), str(app.map_tab))
        self.assertEqual(view.path, chosen)
        self.assertFalse(view.start.winfo_manager())
        self.assertEqual([row.name for row in view.rows], ["reports"])
        self.assertNotIn(child / "summary.txt", app.paths.values())
        self.assertFalse(app.checked)
        view.select_tile(self.find_item(app, child))
        view.open_explorer()
        self.assertEqual(app.paths[app.tree.focus()], child)
        self.assertFalse(app.checked)

    def test_starting_location_loads_directly_from_the_map(self):
        (self.home / "example.txt").touch()
        app = self.open_app(project=False)
        view = self.open_map(app)
        view.start_shortcut.invoke()

        self.assertEqual(view.path, self.home)
        self.assertEqual([row.name for row in view.rows], ["example.txt"])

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

        self.assertEqual(view.items.set(item, "decision"), "Uses permission mode")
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
        self.assertIn(str(ITEMS_PER_PAGE + 2), view.range_text.get())
        self.assertTrue(view.next.instate(["disabled"]))

    def test_canvas_renders_and_recolors_at_the_minimum_window_size(self):
        (self.project / "file.txt").touch()
        app = self.open_app()
        app.geometry("{}x{}".format(*app.minsize()))
        app.deiconify()
        view = self.open_map(app)
        app.update()

        self.assertEqual(len(view.tiles.drawn_items), 1)
        self.assertEqual(view.bar.winfo_width(), view.tiles.winfo_width())
        for mode in ("Light", "Dark"):
            app.theme.set(mode)
            app.apply_theme()
            app.update()
            self.assertEqual(
                view.tiles.cget("background"), app.palette["window"]
            )
            tile = view.tiles.find_withtag("tile0")[0]
            self.assertEqual(
                view.tiles.itemcget(tile, "outline"),
                decision_color(app.palette, "default")
            )
            self.assertNotEqual(
                view.tiles.itemcget(tile, "fill"), app.palette["field"]
            )
            self.assertIn("permission mode", view.counts.get())
        view.view.set("List")
        view.select_view()
        app.update()
        self.assertTrue(view.items.winfo_ismapped())
        self.assertGreater(view.items.winfo_height(), 60)
        self.assertFalse(view.tiles.winfo_ismapped())
