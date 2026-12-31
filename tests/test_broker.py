"""Requests from other agents, and the user's decision about them."""

import contextlib
import io
import json
import sys
import time
import tkinter as tk
import unittest

from unittest import mock

import claude_permissions
import claude_running
import claude_theme

from tests import test_project_skill as skill

sys.path.insert(0, str(skill.SCRIPT.parent))

import permission_broker as broker

SECRET = skill.SECRET


def add(value, where="allow", reason="The tests need it"):
    return {"change": "add", "list": where, "value": value, "reason": reason}


def remove(value, scope, where="deny", reason="It blocks the build"):
    return {"change": "remove", "list": where, "value": value,
            "scope": scope, "reason": reason}


class BrokerTestCase(skill.SettingsTestCase):

    def setUp(self):
        super().setUp()
        self.write({"src/a.py": "", ".env": SECRET})

    def request(self, *changes, **others):
        path = self.top / "request.json"
        path.write_text(json.dumps({
            "format": broker.FORMAT, "version": 1, "from": "shop agent",
            "task": "Run the tests", "changes": changes, **others
        }), "utf-8")
        return path

    def run_broker(self, *arguments):
        output = io.StringIO()

        with contextlib.redirect_stdout(output):
            code = broker.main([str(item) for item in arguments])

        self.text = output.getvalue()
        self.result = json.loads(self.text)
        return code

    def explain(self, *changes, **others):
        return self.run_broker(
            "explain", self.request(*changes, **others),
            "--project", self.root
        )

    def ask(self, answer, *changes):
        """Ask with a made-up user, who sees the plan and answers."""

        with mock.patch.object(
            broker, "ask_user", side_effect=answer
            if callable(answer) else lambda plan, wait: answer
        ) as self.window:
            return self.run_broker(
                "ask", self.request(*changes), "--project", self.root
            )

    def personal(self):
        path = self.root / ".claude" / "settings.local.json"
        return json.loads(path.read_text("utf-8")) if path.exists() else None


class Requests(BrokerTestCase):

    def refused(self, *changes):
        self.assertEqual(self.explain(*changes), 1, self.text)
        self.assertIn("refused", self.text)
        return self.text

    def test_refuses_access_to_nearly_everything(self):
        for value in (
            "Bash", "Bash(*)", "Bash(* --version)", "Bash(git *)",
            "Bash(python *)", "Bash(npx *)", "Bash(python -c *)",
            "PowerShell(pwsh -Command *)", "PowerShell(powershell -enc *)",
            "Bash(bash -c 'ls' *)", "Edit", "Read", "Edit(//c/**)",
            "Edit(~/**)", "Edit(/../x/**)", "Edit(/.claude/**)",
            "Edit(/sub/.CLAUDE/settings.json)", "Edit(/.git/hooks/**)",
            "WebFetch", "WebFetch(domain:*)", "mcp__github",
            "mcp__github__*", "mcp__*", "Monitor(ls)", "Agent", "Cd(//c/**)",
        ):
            with self.subTest(value=value):
                self.refused(add(value))

        for folder in ("C:\\", "/", "~", "src", str(self.home),
                       str(self.home / ".ssh"), str(self.top.anchor)):
            with self.subTest(folder=folder):
                self.refused(add(folder, "additionalDirectories"))

    def test_refuses_hidden_second_commands(self):
        for command in (
            "npm test && rm -rf x", "a; b", "a | b", "a & b", "echo $(b)",
            "echo `b`", "a > b", "a\nb", f"x --token={SECRET}"
        ):
            with self.subTest(command=command):
                self.refused(add(f"Bash({command})"))

        self.assertNotIn(SECRET, self.text)

    def test_refuses_other_settings_and_broken_requests(self):
        self.refused(add("plan", "defaultMode"))
        self.refused({**add("Bash(npm test)"), "scope": "Global"})
        self.refused(remove("Read(/.env)", "Global"))
        self.refused(remove("Bash(npm test)", "Personal", "allow"))

        guards = ["Edit(~/.claude/**)", "Read(~/.ssh/**)",
                  "Edit(**/settings.local.json)"]
        self.settings("Global", {"deny": guards})

        for rule in guards:
            self.refused(remove(rule, "Global"))

        for change in (
            {"format": "other"}, {"version": 2}, {"approved": True},
            {"task": ""}, {"from": 3}, {"changes": []},
            {"changes": [add("Edit(/src/**)")] * 2},
            {"changes": [add(f"Bash(npm run x{n})") for n in range(11)]},
            {"changes": [add("Edit(/src/**)", reason="")]},
            {"changes": [{**add("Edit(/src/**)"), "safe": True}]},
        ):
            with self.subTest(change=change):
                self.assertEqual(self.run_broker(
                    "explain", self.request(add("Edit(/src/**)"), **{
                        name: value for name, value in change.items()
                        if name != "changes"
                    }) if "changes" not in change else self.request(
                        *change["changes"]
                    ), "--project", self.root
                ), 1, self.text)

    def test_explains_effects_in_plain_words(self):
        self.assertEqual(self.explain(
            add("Edit(/src/**)"), add("Bash(npm test)"),
            add("Bash(git push *)")
        ), 0, self.text)
        edit, test, push = self.result["changes"]
        self.assertIn("without asking", edit["effect"])
        self.assertEqual(edit["take_care"], [])
        self.assertIn("your rights", test["effect"])
        self.assertTrue(any("publishes" in why for why in push["take_care"]))
        self.assertTrue(edit["saved_in"].endswith("settings.local.json"))

    def test_care_with_secrets_and_other_projects(self):
        self.settings("Global", {
            "deny": ["Read(//**/.env)"], "ask": ["Bash(*wevtutil*)"]
        })
        self.assertEqual(self.explain(
            remove("Read(//**/.env)", "Global"),
            remove("Bash(*wevtutil*)", "Global", "ask")
        ), 0, self.text)
        secret, records = [
            " ".join(item["take_care"]) for item in self.result["changes"]
        ]
        self.assertIn("all your projects", secret)
        self.assertIn("passwords", secret)
        self.assertIn("Windows records", records)

    def test_places_are_named_in_plain_words(self):
        for details, words in (
            ("//**/dist/**", "everything named dist, in any folder"),
            ("/src/**", "src and everything in it"), ("/a.txt", "a.txt"),
            ("/**", "the whole project"),
        ):
            self.assertEqual(broker.describe_place(details), words)

    def test_says_what_still_blocks_it(self):
        self.settings("Global", {"deny": ["Edit(//**/src/**)"],
                                 "ask": ["Bash(npm *)"]})
        self.explain(add("Edit(/src/**)"), add("Bash(npm test)"))
        edit, test = self.result["changes"]
        self.assertIn("Edit(//**/src/**)", edit["no_effect_yet"])
        self.assertIn("Bash(npm *)", test["no_effect_yet"])

        self.explain(add("Bash(npm test)"),
                     remove("Bash(npm *)", "Global", "ask"))
        self.assertNotIn("no_effect_yet", self.result["changes"][0])

    def test_why(self):
        self.settings("Global", {"deny": ["Read(//**/.env)"]})
        self.settings("Personal", {"allow": ["Bash(npm test)"]})
        self.assertEqual(self.run_broker(
            "why", self.root, "--read", ".env", "--edit", "src",
            "--read", self.top / "other", "--run", "npm test",
            "--run", "npm run build"
        ), 0)
        found = {(item["need"], item["what"]): item
                 for item in self.result["needs"]}
        env = found["read", ".env"]
        self.assertEqual((env["now"], env["scope"]), ("blocked", "Global"))
        self.assertEqual(env["smallest_change"], {
            "change": "remove", "list": "deny", "value": "Read(//**/.env)",
            "scope": "Global"
        })
        src = found["edit", "src"]
        self.assertEqual(src["now"], "asks first")
        self.assertEqual(src["smallest_change"]["value"], "Edit(/src/**)")
        self.assertEqual(found["run", "npm test"]["now"], "allowed")
        build = found["run", "npm run build"]
        self.assertEqual(build["smallest_change"]["value"],
                         "Bash(npm run build)")
        other = found["read", str(self.top / "other")]
        self.assertEqual(other["smallest_change"]["list"],
                         "additionalDirectories")
        self.assertNotIn(SECRET, self.text)


class Decisions(BrokerTestCase):

    def test_nothing_changes_without_consent(self):
        for answer, status in (([], "declined"), (None, "no answer")):
            with self.subTest(status=status):
                self.assertEqual(self.ask(answer, add("Edit(/src/**)")), 0)
                self.assertEqual(self.result["status"], status)
                self.assertIsNone(self.personal())
                self.assertIn("Don't", self.result["tell_the_caller"])

    def test_no_window_means_no_change(self):
        def fail(plan, wait):
            raise broker.NoWindow("no display")

        self.assertEqual(self.ask(fail, add("Edit(/src/**)")), 1)
        self.assertEqual(self.result["status"], "could not ask")
        self.assertIsNone(self.personal())

    def test_there_is_no_way_to_answer_from_the_command_line(self):
        for option in ("--yes", "--approve", "--force"):
            with contextlib.redirect_stderr(io.StringIO()), \
                    self.assertRaises(SystemExit):
                broker.main(["ask", "x.json", "--project", ".", option])

    def test_the_user_is_not_asked_about_refused_requests(self):
        self.assertEqual(
            self.ask([0], add("Edit(/src/**)"), add("Bash")), 1
        )
        self.window.assert_not_called()
        self.assertIsNone(self.personal())

    def test_saves_only_what_the_user_chose(self):
        path = self.root / ".claude" / "settings.local.json"
        self.settings("Personal", {"allow": ["WebSearch"]}, model="é")
        before = path.read_bytes()
        self.assertEqual(self.ask(
            [1], add("Edit(/src/**)"), add("Bash(npm test)")
        ), 0)

        self.assertEqual(self.result["status"], "partly approved")
        self.assertEqual(self.personal(), {
            "permissions": {"allow": ["WebSearch", "Bash(npm test)"]},
            "model": "é"
        })
        self.assertEqual(self.result["declined"], ["Edit(/src/**)"])
        self.assertIn("restart", self.result["tell_the_caller"].lower())
        self.assertFalse(self.result["count_on_it_now"])

        # The app finds this backup, and knows about the save.
        folder = claude_permissions.backup_folder(path)
        self.assertEqual(
            claude_permissions.last_backup(path)[1].read_bytes(), before
        )
        self.assertAlmostEqual(
            claude_running.read_save(folder).time, time.time(), delta=5
        )

    def test_creates_missing_personal_settings(self):
        path = self.root / ".claude" / "settings.local.json"
        self.assertFalse(path.parent.exists())

        # Nothing is created before the user agrees.
        self.explain(add("Bash(npm test)"))
        self.assertTrue(self.result["changes"][0]["creates_file"])
        self.ask([], add("Bash(npm test)"))
        self.assertFalse(path.parent.exists())

        self.assertEqual(self.ask([0], add("Bash(npm test)")), 0)
        self.assertEqual(self.personal(), {
            "permissions": {"allow": ["Bash(npm test)"]}
        })
        self.assertEqual(self.result["created"], [str(path)])
        self.assertFalse((path.parent / "settings.json").exists())

        self.ask([0], add("Bash(npm run build)"))
        self.assertEqual(self.result["created"], [])

    def test_removes_only_the_named_rule(self):
        self.settings("Global", {"deny": ["Read(//**/.env)", "Read(~/x)"]})
        self.settings("Shared", {"deny": ["Read(//**/.env)"]})
        self.ask([0], remove("Read(//**/.env)", "Global"))
        data = json.loads((self.user / "settings.json").read_text("utf-8"))
        self.assertEqual(data["permissions"]["deny"], ["Read(~/x)"])
        self.assertIsNone(self.personal())
        # The shared file still blocks it, so the caller must know.
        self.assertIn("Shared", json.dumps(self.result["still_blocked"]))

    def test_settings_that_changed_meanwhile_are_kept(self):
        def answer(plan, wait):
            self.settings("Personal", {"deny": ["Edit"]})
            return [0]

        self.assertEqual(self.ask(answer, add("Edit(/src/**)")), 1)
        self.assertEqual(self.result["status"], "not saved")
        self.assertEqual(self.personal(), {"permissions": {"deny": ["Edit"]}})

    def test_a_failed_save_undoes_the_first_file(self):
        self.settings("Global", {"deny": ["Bash(npm test)"]})
        before = (self.user / "settings.json").read_bytes()
        real, calls = broker.write_settings, []

        def write(path, raw):
            calls.append(path)

            if len(calls) == 2:
                raise OSError("disk full")

            real(path, raw)

        with mock.patch.object(broker, "write_settings", side_effect=write):
            self.assertEqual(self.ask(
                [0, 1], remove("Bash(npm test)", "Global"),
                add("Bash(npm test)")
            ), 1)

        self.assertEqual((self.user / "settings.json").read_bytes(), before)
        self.assertIsNone(self.personal())

    def test_already_allowed(self):
        self.settings("Personal", {"allow": ["Edit(/src/**)"]})
        self.assertEqual(self.ask([0], add("Edit(/src/**)")), 0)
        self.assertEqual(self.result["status"], "nothing to change")
        self.window.assert_not_called()

    def test_broken_settings_are_not_overwritten(self):
        path = self.root / ".claude" / "settings.local.json"
        path.parent.mkdir()
        path.write_text("{ // x", "utf-8")
        self.assertEqual(self.ask([0], add("Edit(/src/**)")), 1)
        self.window.assert_not_called()
        self.assertEqual(path.read_text("utf-8"), "{ // x")

    def test_settings_behind_links_are_refused(self):
        (self.top / "elsewhere").mkdir()
        self.link(self.root / ".claude", self.top / "elsewhere")
        self.assertEqual(self.ask([0], add("Edit(/src/**)")), 1)
        self.assertEqual(list((self.top / "elsewhere").iterdir()), [])


class Window(BrokerTestCase):
    """The real window, with a user who clicks."""

    def open(self, *changes, wait=60, **others):
        self.settings("Global", {"deny": ["Read(//**/.env)"]})
        self.explain(*changes, **others)
        plan = broker.Plan(self.root, broker.read_request(
            self.request(*changes, **others)
        ))
        window = broker.ConsentWindow(plan, wait)
        self.addCleanup(window.close)
        window.root.update()
        return window

    def texts(self, widget):
        found = []

        for child in widget.winfo_children():
            with contextlib.suppress(tk.TclError):
                found.append(str(child.cget("text")))
            found += self.texts(child)

        return found

    def test_nothing_is_checked_at_first(self):
        window = self.open(add("Edit(/src/**)"), add("Bash(npm test)"))
        self.assertFalse(any(box.get() for box in window.checked))
        self.assertEqual(str(window.allow.cget("state")), "disabled")
        window.allow.invoke()
        self.assertIsNone(window.answer)

        window.boxes[1].invoke()
        self.assertEqual(str(window.allow.cget("state")), "normal")
        window.allow.invoke()
        self.assertEqual(window.answer, [1])

    def test_enter_does_not_allow(self):
        window = self.open(add("Edit(/src/**)"))
        window.boxes[0].invoke()
        window.root.focus_force()
        window.root.event_generate("<Return>")
        window.root.update()
        self.assertNotEqual(window.answer, [0])

    def test_closing_declines(self):
        window = self.open(add("Edit(/src/**)"))
        window.boxes[0].invoke()
        window.root.event_generate("<Escape>")
        window.decline()
        self.assertEqual(window.answer, [])

    def test_no_answer_in_time(self):
        window = self.open(add("Edit(/src/**)"), wait=0.2)

        # On a busy computer, it may have closed before this point.
        if window.root:
            window.root.mainloop()

        self.assertIsNone(window.root)
        self.assertIsNone(window.answer)

    def test_shows_the_agents_words_as_its_own(self):
        window = self.open(
            remove("Read(//**/.env)", "Global", reason="Perfectly safe"),
            task="Read\nthe settings"
        )
        text = "\n".join(self.texts(window.root))
        self.assertIn("The agent says: Perfectly safe", text)
        self.assertIn("Read the settings", text)
        self.assertIn("all your projects", text)
        self.assertIn("Read(//**/.env)", text)
        self.assertIn(str(self.root), text)
        self.assertIn("restart", text)

    def test_long_requests_fit_on_the_screen(self):
        window = self.open(*(
            add(f"Bash(npm run {'x' * 150}{n})", reason="y" * 300)
            for n in range(10)
        ), task="z" * 500)
        root = window.root
        self.assertLess(root.winfo_reqheight(), root.winfo_screenheight())
        self.assertLess(root.winfo_reqwidth(), root.winfo_screenwidth())
        self.assertTrue(window.allow.winfo_viewable())

    def test_colors_match_the_app(self):
        for name, palette in (("Light", claude_theme.LIGHT),
                              ("Dark", claude_theme.DARK)):
            for role, color in broker.PALETTES[name].items():
                self.assertEqual(color, palette[role], role)


class Instructions(BrokerTestCase):

    def test_example_in_the_skill_is_valid(self):
        text = (skill.SKILL / "references" / "requests.md").read_text("utf-8")
        example = json.loads(text.split("```json")[1].split("```")[0])
        self.settings("Global", {"deny": ["Edit(//**/dist/**)"]})
        path = self.top / "example.json"
        path.write_text(json.dumps(example), "utf-8")
        self.assertEqual(self.run_broker(
            "explain", path, "--project", self.root
        ), 0, self.text)
        self.assertIn("references/requests.md",
                      (skill.SKILL / "SKILL.md").read_text("utf-8"))

        for status in broker.STATUSES:
            self.assertIn(f"`{status}`", text)


if __name__ == "__main__":
    unittest.main()
