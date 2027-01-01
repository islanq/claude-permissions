from pathlib import Path
from unittest import mock

from tests.helpers import AppTestCase


class WaterfallTests(AppTestCase):
    def rules(self, **permissions):
        return self.write_settings(
            self.project, permissions, "settings.local.json"
        )

    def open_waterfall(self, app):
        app.tabs.select(app.waterfall_tab)
        app.update()
        return app.waterfall

    def test_trace_from_map_compares_with_parent_without_loading_children(self):
        folder = self.project / "private"
        folder.mkdir()
        (folder / "unopened.txt").touch()
        self.rules(allow=["Read"], deny=["Read(/private/**)"])
        app = self.open_app()
        item = self.find_item(app, folder)
        app.tabs.select(app.map_tab)
        app.update()
        app.permission_map.select_tile(item)

        with mock.patch.object(Path, "iterdir") as listing:
            app.permission_map.trace.invoke()
            app.update()
            view = app.waterfall
            details = view.details.get("1.0", "end")
            self.assertEqual(view.selected, item)
            self.assertIn("Allowed → Blocked", details)
            self.assertIn("Compared with project", details)
            self.assertIn("Read(/private/**)", details)
            self.assertTrue(view.details.tag_ranges("rule"))
            self.assertEqual(view.toggle.cget("text"), "Load children")
        listing.assert_not_called()

        view.toggle.invoke()
        self.assertIn(folder / "unopened.txt", app.paths.values())
        self.assertFalse(app.checked)

    def test_spotlight_distinguishes_deciding_and_overridden_matches(self):
        photos = self.project / "photos"
        private = photos / "private"
        private.mkdir(parents=True)
        (photos / "cover.png").touch()
        (private / "sensitive.png").touch()
        (self.project / "other").mkdir()
        self.rules(allow=["Read(/photos/**)"], deny=["Read(/photos/private/**)"])
        app = self.open_app()
        view = self.open_waterfall(app)
        photos_id = self.find_item(app, photos)
        view.select(photos_id)
        view.toggle.invoke()
        private_id = self.find_item(app, private)
        view.select(private_id)
        view.toggle.invoke()
        view.select(photos_id)
        view.toggle.invoke()
        self.assertNotIn(private_id, view.canvas.positions)

        with mock.patch.object(Path, "iterdir") as listing:
            view.rule_button.invoke()
            app.update()
            self.assertEqual(view.matches, {
                photos_id: "decides",
                private_id: "also",
                self.find_item(app, photos / "cover.png"): "decides",
                self.find_item(app, private / "sensitive.png"): "also",
            })
            self.assertIn(private_id, view.canvas.positions)
            self.assertIn("4 loaded matches", view.summary.get())
            view.next_match.invoke()
            self.assertEqual(view.selected, private_id)
            view.clear.invoke()
            self.assertFalse(view.matches)
        listing.assert_not_called()

    def test_same_decision_can_come_from_a_different_rule(self):
        folder = self.project / "docs"
        folder.mkdir()
        self.rules(allow=["Read(/docs/**)", "Read"])
        app = self.open_app()
        view = self.open_waterfall(app)
        view.select(self.find_item(app, folder))
        details = view.details.get("1.0", "end")
        self.assertIn("Still allowed. The reason changed.", details)
        self.assertIn("Parent rule · Read (Personal)", details)
        self.assertIn("Read(/docs/**)", details)

    def test_edit_trace_can_highlight_the_read_rule_that_blocks_it(self):
        folder = self.project / "private"
        folder.mkdir()
        self.rules(deny=["Read(/private/**)"])
        app = self.open_app()
        view = self.open_waterfall(app)
        item = self.find_item(app, folder)
        view.select(item)
        view.tool.set("Edit")
        view.clear_spotlight()
        self.assertIn("Uses permission mode → Blocked", view.details.get("1.0", "end"))
        view.rule_button.invoke()
        self.assertEqual(view.matches, {item: "decides"})
        self.assertEqual(view.spotlight.rule, "Read(/private/**)")

    def test_spotlight_clears_when_its_rule_disappears(self):
        folder = self.project / "private"
        folder.mkdir()
        settings = self.rules(deny=["Read(/private/**)"])
        app = self.open_app()
        view = self.open_waterfall(app)
        item = self.find_item(app, folder)
        view.select(item)
        view.rule_button.invoke()
        self.assertEqual(view.matches, {item: "decides"})

        settings.write_text("{}", encoding="utf-8")
        app.reload_settings()

        self.assertIsNone(view.spotlight)
        self.assertEqual(view.selected, item)
        self.assertIn("Uses permission mode", view.details.get("1.0", "end"))

    def test_connector_and_card_are_drawn_at_the_minimum_window_size(self):
        folder = self.project / "private"
        folder.mkdir()
        self.rules(deny=["Read(/private/**)"])
        app = self.open_app()
        app.geometry("{}x{}".format(*app.minsize()))
        app.deiconify()
        view = self.open_waterfall(app)
        item = self.find_item(app, folder)
        self.assertTrue(view.canvas.winfo_ismapped())
        self.assertIn("line", [
            view.canvas.type(element) for element in view.canvas.find_withtag(item)
        ])
        self.assertIn("rectangle", [
            view.canvas.type(element) for element in view.canvas.find_withtag(item)
        ])
        view.select(item)
        view.move_selection("Up")
        self.assertEqual(view.selected, app.project_item)
