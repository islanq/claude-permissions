import unittest

from unittest import mock

import claude_theme

from tests.helpers import AppTestCase


class Themes(AppTestCase):

    def test_dark_mode_recolours_text_widgets_and_returns_to_light(self):
        app = self.open_app()
        app.set_theme("Light")
        light = str(app.preview.cget("background"))

        app.set_theme("Dark")
        self.assertNotEqual(str(app.preview.cget("background")), light)

        app.set_theme("Light")
        self.assertEqual(str(app.preview.cget("background")), light)

    def test_choice_is_remembered(self):
        self.open_app().set_theme("Dark")

        self.assertEqual(self.open_app().theme.get(), "Dark")

    def test_system_choice_follows_windows(self):
        app = self.open_app()

        for dark in (True, False):
            with mock.patch("claude_theme.system_is_dark", return_value=dark):
                app.set_theme("System")
            self.assertEqual(app.palette["dark"], dark)

    def test_damaged_preference_file_falls_back_to_system(self):
        claude_theme.preference_path().parent.mkdir(parents=True)
        claude_theme.preference_path().write_text("[1", encoding="utf-8")

        self.assertEqual(
            claude_theme.load_preferences(),
            {"theme": "System", "rule_colors": "Rows",
             "records_notice": "Show", "restart_reminder": "On"}
        )

    def test_dropdowns_without_a_tk_list_are_left_alone(self):
        # As in Tk 9 on macOS, which opens a native menu instead.
        app = self.open_app()
        popup = app.tk.call("ttk::combobox::PopdownWindow", app.scope_box)
        app.tk.call("destroy", f"{popup}.f.l")

        app.set_theme("Dark")

    def test_windows_opened_in_dark_mode_are_dark(self):
        app = self.open_app()
        app.set_theme("Dark")
        app.view_json()

        window = app.winfo_children()[-1]
        self.assertEqual(
            str(window.cget("background")), app.palette["window"]
        )


class RuleColors(AppTestCase):

    def open_rules(self):
        self.write_settings(self.home, {"deny": ["Read(//c/a/**)"]})
        return self.open_app(project=False)

    def appearance(self, app):
        """Return the tags and whether there is a marker on the rule row."""

        item = next(iter(app.rules.row_items))
        options = app.rules.tree.item(item)
        return tuple(options["tags"]), bool(options["image"])

    def test_whole_rows_are_coloured_by_default(self):
        self.assertEqual(
            self.appearance(self.open_rules()), (("deny",), False)
        )

    def test_can_switch_to_markers_and_back(self):
        app = self.open_rules()

        app.set_rule_colors("Markers")
        self.assertEqual(self.appearance(app), ((), True))

        app.set_rule_colors("Rows")
        self.assertEqual(self.appearance(app), (("deny",), False))

    def test_choice_is_remembered_alongside_the_theme(self):
        app = self.open_rules()
        app.set_rule_colors("Markers")
        app.set_theme("Dark")

        reopened = self.open_app(project=False)
        self.assertEqual(reopened.theme.get(), "Dark")
        self.assertEqual(self.appearance(reopened), ((), True))

    def test_markers_survive_a_theme_change(self):
        app = self.open_rules()
        app.set_rule_colors("Markers")
        app.set_theme("Dark")

        self.assertEqual(self.appearance(app), ((), True))


class Layout(AppTestCase):

    def test_text_boxes_use_themed_scrollbars(self):
        app = self.open_app()

        for box in (app.preview, app.type_preview):
            self.assertEqual(box.vbar.winfo_class(), "TScrollbar")

    def test_status_and_apply_buttons_fit_in_both_themes(self):
        app = self.open_app()
        app.deiconify()

        for theme in ("Light", "Dark"):
            app.set_theme(theme)

            for tab, button in (
                (app.editor, app.apply_button),
                (app.type_tab, app.type_apply_button)
            ):
                app.tabs.select(tab)
                app.update()

                for widget in (button, app.status_bar):
                    with self.subTest(theme=theme, widget=str(widget)):
                        self.assertGreaterEqual(
                            widget.winfo_height(), widget.winfo_reqheight()
                        )
                        self.assertLessEqual(
                            widget.winfo_rooty() + widget.winfo_height(),
                            app.winfo_rooty() + app.winfo_height()
                        )


class SmallestWindow(AppTestCase):

    def test_scope_presets_and_preview_stay_visible(self):
        app = self.open_app()
        app.set_theme("Dark")
        app.context_details.set("P:\\a long folder name" * 3)
        app.geometry("{}x{}".format(*app.minsize()))
        app.deiconify()
        app.update()

        for widget in (
            app.scope_box, app.presets, app.tree_controls, app.type_controls
        ):
            if widget is app.type_controls:
                app.tabs.select(app.type_tab)
                app.update()

            with self.subTest(widget=str(widget)):
                self.assertTrue(widget.winfo_ismapped())
                self.assertGreaterEqual(
                    widget.winfo_width(), widget.winfo_reqwidth(),
                    f"window {app.winfo_width()}, "
                    f"screen {app.winfo_screenwidth()}"
                )
                self.assertGreaterEqual(
                    widget.winfo_height(), widget.winfo_reqheight()
                )

        app.tabs.select(app.editor)
        app.update()
        self.assertGreater(app.preview.winfo_height(), 30)

    def test_everything_stays_visible_with_larger_text(self):
        self.use_text_size()
        self.need_screen(self.open_app(), 1400, 1000)
        self.test_scope_presets_and_preview_stay_visible()

    def test_resizing_makes_room_for_the_buttons_on_the_left(self):
        app = self.open_app()

        # Both sizes must fit on a small screen, or nothing is resized.
        app.minsize(800, 500)
        app.deiconify()

        for tab, controls in (
            (app.editor, app.tree_controls), (app.type_tab, app.type_controls)
        ):
            app.tabs.select(tab)
            app.geometry("900x600")
            app.update()

            split = controls.master.master
            split.sashpos(0, 120)
            app.update()
            app.geometry("920x600")
            app.update()

            self.assertGreaterEqual(
                controls.winfo_width(), controls.winfo_reqwidth()
            )


class MinimumSize(AppTestCase):

    def size_on(self, app, width, height):
        with (
            mock.patch.object(app, "winfo_screenwidth", return_value=width),
            mock.patch.object(app, "winfo_screenheight", return_value=height)
        ):
            return claude_theme.minimum_size(app)

    def test_normal_text_keeps_the_usual_size(self):
        app = self.open_app()
        self.assertEqual(app.minsize(), claude_theme.MINIMUM_SIZE)

    def test_larger_text_needs_a_larger_window(self):
        self.use_text_size()
        width, height = self.size_on(self.open_app(), 3840, 2160)
        self.assertGreater(width, claude_theme.MINIMUM_SIZE[0])
        self.assertGreater(height, claude_theme.MINIMUM_SIZE[1])

    def test_smaller_text_keeps_the_usual_size(self):
        self.use_text_size(80)
        self.assertEqual(
            self.size_on(self.open_app(), 3840, 2160),
            claude_theme.MINIMUM_SIZE
        )

    def test_growth_stops_at_the_edge_of_the_screen(self):
        self.use_text_size(200)
        app = self.open_app()
        width, height = self.size_on(app, 1400, 1000)
        self.assertGreater(width, claude_theme.MINIMUM_SIZE[0])
        self.assertGreater(height, claude_theme.MINIMUM_SIZE[1])
        self.assertLess(width, 1400)
        self.assertLess(height, 1000)

        # A screen that is too small already gets no larger window.
        self.assertEqual(
            self.size_on(app, 1024, 768), claude_theme.MINIMUM_SIZE
        )


class ExtensionLists(AppTestCase):

    def test_extensions_wrap_inside_the_visible_width(self):
        app = self.open_app()
        app.geometry("{}x{}".format(*app.minsize()))
        app.deiconify()
        app.tabs.select(app.type_tab)
        app.update()

        for label in app.extension_labels:
            self.assertLessEqual(label.winfo_reqwidth(), label.winfo_width())


class Launcher(AppTestCase):

    def test_launcher_starts_the_full_app(self):
        import launch
        from claude_filetypes import FileTypePermissionManager

        with mock.patch.object(
            FileTypePermissionManager, "mainloop", autospec=True
        ) as loop:
            launch.main()

        app = loop.call_args.args[0]
        self.addCleanup(app.destroy)
        self.assertEqual(
            [app.tabs.tab(tab, "text").strip() for tab in app.tabs.tabs()],
            ["File explorer", "Current permissions", "Permission map",
             "Waterfall", "File types", "Help"]
        )


if __name__ == "__main__":
    unittest.main()
