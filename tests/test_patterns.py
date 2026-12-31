"""Typed paths with wildcards: checks, corrections, words and examples."""

import os
import time
import unittest

from pathlib import Path, PurePosixPath, PureWindowsPath

from claude_patterns import (
    ExampleSearch, PatternError, describe, made_up_examples, read_path, widen
)
from claude_views import ManualEntryDialog
from tests.helpers import AppTestCase


HOME = PureWindowsPath("C:/Users/Sam")


class ReadPath(unittest.TestCase):

    def read(self, text, folder=False, base=None):
        return read_path(text, folder, HOME, base, windows=True)

    def test_accepts_paths_and_wildcards(self):
        for text, folder, expected in (
            ("c:/a/b.txt", False, ("C:\\a\\b.txt", False)),
            ("C:/a/*/b.txt", False, ("C:\\a\\*\\b.txt", False)),
            ("C:/a/**/b.txt", False, ("C:\\a\\**\\b.txt", False)),
            ("C:\\a\\*.log", True, ("C:\\a\\*.log", False)),
            ("C:/a/*/node_modules", True, ("C:\\a\\*\\node_modules", True)),
            # A folder already includes everything in it.
            ("C:/a/**", False, ("C:\\a", True)),
            ("C:/**", False, ("C:\\", True)),
            ('"Y:\\My Photos\\"', True, ("Y:\\My Photos", True)),
        ):
            with self.subTest(text):
                path, is_folder = self.read(text, folder)
                self.assertEqual((str(path), is_folder), expected)

    def test_corrects_mistakes(self):
        for text, corrected in (
            ("C:a/b.txt", "C:\\a\\b.txt"),
            ("/c/a/b.txt", "C:\\a\\b.txt"),
            ("//c/a/**/b.txt", "C:\\a\\**\\b.txt"),
            ("Read(//c/a/**/b.txt)", "C:\\a\\**\\b.txt"),
            ("~/a.txt", "C:\\Users\\Sam\\a.txt"),
            ("C:/a/../b.txt", "C:\\b.txt"),
            ("C:/a/**.txt", "C:\\a\\**\\*.txt"),
            ("C:/a/***/b.txt", "C:\\a\\**\\b.txt"),
            ("C:/a/**/**/b.txt", "C:\\a\\**\\b.txt"),
            ("C:/a/log**", "C:\\a\\log*"),
            ("C:/a/b[1].txt", "C:\\a\\b?1?.txt"),
            ("C:/a/!!b[1].txt", "C:\\a\\!!b?1?.txt"),
            ("C:/a/b.txt>", "C:\\a\\b.txt"),
            ("C:/a|b/**.t<xt", "C:\\ab\\**\\*.txt"),
        ):
            with self.subTest(text):
                with self.assertRaises(PatternError) as caught:
                    self.read(text)

                self.assertEqual(caught.exception.correction, corrected)
                self.assertTrue(str(caught.exception))
                self.read(corrected)

    def test_a_name_alone_is_looked_for_in_the_project(self):
        with self.assertRaises(PatternError) as caught:
            self.read("src/*.py", base=PureWindowsPath("P:/app"))

        self.assertEqual(caught.exception.correction, "P:\\app\\src\\*.py")

    def test_no_guess_without_a_good_one(self):
        for text in ("", "   ", "src", "\\\\server\\share", "C:/../..", "?:/a"):
            with self.subTest(text):
                with self.assertRaises(PatternError) as caught:
                    self.read(text)

                self.assertIsNone(caught.exception.correction)

    def test_posix(self):
        home = PurePosixPath("/home/sam")
        self.assertEqual(
            str(read_path("/a/*/b", False, home, None, windows=False)[0]),
            "/a/*/b"
        )

        with self.assertRaises(PatternError) as caught:
            read_path("~/x/**.c", False, home, None, windows=False)

        self.assertEqual(caught.exception.correction, "/home/sam/x/**/*.c")


class Words(unittest.TestCase):

    def words(self, text, folder=False):
        return describe(PureWindowsPath(text), folder)

    def test_says_what_is_covered(self):
        for text, folder, parts in (
            ("C:/a/f.txt", False, ("one file", "C:\\a\\f.txt")),
            ("C:/a", True, ("folder C:\\a",)),
            ("C:/a/**/f.txt", False,
             ("all files named f.txt", "C:\\a", "any depth")),
            ("C:/a/*/f.txt", False,
             ("all files named f.txt", "exactly one level", "not in C:\\a itself")),
            ("C:/a/*.log", False,
             ("name ends in .log", "directly in C:\\a", "not in its subfolders")),
            ("C:/a/log*", False, ("starts with log",)),
            ("C:/a/*", False, ("everything in C:\\a",)),
            ("C:/a/**/node_modules", True,
             ("all folders named node_modules", "everything in them")),
            ("C:/a/*/b/**/f?.txt", False,
             ("f?.txt", "? stands for one character", "** stands for")),
        ):
            with self.subTest(text):
                for part in parts:
                    self.assertIn(part, self.words(text, folder))

    def test_offers_any_depth_for_one_level(self):
        self.assertEqual(
            str(widen(PureWindowsPath("C:/a/*/f.txt"))), "C:\\a\\**\\f.txt"
        )
        for text in ("C:/a/**/f.txt", "C:/a/*.txt", "C:/a/*", "C:/a/x*/f"):
            self.assertIsNone(widen(PureWindowsPath(text)))

    def test_made_up_examples(self):
        def examples(text):
            return [list(map(str, group)) for group in made_up_examples(
                PureWindowsPath(text)
            )]

        self.assertEqual(examples("C:/a/*/f.txt"), [
            ["C:\\a\\dir1\\f.txt", "C:\\a\\dir2\\f.txt"],
            ["C:\\a\\f.txt", "C:\\a\\dir1\\dir2\\f.txt"]
        ])
        self.assertEqual(examples("C:/a/**/f.txt"), [
            ["C:\\a\\f.txt", "C:\\a\\dir1\\f.txt",
             "C:\\a\\dir1\\dir2\\f.txt"], []
        ])
        self.assertEqual(examples("C:/a/*.log")[0], ["C:\\a\\example.log"])


class Examples(AppTestCase):

    def setUp(self):
        super().setUp()

        for name in ("f.txt", "one/f.txt", "two/f.txt", "one/deep/f.txt",
                     "one/other.md", "two/F.TXT.bak"):
            path = self.project / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()

    def find(self, pattern, folder=False, **limits):
        search = ExampleSearch(self.project / pattern, folder, **limits)
        search.run()
        self.search = search
        return {path.relative_to(self.project).as_posix()
                for path, _ in search.found}

    def test_real_matches(self):
        for pattern, folder, expected in (
            ("*/f.txt", False, {"one/f.txt", "two/f.txt"}),
            ("**/f.txt", False,
             {"f.txt", "one/f.txt", "two/f.txt", "one/deep/f.txt"}),
            ("f.txt", False, {"f.txt"}),
            ("one/*.md", False, {"one/other.md"}),
            ("*", True, {"one", "two"}),
            ("t?o/f.txt", False, {"two/f.txt"}),
            ("missing/*/x", False, set()),
        ):
            with self.subTest(pattern):
                self.assertEqual(self.find(pattern, folder), expected)
                self.assertTrue(self.search.complete)

    def test_the_rule_covers_the_same_files(self):
        app = self.open_app()
        app.add_manual_path(str(self.project / "*" / "f.txt"), False, True)
        self.assertEqual(
            app.patterns_for(self.project / "*" / "f.txt"), ["/*/f.txt"]
        )

    def test_links_are_not_followed(self):
        try:
            (self.project / "loop").symlink_to(self.project, True)
        except OSError:
            self.skipTest("links need more rights here")

        self.assertNotIn("loop/f.txt", self.find("**/f.txt"))

    def test_it_stops(self):
        self.find("**/f.txt", max_entries=2)
        self.assertFalse(self.search.complete)
        self.find("**/f.txt", max_seconds=0)
        self.assertFalse(self.search.complete)


class Dialog(AppTestCase):

    def setUp(self):
        super().setUp()

        for name in ("a/dir1/f.txt", "a/dir2/f.txt", "a/dir1/x/f.txt"):
            path = self.home / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()

        self.app = self.open_app()
        self.app.open_manual_dialog()
        self.dialog = next(
            window for window in self.app.winfo_children()
            if isinstance(window, ManualEntryDialog)
        )

    def type(self, text, until=None):
        self.dialog.path.set(str(text))
        self.dialog.check()
        end = time.monotonic() + 10

        while self.dialog.search and time.monotonic() < end:
            self.app.update()
            time.sleep(0.01)

        self.assertIsNone(self.dialog.search)

    def add_state(self):
        return str(self.dialog.add_button.cget("state"))

    def test_enter_right_after_typing_a_file_name(self):
        path = self.home / "a" / "LICENSE"
        path.touch()
        self.dialog.path.set(str(path))
        self.dialog.add()
        self.assertEqual(self.app.manual, {path: False})

    def test_correction_then_examples(self):
        self.type(self.home / "a" / "*" / "f.txt")
        dialog = self.dialog
        self.assertIn("exactly one level", dialog.meaning.get())
        self.assertIn("dir1", dialog.examples.get())
        self.assertIn("dir2", dialog.examples.get())
        self.assertNotIn(os.path.join("x", "f.txt"), dialog.examples.get())

        self.assertTrue(dialog.fix_row.winfo_manager())
        dialog.fix_button.invoke()
        self.assertEqual(dialog.path.get(),
                         str(self.home / "a" / "**" / "f.txt"))
        self.type(dialog.path.get())
        self.assertIn("any depth", dialog.meaning.get())
        self.assertIn(os.path.join("x", "f.txt"), dialog.examples.get())
        self.assertFalse(dialog.fix_row.winfo_manager())

        dialog.add()
        path = self.home / "a" / "**" / "f.txt"
        self.assertEqual(self.app.selected_paths(), [path])
        self.app.read_action.set("Block")
        (action, rule), = self.app.proposed_changes()
        self.assertEqual(action, "deny")
        self.assertTrue(rule.endswith("/home/a/**/f.txt)"), rule)
        self.assertTrue(rule.startswith("Read(//"), rule)
        self.highlight(self.app, path)

    def test_errors_block_adding(self):
        self.type(str(self.home / "a" / "**.txt"))
        dialog = self.dialog
        self.assertTrue(dialog.error.get())
        self.assertEqual(dialog.meaning.get(), "")
        self.assertEqual(self.add_state(), "disabled")
        dialog.add()
        self.assertEqual(self.app.selected_paths(), [])
        dialog.fix_button.invoke()
        self.type(dialog.path.get())
        self.assertEqual(dialog.error.get(), "")
        self.assertEqual(self.add_state(), "normal")

    def test_nothing_is_wrong_before_typing(self):
        self.type("")
        self.assertEqual(self.dialog.error.get(), "")
        self.assertEqual(self.add_state(), "disabled")

    def test_kind_follows_what_is_there(self):
        self.type(self.home / "a" / "dir1")
        self.assertEqual(self.dialog.kind.get(), "folder")
        self.type(self.home / "a" / "dir1" / "f.txt")
        self.assertEqual(self.dialog.kind.get(), "file")
        self.type(self.home / "a" / "**")
        self.assertEqual(self.dialog.kind.get(), "folder")

        # The user knows better, for example about a drive elsewhere.
        self.type(self.home / "missing.d")
        self.dialog.kind_buttons[0].invoke()
        self.type(self.home / "missing.dd")
        self.assertEqual(self.dialog.kind.get(), "folder")

    def test_made_up_examples_when_nothing_is_there(self):
        self.type(self.home / "none" / "*" / "f.txt")
        self.assertIn("Nothing", self.dialog.examples.get())
        self.assertIn("dir1", self.dialog.examples.get())
        self.assertIn("not apply", self.dialog.examples.get())

    def test_closing_stops_the_search(self):
        self.dialog.path.set(str(self.home / "**" / "x"))
        self.dialog.check()
        search = self.dialog.search
        self.dialog.destroy()
        search.join(5)
        self.assertFalse(search.is_alive())
        self.app.update()

    def test_without_subfolders(self):
        self.app.add_manual_path(str(self.home / "*" / "dir1"), True, True)
        self.app.recursive.set(False)
        self.app.read_action.set("Block")

        with self.assertRaisesRegex(ValueError, "Include subfolders"):
            self.app.proposed_changes()

    def test_browsed_names_are_never_wildcards(self):
        with self.assertRaises(ValueError):
            self.app.add_manual_path(str(self.home / "a*"), True)


if __name__ == "__main__":
    unittest.main()
