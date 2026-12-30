import unittest

from pathlib import PurePosixPath, PureWindowsPath

from claude_rules import (
    ALL_DRIVES, OTHER, RELATIVE, Source,
    describe_rule, folder_access, parse_manual_path,
)


HOME = PureWindowsPath("C:/Users/sam")
PROJECT = PureWindowsPath("P:/work/app")


class DescribeRule(unittest.TestCase):

    def check(self, rule, tool, group, path, base=PROJECT):
        self.assertEqual(
            tuple(describe_rule(rule, base, HOME)), (tool, group, path)
        )

    def test_absolute_folder(self):
        self.check(
            "Read(//c/Users/sam/**)", "Read", "C:\\", "C:\\Users\\sam\\"
        )

    def test_whole_drive_with_and_without_wildcard(self):
        self.check("Edit(//h/**)", "Edit", "H:\\", "H:\\")
        self.check("Read(//y)", "Read", "Y:\\", "Y:\\")

    def test_other_wildcards_stay_visible(self):
        self.check("Read(//d/a/*)", "Read", "D:\\", "D:\\a\\*")
        self.check("Read(//d/**/*.png)", "Read", "D:\\", "D:\\**\\*.png")

    def test_every_drive(self):
        self.check("Read(//**/*.env)", "Read", ALL_DRIVES, "**\\*.env")
        self.check("Read", "Read", ALL_DRIVES, "All files")

    def test_project_and_home_rules_become_full_paths(self):
        self.check("Read(/src/a.py)", "Read", "P:\\", "P:\\work\\app\\src\\a.py")
        self.check("Read(/**)", "Read", "P:\\", "P:\\work\\app\\")
        self.check("Read(~/.ssh/**)", "Read", "C:\\", "C:\\Users\\sam\\.ssh\\")

    def test_relative_and_other_tools(self):
        self.check("Read(.env)", "Read", RELATIVE, ".env")
        self.check("Read(./a/b)", "Read", RELATIVE, "a\\b")
        self.check("Bash(npm run *)", "Bash", OTHER, "npm run *")
        self.check("WebSearch", "WebSearch", OTHER, "Any use")
        self.check("mcp__a-b__c", "mcp__a-b__c", OTHER, "Any use")

    def test_posix(self):
        self.assertEqual(
            tuple(describe_rule(
                "Read(//srv/data/**)",
                PurePosixPath("/work"), PurePosixPath("/home/sam")
            )),
            ("Read", "/", "/srv/data/")
        )


class FolderAccess(unittest.TestCase):

    def access(self, path, folder=True, **permissions):
        return folder_access(
            [Source("User", permissions, HOME / ".claude")],
            HOME, None, PureWindowsPath(path), folder
        )

    def test_strongest_covering_rule_decides(self):
        access = self.access(
            "C:/a/b", deny=["Read(//c/**)"], allow=["Read(//c/a/**)"]
        )

        self.assertEqual(access.read.action, "deny")
        self.assertEqual(access.read.rule, "Read(//c/**)")

    def test_read_deny_also_denies_edit(self):
        access = self.access("C:/a", deny=["Read(//c/**)"])

        self.assertEqual(access.edit.rule, "Read(//c/**)")

    def test_no_rule(self):
        access = self.access("D:/a", deny=["Read(//c/**)"])

        self.assertIsNone(access.read)
        self.assertEqual(access.inside, [])

    def test_rules_for_part_of_a_folder_are_listed_separately(self):
        access = self.access(
            "C:/a",
            deny=["Read(//c/a/secret/**)", "Read(//**/*.env)", "Read(//c/b/**)"]
        )

        self.assertIsNone(access.read)
        self.assertEqual(
            [match.rule for match in access.inside],
            ["Read(//c/a/secret/**)", "Read(//**/*.env)"]
        )

    def test_file(self):
        access = self.access("C:/a/.env", False, deny=["Read(//**/*.env)"])

        self.assertEqual(access.read.action, "deny")
        self.assertEqual(access.inside, [])


class ManualPaths(unittest.TestCase):

    def parse(self, text):
        return str(parse_manual_path(text, windows=True))

    def test_accepted_forms(self):
        for text, expected in (
            ("Y:", "Y:\\"),
            ("y:\\", "Y:\\"),
            (' "Y:\\My Photos\\" ', "Y:\\My Photos"),
            ("y:/Photos/2024", "Y:\\Photos\\2024"),
        ):
            with self.subTest(text):
                self.assertEqual(self.parse(text), expected)

    def test_rejected_forms(self):
        for text in (
            "", "Photos", "Y:Photos", "\\\\server\\share", "Y:\\a\\..\\b",
            "Y:\\*.png", "Y:\\a|b", "Y:\\a:b"
        ):
            with self.subTest(text), self.assertRaises(ValueError):
                self.parse(text)

    def test_posix(self):
        self.assertEqual(
            str(parse_manual_path("/mnt/usb/", windows=False)), "/mnt/usb"
        )

        with self.assertRaises(ValueError):
            parse_manual_path("mnt/usb", windows=False)


if __name__ == "__main__":
    unittest.main()
