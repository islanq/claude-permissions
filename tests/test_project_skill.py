"""The project-permissions skill's helper script."""

import contextlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest

from pathlib import Path
from unittest import mock


SKILL = Path(__file__).parents[1] / "skills" / "project-permissions"
SCRIPT = SKILL / "scripts" / "project_permissions.py"

spec = importlib.util.spec_from_file_location("project_permissions", SCRIPT)
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)

SECRET = "do-not-print-this-value"


def run(*arguments):
    """Return the exit code and printed text of one command."""

    output = io.StringIO()

    with contextlib.redirect_stdout(output):
        code = tool.main([str(argument) for argument in arguments])

    return code, output.getvalue()


class FolderTestCase(unittest.TestCase):

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.top = Path(temporary.name).resolve()
        self.root = self.top / "my-app"
        self.root.mkdir()

    def write(self, files, root=None):
        for name, text in files.items():
            path = (root or self.root) / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")

    def link(self, link, target):
        """Make a folder link, or a junction where links need rights."""

        try:
            link.symlink_to(target, target_is_directory=True)
        except OSError:
            if os.name != "nt":
                raise

            import _winapi
            _winapi.CreateJunction(str(target), str(link))

    def git(self, *arguments):
        subprocess.run(
            ["git", "-c", "user.name=Test", "-c", "user.email=t@example.com",
             "-c", "commit.gpgsign=false", "-c", "core.autocrlf=false",
             "-c", "core.hooksPath=", *arguments],
            cwd=self.root, check=True, capture_output=True
        )

    def scan(self, *options, folder=None):
        code, output = run("scan", folder or self.root, *options)
        self.assertEqual(code, 0, output)
        result = json.loads(output)
        self.text = output
        self.folders = {item["path"]: item for item in result["folders"]}
        self.outside = {item["folder"]: item for item in result["outside"]}
        self.secrets = {
            item["path"]: item for item in result["possible_secrets"]
        }
        return result

    def role(self, path):
        return self.folders[path]["role"]


class Scan(FolderTestCase):

    def test_node_project(self):
        self.write({
            "package.json": json.dumps({
                "main": "dist/index.js",
                "workspaces": ["packages/*"],
                "dependencies": {"shared": "file:../shared-lib"},
            }),
            "tsconfig.json": """{
                // Comments and trailing commas are normal here.
                "compilerOptions": {"outDir": "./compiled",},
                "include": ["src/**/*"],
                "references": [{"path": "../core"}],
            }""",
            "src/index.ts": "", "compiled/index.js": "",
            "tests/index.test.ts": "", "docs/guide.md": "",
            "packages/ui/package.json": "{}", "packages/ui/lib/a.ts": "",
            "node_modules/left-pad/.env": SECRET,
            ".github/workflows/ci.yml": "", "migrations/1.sql": "",
        })
        (self.top / "shared-lib").mkdir()
        result = self.scan()

        self.assertEqual(result["status"], "project")
        self.assertIn("Node.js", result["stacks"])
        self.assertIn("TypeScript", result["stacks"])

        for path, role in {
            "/src": "source", "/compiled": "generated", "/tests": "tests",
            "/docs": "docs", "/node_modules": "dependencies",
            "/packages": "source", "/.github": "ci",
            "/migrations": "migrations",
        }.items():
            with self.subTest(path):
                self.assertEqual(self.role(path), role)

        self.assertIn("tsconfig.json", str(self.folders["/src"]["evidence"]))
        self.assertIn("/packages/ui", self.folders)
        self.assertEqual(self.secrets, {}, "looked inside node_modules")
        self.assertTrue(self.outside["../shared-lib"]["exists"])
        self.assertIn(
            "package.json", self.outside["../shared-lib"]["found_in"][0]
        )
        self.assertFalse(self.outside["../core"]["exists"])

    def test_python_project(self):
        self.write({
            "pyproject.toml": """
                [project]
                name = "my-app"
                [tool.uv.sources]
                helpers = { path = "../helpers", editable = true }
                [tool.pytest.ini_options]
                testpaths = ["checks"]
                [tool.setuptools.packages.find]
                where = ["python"]
            """,
            "python/my_app/__init__.py": "", "checks/check_a.py": "",
            "env/pyvenv.cfg": "", "env/lib/thing.py": "",
            "data/rows.csv": "",
        })
        result = self.scan()

        self.assertIn("Python", result["stacks"])
        self.assertEqual(self.role("/python"), "source")
        self.assertEqual(self.role("/checks"), "tests")
        self.assertEqual(self.role("/env"), "dependencies")
        self.assertEqual(self.role("/data"), "data")
        self.assertIn("../helpers", self.outside)

    def test_other_places_that_name_outside_folders(self):
        self.write({
            "docker-compose.yml": (
                "services:\n  db:\n    ports:\n      - 8080:80\n"
                "    volumes:\n      - ../db-data:/var/lib/data\n"
                "      - ./local:/local\n      - named:/named\n"
            ),
            "app.code-workspace":
                '{"folders": [{"path": "."}, {"path": "../website"}]}',
            "go.mod": "module x\nreplace example.com/y => ../y\n",
            "App/App.csproj":
                '<ProjectReference Include="..\\..\\Common\\Common.csproj"/>'
                '<ProjectReference Include="..\\Inside\\Inside.csproj"/>',
            "Cargo.toml": '[dependencies]\nz = { path = "../z" }\n',
        })
        self.scan()
        self.assertEqual(
            set(self.outside),
            {"../db-data", "../website", "../y", "../Common", "../z"}
        )
        self.assertEqual(
            self.outside["../db-data"]["found_in"],
            ["docker-compose.yml line 6"]
        )

    def test_warns_about_very_broad_outside_folders(self):
        self.write({"package.json": '{"dependencies": {"all": "file:.."}}'})
        self.scan()
        self.assertIn("contains this project", self.outside[".."]["warning"])

    def test_network_folders_are_never_contacted(self):
        self.write({
            "a.code-workspace":
                '{"folders": [{"path": "\\\\\\\\server\\\\share\\\\x"}]}'
        })
        real = os.lstat

        def lstat(path, *arguments, **options):
            self.assertNotIn("server", str(path))
            return real(path, *arguments, **options)

        with mock.patch.object(os, "lstat", lstat):
            self.scan()

        if os.name == "nt":
            self.assertIsNone(next(iter(self.outside.values()))["exists"])

    def test_secrets_are_named_but_never_opened(self):
        files = [
            ".env", "config/.env.production", "certs/server.pem", "id_rsa",
            "credentials.json", "infra/prod.tfvars",
        ]
        harmless = [
            ".env.example", ".env.sample", "id_rsa.pub", "src/env.py",
            "infra/prod.tfvars.example",
        ]
        self.write({"package.json": "{}"})
        self.write(dict.fromkeys(files + harmless, SECRET))
        real = tool.read_text

        def read_text(path):
            self.assertNotIn(Path(path).name, [Path(f).name for f in files])
            return real(path)

        with mock.patch.object(tool, "read_text", read_text):
            self.scan()

        self.assertEqual(set(self.secrets), {"/" + name for name in files})
        self.assertNotIn(SECRET, self.text)

    def test_marks_names_that_cannot_be_used_in_rules(self):
        self.write({"package.json": "{}", "pages/[id]/a.ts": "",
                    "[old]/a.ts": "", "(new)/a.ts": ""})
        self.scan()
        self.assertFalse(self.folders["/[old]"]["usable_in_rule"])
        self.assertNotIn("usable_in_rule", self.folders["/(new)"])

    def test_plain_words_are_not_evidence_for_the_manifest_folder(self):
        self.write({"apps/web/package.json": '{"name": "web", "main": "a.js"}',
                    "apps/web/a.js": "", "package.json": "{}"})
        self.scan()
        self.assertNotIn("Named in", str(self.folders["/apps/web"]))

    def test_links_are_not_followed(self):
        elsewhere = self.top / "elsewhere"
        self.write({"deep/.env": SECRET}, elsewhere)
        self.write({"package.json": "{}"})
        self.link(self.root / "linked", elsewhere)
        result = self.scan()
        self.assertEqual(result["links_not_followed"], ["/linked"])
        self.assertNotIn("/linked", self.folders)
        self.assertEqual(self.secrets, {})

    def test_limits_are_reported(self):
        self.write({f"src/file{number}.py": "" for number in range(30)})
        result = self.scan("--max-entries", 10)
        self.assertIn("10", result["limits_hit"][0])
        self.assertEqual(self.scan()["limits_hit"], [])

        result = self.scan("--max-seconds", 0)
        self.assertIn("time", result["limits_hit"][0])

    def test_unreadable_folders_are_reported(self):
        self.write({"package.json": "{}", "private/a.py": "", "src/a.py": ""})
        real = os.scandir

        def scandir(path):
            if Path(path).name == "private":
                raise PermissionError("no")
            return real(path)

        with mock.patch.object(os, "scandir", scandir):
            result = self.scan()

        self.assertEqual(result["unreadable"], ["/private"])
        self.assertIn("/src", self.folders)

    def test_broken_manifests_do_not_stop_the_scan(self):
        self.write({"package.json": "{oops", "pyproject.toml": "= 1",
                    "tsconfig.json": "[" * 5000, "src/a.py": ""})
        result = self.scan()
        self.assertEqual(self.role("/src"), "source")
        self.assertEqual(len(result["unreadable"]), 3)

    def test_folders_that_are_not_projects(self):
        self.assertEqual(self.scan()["status"], "empty")

        self.write({"holiday/beach.jpg": "", "letter.docx": ""})
        result = self.scan()
        self.assertEqual(result["status"], "not a project")
        self.assertEqual(result["stacks"], {})

    def test_folder_that_holds_several_projects(self):
        self.write({"one/package.json": "{}", "one/.git/HEAD": "",
                    "two/pyproject.toml": "", "two/.git/HEAD": ""})
        self.assertEqual(self.scan()["status"], "several projects")

    def test_refuses_home_and_drive_roots(self):
        with mock.patch.object(Path, "home", return_value=self.root):
            self.assertEqual(run("scan", self.root)[0], 2)

        self.assertEqual(run("scan", self.root.anchor)[0], 2)
        self.assertEqual(run("scan", self.root / "missing")[0], 2)


@unittest.skipUnless(shutil.which("git"), "git is not installed")
class ScanWithGit(FolderTestCase):

    def test_uses_ignore_rules_and_history(self):
        self.write({
            ".gitignore": "output/\n.env\n", "package.json": "{}",
            "src/a.js": "", "build/make.js": "", ".env": SECRET,
            "output/a.js": "",
        })
        self.git("init", "-q")
        self.git("add", ".")
        self.git("commit", "-q", "-m", "First")
        result = self.scan()

        self.assertTrue(result["git"])
        self.assertIn("ignored by git", str(self.folders["/output"]))
        self.assertEqual(self.role("/output"), "generated")
        self.assertEqual(self.folders["/src"]["recent_commits"], 1)
        self.assertIn("ignored by git", self.secrets["/.env"]["why"])

        # Files kept in git are not output, whatever the folder is called.
        self.assertNotEqual(self.role("/build"), "generated")

    def test_project_settings_cannot_run_programs(self):
        marker = self.top / "ran"
        self.write({"package.json": "{}"})
        self.git("init", "-q")
        self.git("config", "core.fsmonitor", f"touch '{marker.as_posix()}' #")
        self.scan()
        self.assertFalse(marker.exists())


class Review(FolderTestCase):
    """What the current permissions are, and where they do not fit."""

    def setUp(self):
        super().setUp()
        self.home = self.top / "home"
        self.user = self.home / ".claude"
        self.user.mkdir(parents=True)

        for patcher in (
            mock.patch.object(Path, "home", return_value=self.home),
            mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": ""})
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def settings(self, scope, permissions, **others):
        path = {
            "Global": self.user / "settings.json",
            "Shared": self.root / ".claude" / "settings.json",
            "Personal": self.root / ".claude" / "settings.local.json",
        }[scope]
        path.parent.mkdir(exist_ok=True)
        path.write_text(
            json.dumps({"permissions": permissions, **others}), "utf-8"
        )

    def review(self):
        code, self.text = run("review", self.root)
        self.assertEqual(code, 0, self.text)
        self.result = json.loads(self.text)
        return self.result

    def found(self, kind):
        return {item["what"] for item in self.result[kind]}

    def test_no_settings_at_all(self):
        self.write({"package.json": "{}", "src/a.js": ""})
        result = self.review()

        self.assertEqual(
            [file["found"] for file in result["settings_files"]], [False] * 3
        )
        for kind in ("too_open", "too_strict", "no_effect"):
            self.assertEqual(result[kind], [])

    def test_only_permissions_are_shown(self):
        self.settings(
            "Global", {"allow": [
                f"Bash(curl -H 'Authorization: Bearer {SECRET}' *)",
                f"Bash(API_KEY={SECRET} npm test)"
            ]}, env={"TOKEN": SECRET}, apiKeyHelper=SECRET
        )
        self.review()

        self.assertNotIn(SECRET, self.text)
        self.assertEqual(
            sum("password or key" in item["why"]
                for item in self.result["too_open"]), 2
        )

    def test_finds_commands_that_can_do_anything(self):
        risky = [
            "Bash", "Bash(*)", "PowerShell(*)", "Bash(python *)",
            "Bash(python:*)", "Bash(npx *)", "Bash(git *)", "Bash(rm *)",
            "Bash(git push *)", "Bash(git push)", "Bash(* --version)",
            "Bash(docker exec *)", "Bash(sudo apt install x)", "WebFetch",
            "mcp__files__*"
        ]
        fine = [
            "Bash(npm test)", "Bash(npm run test *)", "Bash(git log *)",
            "Bash(python -m unittest)", "Bash(npx prettier --check .)",
            "WebFetch(domain:example.com)", "WebSearch", "mcp__files__list"
        ]
        self.settings("Personal", {"allow": risky + fine})
        self.review()
        self.assertEqual(self.found("too_open"), set(risky))

    def test_finds_wide_file_rules(self):
        wide = ["Edit", "Edit(~/**)", "Edit(/**)", "Read(//**)", "Edit(*)"]
        self.settings("Shared", {
            "allow": [*wide, "Edit(/src/**)", "Edit(**/*.md)"],
            "additionalDirectories": ["~", "../..", "../lib"]
        })
        self.review()
        self.assertEqual(self.found("too_open"), {*wide, "~", "../.."})

    def test_finds_secrets_and_sensitive_folders_left_open(self):
        self.write({
            ".env": SECRET, "api/.env": SECRET, "deploy/prod.pfx": SECRET,
            ".github/workflows/ci.yml": "", "migrations/1.sql": "",
            "src/a.py": ""
        })
        self.settings("Global", {"deny": ["Read(//**/.env)"]})
        self.settings("Shared", {
            "allow": ["Edit(/**)"], "ask": ["Edit(/.github/**)"]
        })
        self.review()

        self.assertIn("/deploy/prod.pfx", self.found("too_open"))
        self.assertIn("/migrations", self.found("too_open"))
        self.assertFalse(
            {"/.env", "/api/.env", "/.github"} & self.found("too_open")
        )
        self.assertNotIn(SECRET, self.text)

    def test_depth_of_relative_patterns(self):
        self.write({"a/b/.env": SECRET, "a/keys/x.pfx": SECRET})

        for rules, left in (
            (["Read(.env)", "Read(keys/**)"], set()),
            (["Read(./**/.env)", "Read(/a/keys/*)"], set()),
            (["Read(/.env)", "Read(/keys/**)"],
             {"/a/b/.env", "/a/keys/x.pfx"})
        ):
            with self.subTest(rules):
                self.settings("Personal", {"deny": rules})
                self.review()
                self.assertEqual(self.found("too_open"), left)

    def test_finds_work_that_is_blocked_or_always_asks(self):
        self.write({"src/a.py": "", "tests/test_a.py": "", "docs/a.md": ""})
        self.settings("Global", {
            "deny": ["Bash"], "ask": ["Edit(//**)"], "defaultMode": "dontAsk"
        })
        self.settings("Shared", {"deny": ["Read(/tests/**)"]})
        self.review()
        self.assertEqual(self.found("too_strict"), {
            "Bash", "Edit(//**)", "Read(/tests/**)", "defaultMode: dontAsk"
        })

    def test_modes(self):
        self.settings("Global", {"defaultMode": "bypassPermissions"})
        self.settings("Shared", {"defaultMode": "bypassPermissions"})
        self.review()
        self.assertEqual(
            self.result["too_open"][0]["what"],
            "defaultMode: bypassPermissions"
        )
        self.assertEqual(len(self.result["too_open"]), 1)
        self.assertEqual(self.result["no_effect"][0]["scope"], "Shared")

    def test_finds_rules_with_no_effect(self):
        self.settings("Global", {
            "deny": ["Read(~/my-app/x/**)", "Read(/secrets/**)"],
            "ask": ["Bash(git push *)"]
        })
        self.settings("Personal", {"allow": [
            "Write(/src/**)", "Bash(git push *)", "Edit(/lib/a/**)",
            "Read(C:\\Users\\me)", "Edit(/src/**)"
        ], "deny": ["Edit(/lib/**)"]})
        self.review()
        self.assertEqual(self.found("no_effect"), {
            "Read(/secrets/**)", "Write(/src/**)", "Bash(git push *)",
            "Edit(/lib/a/**)", "Read(C:\\Users\\me)"
        })

    def test_a_rule_with_no_effect_is_not_called_too_open(self):
        self.settings("Global", {"ask": ["Edit(//**)", "Bash(git push *)"]})
        self.settings("Personal", {
            "allow": ["Edit(/**)", "Bash(git push *)"]
        })
        self.review()
        self.assertEqual(self.found("too_open"), set())
        self.assertEqual(
            self.found("no_effect"), {"Edit(/**)", "Bash(git push *)"}
        )

    def test_broken_settings_are_reported(self):
        self.settings("Shared", {"allow": "Bash", "deny": [3]})
        (self.user / "settings.json").write_text("{ // x", "utf-8")
        files = {
            file["scope"]: file for file in self.review()["settings_files"]
        }
        self.assertIn("problem", files["Global"])
        self.assertIn("problem", files["Shared"])

    def test_skill_explains_the_words_it_uses(self):
        text = (SKILL / "SKILL.md").read_text("utf-8")

        for word in ("too_open", "too_strict", "no_effect", "not_checked"):
            self.assertIn(word, text)

        for link in ("references/project-types.md",):
            self.assertIn(link, text)
            self.assertTrue((SKILL / link).is_file())

        description = text.split("description: ")[1].split("\n")[0]
        self.assertLess(len(description), 1024)


class Check(FolderTestCase):

    def data(self, **permissions):
        return {"format": "claude-permission-manager/project", "version": 1,
                "permissions": permissions}

    def check(self, data, *options):
        path = self.top / "rules.json"
        text = data if isinstance(data, str) else json.dumps(data)
        path.write_text(text, encoding="utf-8")
        return run("check", path, *options)

    def assert_rejected(self, data, message, *options):
        code, output = self.check(data, *options)
        self.assertEqual(code, 1, output)
        self.assertIn(message, output)
        self.assertIn("ERROR", output)

    def test_accepts_the_documented_example(self):
        data = self.data(
            allow=["Edit(/src/**)"],
            ask=["Edit(/.github/**)", "Bash(git push *)"],
            deny=["Read(/.env)", "WebFetch"],
            additionalDirectories=["../shared-lib"],
            blockReadsOutsideWorkingDirectories=True
        )
        data["project"] = "my-app"
        data["reasons"] = {
            "Edit(/src/**)": "Main source folder", "../shared-lib": "Used",
            "blockReadsOutsideWorkingDirectories": "Not needed",
        }
        code, output = self.check(data)
        self.assertEqual(code, 0, output)
        self.assertNotIn("ERROR", output)

    def test_example_in_the_skill_is_valid(self):
        text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
        example = text.split("```json\n")[1].split("```")[0]
        code, output = self.check(example)
        self.assertEqual(code, 0, output)
        self.assertNotIn("WARNING", output)

    def test_rejects_wrong_structure(self):
        good = self.data()

        for data, message in (
            ("{", "not valid JSON"), ("[]", "object"),
            ("[" * 100000, "not valid JSON"),
            ("\ufeff{}", "byte order mark"),
            ('{"version": 1, "version": 1}', "twice"),
            ({**good, "format": "x"}, "format"),
            ({**good, "version": True}, "version"),
            ({**good, "version": 1.0}, "version"),
            ({**good, "version": 2}, "version"),
            ({**good, "extra": 1}, "extra"),
            ({**good, "project": 5}, "project"),
            ({**good, "permissions": []}, "permissions"),
            ({"format": good["format"], "version": 1}, "permissions"),
            ({**good, "reasons": {"Edit(/a/**)": "x"}}, "reasons"),
            ({**good, "reasons": []}, "reasons"),
            (self.data(defaultMode="x"), "defaultMode"),
            (self.data(allow="Edit(/a/**)"), "list"),
            (self.data(deny=[""]), "text"),
            (self.data(deny=[5]), "text"),
            (self.data(blockReadsOutsideWorkingDirectories=False), "true"),
            (self.data(blockReadsOutsideWorkingDirectories=1), "true"),
        ):
            with self.subTest(message=message, data=str(data)[:80]):
                self.assert_rejected(data, message)

    def test_rejects_wrong_rules(self):
        for rule in (
            "Read", "Edit", "Edit()", "Edit(src/**)", "Edit(./src/**)",
            "Edit(//c/x/**)", "Edit(~/x)", "Edit(/../x)", "Edit(/a/../b)",
            "Edit(/a\\b)", "Edit(/a//b)", "Edit(/C:/x)", "Edit(/)",
            "Write(/src/**)", "Grep(/x)", "read(/x)", "Edit(/a/**",
            " Edit(/a/**)", "Edit(/a\n/**)",
        ):
            with self.subTest(rule):
                self.assert_rejected(self.data(deny=[rule]), "deny")

    def test_never_pre_approves_other_tools(self):
        for rule in ("Bash(ls)", "Bash", "WebFetch", "mcp__x__y", "*"):
            with self.subTest(rule):
                self.assert_rejected(self.data(allow=[rule]), "allow")

    def test_rejects_repeated_rules(self):
        rule = "Edit(/a/**)"
        self.assert_rejected(self.data(ask=[rule, rule]), "twice")
        self.assert_rejected(self.data(ask=[rule], deny=[rule]), "both")

    def test_rejects_unsafe_folders(self):
        for folder in (
            "/", "~", "~/", "C:\\", "C:/", "C:", "c:x", "", " ", "src",
            "./src", ".", "../x/*", "\\\\server\\share", "/home/me",
            "C:\\Users\\me\\", "/tmp/..", "../a/../../my-app/..//*",
        ):
            with self.subTest(folder):
                self.assert_rejected(
                    self.data(additionalDirectories=[folder]),
                    "additionalDirectories"
                )

        self.assert_rejected(
            self.data(additionalDirectories=["../a", "../a"]), "twice"
        )

        for folder in ("../a", "../../a", "/srv/data", "D:\\work\\a"):
            with self.subTest(folder):
                self.assertEqual(self.check(
                    self.data(additionalDirectories=[folder]))[0], 0)

    def test_compares_with_the_project(self):
        self.write({"src/a.py": ""})
        options = "--project", self.root

        with mock.patch.object(Path, "home", return_value=self.top):
            self.assert_rejected(
                self.data(additionalDirectories=[".."]), "home", *options
            )

        self.assert_rejected(
            self.data(additionalDirectories=["../my-app/src"]), "inside",
            *options
        )
        code, output = self.check(
            self.data(allow=["Edit(/src/**)", "Edit(/scr/**)"]), *options
        )
        self.assertEqual(code, 0)
        self.assertIn("/scr", output)
        self.assertNotIn("Edit(/src/**): no such", output)

    def test_warns_about_doubtful_rules(self):
        for data, message in (
            (self.data(allow=["Edit(/a/b/**)"], deny=["Read(/a/**)"]),
             "no effect"),
            (self.data(allow=["Edit(/a/b/**)"], ask=["Edit(/a/**)"]),
             "no effect"),
            (self.data(allow=["Edit(/.claude/**)"]), "sensitive"),
            (self.data(allow=["Edit(/**)"]), "whole project"),
            (self.data(allow=["Read(/src/**)"]), "not needed"),
            (self.data(additionalDirectories=[".."]), "every folder"),
            (self.data(ask=["Edit(/x/**)"]), "reason"),
        ):
            with self.subTest(message):
                code, output = self.check(data)
                self.assertEqual(code, 0, output)
                self.assertIn(message, output)

    def test_missing_file(self):
        self.assertEqual(run("check", self.top / "missing.json")[0], 1)


if __name__ == "__main__":
    unittest.main()
