import unittest

from unittest import mock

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
        import claude_theme

        claude_theme.preference_path().parent.mkdir(parents=True)
        claude_theme.preference_path().write_text("[1", encoding="utf-8")

        self.assertEqual(claude_theme.load_preference(), "System")

    def test_windows_opened_in_dark_mode_are_dark(self):
        app = self.open_app()
        app.set_theme("Dark")
        app.view_json()

        window = app.winfo_children()[-1]
        self.assertEqual(
            str(window.cget("background")), app.palette["window"]
        )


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
        self.assertEqual(app.tabs.index("end"), 4)


if __name__ == "__main__":
    unittest.main()
