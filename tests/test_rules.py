import os
import unittest

from pathlib import PurePosixPath, PureWindowsPath

from claude_rules import Source, apply_changes, find_conflicts


WINDOWS = {
    "home": PureWindowsPath("C:/Users/sam"),
    "cwd": PureWindowsPath("P:/work/app"),
}


def user(**permissions):
    return Source(
        "User", permissions, PureWindowsPath("C:/Users/sam/.claude")
    )


def project(**permissions):
    return Source("Shared", permissions, PureWindowsPath("P:/work/app"))


def overridden(*sources, **where):
    return [
        (conflict.rule, conflict.by_rule)
        for conflict in find_conflicts(sources, **(where or WINDOWS))
    ]


class ApplyChanges(unittest.TestCase):

    def test_moves_rule_between_actions_and_keeps_other_settings(self):
        data = {"model": "x", "permissions": {"allow": ["Read(/a)", "Bash"]}}

        updated = apply_changes(data, [("deny", "Read(/a)")])

        self.assertEqual(updated, {
            "model": "x",
            "permissions": {"allow": ["Bash"], "deny": ["Read(/a)"]},
        })
        self.assertEqual(data["permissions"]["allow"], ["Read(/a)", "Bash"])

    def test_default_removes_rule_without_adding_a_permissions_key(self):
        self.assertEqual(apply_changes({}, [("default", "Read(/a)")]), {})


class Conflicts(unittest.TestCase):

    def test_drive_deny_overrides_allow_for_folder_inside_it(self):
        self.assertEqual(
            overridden(user(
                deny=["Read(//p/**)"], allow=["Read(//p/work/**)"]
            )),
            [("Read(//p/work/**)", "Read(//p/**)")]
        )

    def test_user_deny_overrides_project_relative_allow(self):
        self.assertEqual(
            overridden(
                user(deny=["Read(//p/work/**)"]),
                project(allow=["Read(/src/**)"])
            ),
            [("Read(/src/**)", "Read(//p/work/**)")]
        )

    def test_letter_case_matters_only_outside_windows(self):
        self.assertEqual(
            overridden(user(
                deny=["Read(//p/Work/**)"], allow=["Read(//p/work/a)"]
            )),
            [("Read(//p/work/a)", "Read(//p/Work/**)")]
            if os.name == "nt" else []
        )

    def test_slash_rule_in_user_settings_is_relative_to_user_folder(self):
        self.assertEqual(
            overridden(
                user(deny=["Read(/src/**)"]),
                project(allow=["Read(/src/**)"])
            ),
            []
        )

    def test_home_rule_overrides_absolute_rule(self):
        self.assertEqual(
            overridden(user(
                deny=["Read(~/.ssh/**)"],
                allow=["Read(//c/Users/sam/.ssh/config)"]
            )),
            [("Read(//c/Users/sam/.ssh/config)", "Read(~/.ssh/**)")]
        )

    def test_narrow_deny_does_not_make_broad_allow_ineffective(self):
        self.assertEqual(
            overridden(project(
                allow=["Read(/**)"], deny=["Read(/secret/**)", "Read(/**/*.pem)"]
            )),
            []
        )

    def test_extension_deny_overrides_matching_file(self):
        self.assertEqual(
            overridden(project(
                deny=["Read(/**/*.env)"],
                allow=["Read(/deep/down/.env)", "Read(/deep/a.txt)"]
            )),
            [("Read(/deep/down/.env)", "Read(/**/*.env)")]
        )

    def test_single_star_covers_nested_content(self):
        self.assertEqual(
            overridden(project(
                deny=["Read(/src/*)"], allow=["Read(/src/a/b.txt)"]
            )),
            [("Read(/src/a/b.txt)", "Read(/src/*)")]
        )

    def test_read_deny_overrides_edit_but_edit_deny_does_not_override_read(self):
        self.assertEqual(
            overridden(project(
                deny=["Read(/a/**)", "Edit(/b/**)"],
                allow=["Edit(/a/x)", "Read(/b/x)"]
            )),
            [("Edit(/a/x)", "Read(/a/**)")]
        )

    def test_ask_overrides_allow(self):
        self.assertEqual(
            overridden(project(ask=["Read(/a/**)"], allow=["Read(/a/x)"])),
            [("Read(/a/x)", "Read(/a/**)")]
        )

    def test_bare_tool_and_bare_filename_rules(self):
        self.assertEqual(
            overridden(project(
                deny=["Edit", "Read(.env)"],
                allow=["Edit(/x)", "Read(/sub/.env)"]
            )),
            [("Edit(/x)", "Edit"), ("Read(/sub/.env)", "Read(.env)")]
        )

    def test_other_tools_and_negations_are_ignored(self):
        self.assertEqual(
            overridden(project(
                deny=["Bash(rm *)", "Read(!/a/x)"],
                allow=["Bash(rm x)", "Read(/a/x)"]
            )),
            []
        )

    def test_posix_paths(self):
        self.assertEqual(
            overridden(
                Source(
                    "User",
                    {"deny": ["Read(//srv/**)"], "allow": ["Read(//srv/a)"]},
                    PurePosixPath("/home/sam/.claude")
                ),
                home=PurePosixPath("/home/sam"),
                cwd=None
            ),
            [("Read(//srv/a)", "Read(//srv/**)")]
        )


if __name__ == "__main__":
    unittest.main()
