"""Whether running Claude programs use the saved settings."""

import contextlib
import os
import subprocess
import sys
import tempfile
import time
import unittest

from unittest import mock

import claude_running

from claude_dialogs import RestartDialog, short_time
from claude_running import (
    IN_USE, LIKELY, NEEDS_RESTART, NOT_RUNNING, NOT_SAVED, Program, Save,
    check_saves, is_desktop, read_save, record_save, start_command
)
from claude_rules import needs_restart
from tests.helpers import AppTestCase

STORE = (
    r"C:\Program Files\WindowsApps\Claude_20.1.0.0_x64__abc123\app\Claude.exe"
)


def desktop(started):
    return Program(10, 1, STORE, started)


def terminal(started):
    return Program(20, 2, r"C:\Users\Sam\.local\bin\claude.exe", started)


class Check(unittest.TestCase):

    def test_results(self):
        for saves, started, result in (
            ([], [5], NOT_SAVED),
            ([Save(10, None)], [], NOT_RUNNING),
            ([Save(10, None)], [11], IN_USE),
            ([Save(10, None)], [9], LIKELY),
            ([Save(10, 10)], [9], NEEDS_RESTART),
            # A restart after the change that needed one.
            ([Save(20, 10)], [15], LIKELY),
            # One old program among new ones, and one file among several.
            ([Save(10, 10)], [11, 9], NEEDS_RESTART),
            ([Save(5, 5), Save(10, None)], [9], LIKELY),
        ):
            with self.subTest(saves=saves, started=started):
                self.assertEqual(
                    check_saves(saves, [terminal(time) for time in started]),
                    result
                )

    def test_which_changes_wait_for_a_restart(self):
        def data(**permissions):
            return {"permissions": permissions}

        blocked = data(blockReadsOutsideWorkingDirectories=True)
        self.assertTrue(needs_restart(blocked, {}))
        self.assertFalse(needs_restart({}, blocked))
        self.assertTrue(needs_restart({}, data(defaultMode="plan")))
        self.assertFalse(needs_restart({}, data(deny=["Read(//c/a)"])))

    def test_desktop_app_and_how_to_open_it(self):
        self.assertTrue(is_desktop(desktop(1)))
        self.assertFalse(is_desktop(terminal(1)))
        self.assertEqual(start_command(STORE), [
            "explorer.exe", r"shell:AppsFolder\Claude_abc123!Claude"
        ])
        other = r"C:\Users\Sam\AppData\Local\AnthropicClaude\claude.exe"
        self.assertEqual(start_command(other), [other])

    def test_restart_opens_nothing_unless_it_closed(self):
        with mock.patch.object(
            claude_running, "close_program", return_value=False
        ), mock.patch.object(subprocess, "Popen") as start:
            self.assertFalse(claude_running.restart_desktop(desktop(1)))

        start.assert_not_called()


class RealPrograms(unittest.TestCase):

    def test_reads_running_programs(self):
        before = time.time()
        program = sys.executable

        if os.name != "nt":
            # Linux names a program after the file that was started.
            folder = tempfile.TemporaryDirectory()
            self.addCleanup(folder.cleanup)
            program = os.path.join(folder.name, "claude")
            os.symlink(sys.executable, program)

        child = subprocess.Popen(
            [program, "-c", "import sys; sys.stdin.read()"],
            stdin=subprocess.PIPE
        )
        self.addCleanup(child.communicate)

        if os.name == "nt":
            path, _ = claude_running._details(child.pid)
            self.assertTrue(path.lower().endswith(".exe"))
            parent, name = claude_running._process_list()[os.getpid()]
            self.assertTrue(claude_running.started_by(parent))
            self.assertFalse(claude_running.started_by(child.pid))
            table = {child.pid: (1, "Claude.exe")}
            replace = mock.patch.object(
                claude_running, "_process_list", return_value=table
            )
        else:
            replace = contextlib.nullcontext()

        with replace:
            found = {p.pid: p for p in claude_running.running_claude()}

        self.assertAlmostEqual(found[child.pid].started, before, delta=3)

    def test_it_never_fails(self):
        with mock.patch.object(
            claude_running, "_windows_programs", side_effect=OSError
        ), mock.patch.object(
            claude_running, "_linux_programs", side_effect=OSError
        ):
            self.assertEqual(claude_running.running_claude(), [])


class Reminder(AppTestCase):

    def setUp(self):
        super().setUp()
        self.running.return_value = [desktop(time.time() - 60)]
        self.app = self.open_app()

    def save(self, **permissions):
        self.assertTrue(
            self.app.save_reviewed({"permissions": permissions})
        )
        return next((
            window for window in self.app.winfo_children()
            if isinstance(window, RestartDialog)
        ), None)

    def test_saving_reminds_while_claude_is_running(self):
        dialog = self.save(deny=["Read(//c/a)"])
        self.assertIn("by itself", dialog.message.cget("text"))
        self.assertIn("Restart", self.app.restart_button.cget("text"))
        self.assertTrue(self.app.restart_button.winfo_manager())

    def test_some_changes_are_named_as_waiting(self):
        dialog = self.save(defaultMode="plan")
        self.assertNotIn("by itself", dialog.message.cget("text"))
        self.assertIn("restart", self.app.usage.get().lower())

    def test_no_reminder_once_claude_has_restarted(self):
        self.running.return_value = [desktop(time.time() + 60)]
        self.assertIsNone(self.save(defaultMode="plan"))
        self.assertIn("In use", self.app.usage.get())
        self.assertFalse(self.app.restart_button.winfo_manager())

    def test_a_restart_is_noticed(self):
        self.save(defaultMode="plan").destroy()
        self.running.return_value = [desktop(time.time() + 60)]
        self.app.update_usage()
        self.assertIn("In use", self.app.usage.get())

    def test_the_reminder_can_be_turned_off_and_on(self):
        dialog = self.save(deny=["Read(//c/a)"])
        dialog.remind.set(False)
        dialog.close()
        self.assertIsNone(self.save(deny=["Read(//c/b)"]))
        self.assertFalse(self.app.restart_button.winfo_manager())
        self.assertEqual(self.open_app().restart_reminder.get(), "Off")

        self.app.set_restart_reminder("On")
        self.assertIsNotNone(self.save(deny=["Read(//c/c)"]))

    @unittest.skipUnless(os.name == "nt", "The Claude app for Windows")
    def test_restart_is_offered_only_where_it_can_work(self):
        with mock.patch("claude_permissions.started_by", return_value=False):
            self.assertIsNotNone(self.save(deny=["Read(//c/a)"]).restart)

        for window in self.app.winfo_children():
            if isinstance(window, RestartDialog):
                window.destroy()

        # Closing Claude would close this app too, before it can restart it.
        with mock.patch("claude_permissions.started_by", return_value=True):
            self.assertIsNone(self.save(deny=["Read(//c/b)"]).restart)

        for window in self.app.winfo_children():
            if isinstance(window, RestartDialog):
                window.destroy()

        self.running.return_value = [terminal(time.time() - 60)]
        dialog = self.save(deny=["Read(//c/c)"])
        self.assertIsNone(dialog.restart)
        self.assertIn("terminal", dialog.programs.cget("text"))

    def test_no_restart_from_a_command_that_claude_ran(self):
        os.environ["CLAUDECODE"] = "1"

        with mock.patch("claude_permissions.started_by", return_value=False):
            self.assertIsNone(self.save(deny=["Read(//c/a)"]).restart)

    def test_nothing_is_restarted_without_a_click(self):
        with mock.patch("claude_permissions.started_by", return_value=False), \
                mock.patch("claude_permissions.restart_desktop") as restart:
            dialog = self.save(deny=["Read(//c/a)"])
            dialog.close()
            restart.assert_not_called()

    @unittest.skipUnless(os.name == "nt", "The Claude app for Windows")
    def test_a_refused_restart_is_explained(self):
        with mock.patch("claude_permissions.started_by", return_value=False), \
                mock.patch("claude_permissions.restart_desktop",
                           return_value=False) as restart:
            self.save(deny=["Read(//c/a)"]).restart.invoke()
            end = time.monotonic() + 5

            while not self.dialogs and time.monotonic() < end:
                self.app.update()

        restart.assert_called_once()
        self.assertIn("did not close", self.dialogs[-1][1])

    def status(self):
        self.app.update_usage()
        return (self.app.applied_label.cget("text"),
                self.app.times_label.cget("text"))

    def change_elsewhere(self, moment):
        path = self.write_settings(self.home, {"deny": ["Read(//c/a)"]})
        os.utime(path, (moment, moment))

    def test_status_compares_the_files_with_the_last_start(self):
        now = time.time()
        self.assertEqual(self.status()[0], "No settings yet")

        # Changed by hand or by Claude, not with this app.
        self.change_elsewhere(now)
        text, times = self.status()
        self.assertEqual(text, "Probably applied")
        self.assertIn(f"Changed {short_time(now)}", times)
        self.assertIn(f"Claude started {short_time(now - 60)}", times)

        self.change_elsewhere(now - 120)
        self.assertEqual(self.status()[0], "Settings applied")

        self.running.return_value = []
        text, times = self.status()
        self.assertEqual(text, "Applies when Claude starts")
        self.assertNotIn("started", times)

    def test_status_names_a_needed_restart_even_without_reminders(self):
        self.save(defaultMode="plan").destroy()
        self.app.set_restart_reminder("Off")
        self.assertEqual(self.status()[0], "Restart needed")
        self.assertFalse(self.app.restart_button.winfo_manager())

    def test_the_longest_running_claude_decides(self):
        now = time.time()
        self.change_elsewhere(now - 60)
        self.running.return_value = [terminal(now), terminal(now - 90)]
        self.assertEqual(self.status()[0], "Probably applied")

    def test_short_times(self):
        now = time.time()
        self.assertRegex(short_time(now), r"^\d\d:\d\d$")
        self.assertRegex(short_time(now - 2 * 86400), r"^\w+ \d\d:\d\d$")
        self.assertRegex(short_time(now - 30 * 86400), r"^\d+ \w+$")
        self.assertRegex(short_time(now - 400 * 86400), r"\d{4}$")

    def test_damaged_records_are_ignored(self):
        folder = self.home / "records"
        self.assertIsNone(read_save(folder))
        record_save(folder, True)
        first = read_save(folder)
        self.assertEqual(first.time, first.restart)
        record_save(folder, False)
        self.assertEqual(read_save(folder).restart, first.restart)

        for text in ("[", "[]", '{"time": "x", "restart": null}'):
            (folder / "saved.json").write_text(text, "utf-8")
            self.assertIsNone(read_save(folder))


if __name__ == "__main__":
    unittest.main()
