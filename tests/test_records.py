"""Asking before commands read private Windows records."""

import unittest

from unittest import mock

from claude_dialogs import GeneralSettingsDialog
from claude_rules import (
    RECORD_RULES, RECORDS, RECORDS_TEXT, change_setting, diff_rules,
    general_settings, keep_original, protect_records, records_protected
)
from tests.helpers import AppTestCase


class Rules(unittest.TestCase):

    def test_both_shells_ask(self):
        data = protect_records({})
        self.assertEqual(
            data["permissions"], {"ask": list(RECORD_RULES)}
        )
        for rule in ("PowerShell(*Get-WinEvent*)", "Bash(*wevtutil*)"):
            self.assertIn(rule, RECORD_RULES)
        self.assertTrue(records_protected(data["permissions"]))

    def test_the_built_in_auto_mode_rules_stay(self):
        # Without "$defaults", the list would replace Claude's own rules.
        self.assertEqual(protect_records({})["autoMode"], {
            "soft_deny": ["$defaults", RECORDS_TEXT]
        })
        own = {"autoMode": {"soft_deny": ["Mine"], "allow": ["A"]}}
        self.assertEqual(protect_records(own)["autoMode"], {
            "soft_deny": ["Mine", RECORDS_TEXT], "allow": ["A"]
        })

    def test_stricter_rules_stay_and_looser_ones_go(self):
        blocked, allowed = RECORD_RULES[:2]
        data = protect_records(
            {"permissions": {"deny": [blocked], "allow": [allowed, "Bash"]}}
        )["permissions"]
        self.assertEqual(data["deny"], [blocked])
        self.assertEqual(data["allow"], ["Bash"])
        self.assertEqual(data["ask"], list(RECORD_RULES[1:]))
        self.assertTrue(records_protected(data))

    def test_applying_twice_changes_nothing(self):
        data = protect_records({"model": "x"})
        self.assertEqual(protect_records(data), data)

    def test_partial_or_allowed_is_not_protected(self):
        self.assertFalse(records_protected({}))
        self.assertFalse(records_protected({"ask": list(RECORD_RULES[1:])}))
        self.assertFalse(records_protected({"allow": list(RECORD_RULES)}))
        self.assertTrue(records_protected({
            "ask": ["Bash"], "deny": ["PowerShell(*)"]
        }))

    def test_everything_can_be_removed_again(self):
        data = protect_records({"model": "x"})
        rules = {rule for _, _, rule in diff_rules({"model": "x"}, data)}
        self.assertEqual(rules, {*RECORD_RULES, RECORDS})
        self.assertNotIn(
            "autoMode", keep_original({"model": "x"}, data, {RECORDS})
        )
        self.assertNotIn("autoMode", change_setting(data, RECORDS, None))

        own = {"autoMode": {"soft_deny": ["$defaults"]}}
        self.assertEqual(
            keep_original(own, protect_records(own), {RECORDS})["autoMode"],
            own["autoMode"]
        )

    def test_damaged_auto_mode_settings_are_refused(self):
        for auto in ("x", {"soft_deny": "x"}):
            data = {"autoMode": auto}
            self.assertEqual(general_settings(data), {})
            with self.assertRaises(ValueError):
                protect_records(data)


class Notice(AppTestCase):

    def open_on(self, windows=True, **options):
        patcher = mock.patch("claude_permissions.WINDOWS", windows)
        patcher.start()
        self.addCleanup(patcher.stop)
        return self.open_app(**options)

    def shown(self, app):
        return bool(app.records_notice.winfo_manager())

    def test_missing_protection_is_offered_in_every_project(self):
        app = self.open_on()
        self.assertTrue(self.shown(app))
        app.records_button.invoke()

        self.assertTrue(app.global_mode)
        self.assertEqual(set(app.review.changes.reasons), set(RECORD_RULES))
        pending = app.review.result()
        self.assertTrue(records_protected(pending["permissions"]))

        with mock.patch("tkinter.messagebox.showinfo"):
            app.review.save()

        self.assertIn(RECORDS_TEXT, (
            self.home / ".claude" / "settings.json"
        ).read_text("utf-8"))
        self.assertFalse(self.shown(app))

    def test_it_fits_the_smallest_window(self):
        app = self.open_on(project=False)
        app.geometry("{}x{}".format(*app.minsize()))
        app.deiconify()
        app.update()

        for widget in (app.records_notice, app.hide_records_button):
            self.assertTrue(widget.winfo_ismapped())
            self.assertGreaterEqual(
                widget.winfo_width(), widget.winfo_reqwidth()
            )

    def test_it_fits_the_smallest_window_with_larger_text(self):
        self.use_text_size()
        self.need_screen(self.open_on(project=False), 1400, 1000)
        self.test_it_fits_the_smallest_window()

    def test_the_choice_to_hide_it_is_remembered(self):
        app = self.open_on(project=False)
        app.hide_records_button.invoke()
        self.assertFalse(self.shown(app))
        self.assertFalse(self.shown(self.open_on(project=False)))

    def test_no_notice_elsewhere_or_when_protected(self):
        self.assertFalse(self.shown(self.open_on(False)))
        self.write_settings(self.home, {"ask": ["Bash", "PowerShell"]})
        self.assertFalse(self.shown(self.open_on()))

    def test_other_general_settings_do_not_remove_it(self):
        app = self.open_on(project=False)
        app.data = protect_records({})
        dialog = app.open_general_settings()
        self.assertIsInstance(dialog, GeneralSettingsDialog)
        self.assertEqual(dialog.result(), app.data)


if __name__ == "__main__":
    unittest.main()
