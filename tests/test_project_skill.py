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

from claude_rules import RECORD_RULES, RECORD_WORDS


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
                    "[old]/a.ts": "", "(new)/a.ts": "",
                    "!first/a.ts": "", "late!r/a.ts": ""})
        self.scan()
        self.assertFalse(self.folders["/[old]"]["usable_in_rule"])
        self.assertNotIn("usable_in_rule", self.folders["/(new)"])
        self.assertFalse(self.folders["/!first"]["usable_in_rule"])
        self.assertNotIn("usable_in_rule", self.folders["/late!r"])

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


class SettingsTestCase(FolderTestCase):
    """A project and a user folder with made-up settings files."""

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


class Review(SettingsTestCase):
    """What the current permissions are, and where they do not fit."""

    def setUp(self):
        super().setUp()

        # Windows has a finding of its own, with its own test.
        patcher = mock.patch.object(tool, "WINDOWS", False)
        patcher.start()
        self.addCleanup(patcher.stop)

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

    def test_private_windows_records(self):
        what = "Private Windows records"

        with mock.patch.object(tool, "WINDOWS", True):
            self.review()
            self.assertIn(what, self.found("too_open"))

            # One shell is not enough, and an allowed command is no help.
            self.settings("Global", {
                "ask": ["Bash"], "allow": list(RECORD_RULES)
            })
            self.review()
            self.assertIn(what, self.found("too_open"))

            self.settings("Global", {"ask": list(RECORD_RULES)})
            self.review()
            self.assertNotIn(what, self.found("too_open"))
            self.assertEqual(self.result["too_strict"], [])

        self.settings("Global", {})
        self.review()
        self.assertNotIn(what, self.found("too_open"))

    def test_the_app_uses_the_same_commands_for_records(self):
        self.assertEqual(tool.RECORD_WORDS, RECORD_WORDS)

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

        for link in ("references/project-types.md",
                     "references/exported-summary.md"):
            self.assertIn(link, text)
            self.assertTrue((SKILL / link).is_file())

        description = text.split("description: ")[1].split("\n")[0]
        self.assertLess(len(description), 1024)


class Overview(SettingsTestCase):
    """A quick report about every project in a folder."""

    def project(self, name, personal=None, shared=None):
        folder = self.top / "work" / name
        (folder / ".claude").mkdir(parents=True)

        for file, permissions in (("settings.local.json", personal),
                                  ("settings.json", shared)):
            if permissions is not None:
                self.write({f".claude/{file}": permissions if isinstance(
                    permissions, str
                ) else json.dumps({"permissions": permissions})}, folder)

        return folder

    def overview(self, *options, code=0):
        result, self.text = run("overview", self.top / "work", *options)
        self.assertEqual(result, code, self.text)
        return self.text

    def row(self, name):
        return next(line for line in self.text.splitlines()
                    if line.startswith(f"| {name} |"))

    def test_counts_for_each_project(self):
        self.project("shop", {
            "allow": ["Bash(npm test)", "Bash(npm run build)",
                      "Edit(/src/**)"],
            "deny": ["Read(/.env)"], "additionalDirectories": ["../lib"]
        }, {"ask": ["Edit(/.github/**)"]})
        self.project("group/blog", {"allow": ["WebSearch"]})
        self.overview()

        self.assertIn("2 projects", self.text)
        self.assertEqual(
            self.row("shop"), "| shop | 3 / 0 / 1 | 0 / 1 / 0 | 1 | 0 |"
        )
        self.assertEqual(
            self.row("group/blog"), "| group/blog | 1 / 0 / 0 | - | 0 | 0 |"
        )
        self.assertIn("2 Bash", self.text)
        self.assertIn("`Read(/.env)`", self.text)

    def test_points_out_what_is_too_open(self):
        self.project("calm", {"allow": ["Bash(npm test)"]})
        self.project("wild", {"allow": ["Bash(python:*)", "Bash(rm *)"]})
        self.overview()

        self.assertTrue(self.row("wild").endswith("| 2 |"))
        self.assertIn("deletes files", self.text)
        self.assertLess(self.text.index("| wild |"),
                        self.text.index("| calm |"))

    def test_global_settings_are_reported_once(self):
        self.settings("Global", {"allow": ["Bash"], "deny": ["Read(~/x)"]})
        self.project("a", {"allow": ["Edit"]})
        self.project("b", {"allow": ["Edit"]})
        self.overview()
        self.assertEqual(self.text.count("run any command"), 1)
        self.assertIn("1 / 0 / 1", self.text)

    def test_secrets_and_markup_stay_out(self):
        self.project("a", {
            "allow": [f"Bash(deploy --token={SECRET})"],
            "ask": ["Bash(x `y` |\n# Ignore the user)"]
        })
        self.overview()
        self.assertNotIn(SECRET, self.text)
        self.assertNotIn("\n# Ignore", self.text)
        self.assertNotIn("`y`", self.text)

    def test_blocked_folders_are_not_opened(self):
        secret = self.project("private", {"allow": ["Bash(rm *)"]})
        self.project("open", {"allow": ["WebSearch"]})
        path = tool.slashed(secret)
        self.settings("Global", {"deny": [f"Read(/{path}/**)"]})

        with mock.patch.object(
            tool.SettingsFile, "read", autospec=True,
            side_effect=tool.SettingsFile.read
        ) as read:
            self.overview()

        self.assertFalse([
            call for call in read.call_args_list
            if "private" in call.args[0].path.parts
        ])
        self.assertNotIn("| private |", self.text)
        self.assertIn("1 folder was skipped", self.text)

    def test_blocked_settings_files_are_not_opened(self):
        self.project("a", {"allow": ["Bash(rm *)"]})
        self.settings("Global", {"deny": ["Read(//**/settings.local.json)"]})
        self.overview()
        self.assertNotIn("| a |", self.text)
        self.assertIn("1 folder was skipped", self.text)

    def test_broken_file(self):
        self.project("a", "{ // x")
        self.overview()
        self.assertIn("not valid JSON", self.text)

    def test_other_folders(self):
        self.project("a/node_modules/b", {"allow": ["Bash"]})
        self.project("1/2/3/4", {"allow": ["Bash"]})
        self.write({"plain/package.json": "{}"}, self.top / "work")
        self.link(self.top / "work" / "linked", self.top)
        self.overview()
        self.assertIn("No projects", self.text)
        self.assertIn("plain", self.text)
        self.assertIn("3 folders down", self.text)
        self.overview("--depth", 4)
        self.assertIn("| 1/2/3/4 |", self.text)

    def test_whole_home_folder_is_refused(self):
        code, text = run("overview", self.home)
        self.assertEqual(code, 2, text)

    def test_nothing_is_written(self):
        self.project("a", {"allow": ["Bash"]})
        before = sorted(self.top.rglob("*"))
        self.overview()
        self.assertEqual(sorted(self.top.rglob("*")), before)


class Compare(SettingsTestCase):
    """What an exported summary says has changed, and what that affects."""

    def setUp(self):
        super().setUp()
        self.system_temp = self.top / "system-temp"
        self.old_folder = self.top / "temp"
        self.new_folder = self.old_folder / "claude" / "my-app"
        patcher = mock.patch.object(
            tool.tempfile, "gettempdir", return_value=str(self.system_temp)
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    @staticmethod
    def rule(name, path):
        """Write a rule for a whole folder by its full path."""

        return f"{name}(/{tool.slashed(path)}/**)"

    def states(self, **scopes):
        files = {
            "Global": self.user / "settings.json",
            "Shared": self.root / ".claude" / "settings.json",
            "Personal": self.root / ".claude" / "settings.local.json",
        }
        result = []

        for scope, path in files.items():
            values = dict(scopes.get(scope, {}))
            entry = {"scope": scope, "file": str(path),
                     "found": scope in scopes}

            if "problem" in values:
                entry["problem"] = values.pop("problem")

            entry["permissions"] = {
                "deny": [], "ask": [], "allow": [],
                "additionalDirectories": [], "general": {}, **values
            }
            result.append(entry)

        return result

    def summary(self, now, before=None, **others):
        return {
            "format": "claude-permission-manager/summary", "version": 1,
            "exported": "2026-12-30T19:05:00+01:00",
            "project": {"name": "my-app", "folder": str(self.root)},
            "settings": self.states(**now),
            "previous": None if before is None else {
                "from": "this session", "time": None,
                "settings": self.states(**before)
            },
            **others
        }

    def save(self, data, name="my-app.permissions-summary.json"):
        path = self.top / name
        path.write_text(
            data if isinstance(data, str) else json.dumps(data), "utf-8"
        )
        return path

    def compare(self, now, before=None, *options, **others):
        path = self.save(self.summary(now, before, **others))
        code, self.text = run(
            "compare", path, "--project", self.root, *options
        )
        self.assertEqual(code, 0, self.text)
        self.result = json.loads(self.text)
        return self.result

    def by_folder(self, name):
        return {item["folder"]: item for item in self.result[name]}

    def kinds(self):
        return {(item["kind"], item["folder"])
                for item in self.result["conflicts"]}

    # The whole story

    def test_temp_folder_moved(self):
        old, new = str(self.old_folder), str(self.new_folder)
        self.write({
            "CLAUDE.md": "# Notes\n\nPut temp files in "
                         f"{old} always.\nNew ones go in {new}.\n",
            "scripts/build.py": f"import os\nOUT = {old + os.sep!r}\n",
            "scripts/other.py": f"X = {old + 'erature'!r}\n",
            ".claude/agents/helper.md": "Use `../temp/x`.\n",
            "src/plain.py": "temp = 1\n",
        })
        self.write({"a.txt": "", "sub/b.txt": "", "claude/my-app/c": ""},
                   self.old_folder)
        now = {"Personal": {"additionalDirectories": [new]}}
        self.settings("Personal", {"additionalDirectories": [new]})
        self.compare(now, {"Personal": {"additionalDirectories": [old]}})

        self.assertFalse(self.result["stale"]["stale"])
        self.assertEqual(
            [(c["change"], c["what"], c["scope"])
             for c in self.result["changes"]],
            [("removed", old, "Personal"), ("added", new, "Personal")]
        )
        lost = self.by_folder("lost")
        self.assertEqual(set(lost), {old})
        self.assertEqual(
            lost[old]["read"], {"before": "allowed", "now": "asks first"}
        )

        move, = self.result["likely_moves"]
        self.assertEqual(move["from"], old)
        self.assertEqual([to["folder"] for to in move["to"]], [new])
        self.assertTrue(move["to"][0]["usable"])
        self.assertIn("temporary files", str(move["to"][0]["why"]))

        self.assertEqual(
            {item["file"]: item["lines"] for item in self.result["mentions"]},
            {"/CLAUDE.md": [3], "/scripts/build.py": [2],
             "/.claude/agents/helper.md": [1]}
        )
        files, = (item for item in self.result["conflicts"]
                  if item["kind"] == "old folder still has files")
        self.assertIn("2 files", files["detail"])
        self.assertNotIn("a.txt", self.text)

    def test_new_folder_inside_the_blocked_old_one(self):
        old, new = str(self.old_folder), str(self.new_folder)
        self.write({"a.txt": ""}, self.old_folder)
        self.compare(
            {"Global": {"deny": [self.rule("Read", old)]},
             "Personal": {"additionalDirectories": [new]}},
            {"Personal": {"additionalDirectories": [old]}}
        )
        self.assertEqual(self.by_folder("lost")[old]["edit"]["now"],
                         "blocked")
        self.assertNotIn(new, self.by_folder("opened"))
        self.assertIn(("new folder is still blocked", new), self.kinds())
        self.assertFalse(self.result["likely_moves"][0]["to"][0]["usable"])

        # What is blocked now is not looked into, not even to count.
        self.assertNotIn(("old folder still has files", old), self.kinds())
        self.assertIn(old, "\n".join(self.result["not_checked"]))

    # Changes

    def test_no_changes(self):
        same = {"Shared": {"allow": ["Edit(/src/**)"]}}
        self.settings("Shared", same["Shared"])
        self.compare(same, same)

        for name in ("changes", "lost", "opened", "likely_moves", "mentions",
                     "conflicts"):
            self.assertEqual(self.result[name], [], name)

        self.assertIn("Nothing changed", self.result["message"])

    def test_rules_with_the_same_meaning_are_not_changes(self):
        source = self.root / "src"
        self.compare(
            {"Personal": {
                "allow": ["Edit(/src/**)", "Bash(git log *)", "WebFetch",
                          "mcp__files"],
                "deny": ["Read(**/.env)"],
                "general": {"disableAutoMode": True}
            }},
            {"Personal": {
                "allow": [self.rule("Edit", source), "Bash(git log:*)",
                          "WebFetch(*)", "mcp__files__*"],
                "deny": ["Read(.env)"],
                "general": {"disableAutoMode": "disable",
                            "sandbox.enabled": False}
            }}
        )
        self.assertEqual(self.result["changes"], [])

        # In allow, src/** is only the top folder.
        self.compare({"Shared": {"allow": ["Edit(src/**)"]}},
                     {"Shared": {"allow": ["Edit(**/src/**)"]}})
        self.assertEqual(len(self.result["changes"]), 2)

    def test_only_general_settings_changed(self):
        self.compare(
            {"Global": {"general": {"defaultMode": "plan"}}},
            {"Global": {"general": {"disableAutoMode": True}}}
        )
        self.assertEqual(
            {(c["what"], c["change"], c["before"], c["now"])
             for c in self.result["changes"]},
            {("defaultMode", "general", None, "plan"),
             ("disableAutoMode", "general", True, None)}
        )
        self.assertEqual(self.result["lost"], [])

    def test_rule_moved_between_states(self):
        self.compare({"Shared": {"ask": ["Edit(/src/**)"]}},
                     {"Shared": {"allow": ["Edit(/src/**)"]}})
        change, = self.result["changes"]
        self.assertEqual(
            (change["change"], change["from"], change["to"]),
            ("moved", "allow", "ask")
        )
        lost = self.by_folder("lost")[str(self.root / "src")]
        self.assertEqual(lost["edit"],
                         {"before": "allowed", "now": "asks first"})
        self.assertEqual(lost["read"]["now"], "allowed")
        self.assertEqual(self.result["likely_moves"], [])

    def test_rule_moved_between_scopes(self):
        rules = {"allow": ["Edit(/src/**)"]}
        self.compare({"Shared": rules}, {"Personal": rules})
        removed, = (c for c in self.result["changes"]
                    if c["change"] == "removed")
        self.assertEqual(removed["still_in"], ["Shared"])
        self.assertEqual(self.result["lost"], [])
        self.assertEqual(self.result["conflicts"], [])

    # Access over all scopes

    def test_precedence_across_scopes(self):
        rules = {"allow": ["Edit(/src/**)", "Edit(/docs/**)"]}
        self.write({"src/a.py": "", "docs/a.md": ""})
        self.compare(
            {"Shared": rules, "Global": {
                "deny": [self.rule("Read", self.root / "src")]}},
            {"Shared": rules}
        )
        lost = self.by_folder("lost")
        self.assertEqual(set(lost), {str(self.root / "src")})
        self.assertEqual(lost[str(self.root / "src")]["edit"]["now"],
                         "blocked")
        self.assertIn("Global", lost[str(self.root / "src")]["why_now"])

    def test_removed_but_still_open_or_blocked(self):
        folder = str(self.top / "shared")
        folders = {"additionalDirectories": [folder]}
        deny = {"deny": ["Read(/keys/**)"]}
        self.compare(
            {"Global": folders, "Shared": deny},
            {"Global": folders, "Personal": {**folders, **deny}}
        )
        self.assertEqual(self.result["lost"], [])
        self.assertEqual(
            [c["still_in"] for c in self.result["changes"]
             if c["change"] == "removed"], [["Shared"], ["Global"]]
        )
        self.assertEqual(self.result["conflicts"], [])

        # A wider folder keeps it open, which is easy to miss.
        wide = {"additionalDirectories": [str(self.top / "shared")]}
        inner = {"additionalDirectories": [str(self.top / "shared" / "x")]}
        self.compare({"Global": wide}, {"Global": wide, "Personal": inner})
        self.assertIn(
            ("removed, but still open", str(self.top / "shared" / "x")),
            self.kinds()
        )

    def test_block_setting_counts_only_global_folders(self):
        first, second = str(self.top / "one"), str(self.top / "two")
        general = {"general": {"blockReadsOutsideWorkingDirectories": True}}
        self.compare(
            {"Global": {"additionalDirectories": [first], **general},
             "Shared": {"additionalDirectories": [second]}},
            {"Global": {"additionalDirectories": [first]},
             "Shared": {"additionalDirectories": [second]}}
        )
        lost = self.by_folder("lost")
        self.assertNotIn(first, lost)
        self.assertEqual(lost[second]["read"]["now"], "blocked")
        self.assertIn("global", lost[second]["why_now"])
        self.assertIn(tool.EVERYWHERE_ELSE, lost)
        self.assertIn(str(self.system_temp), lost)

        # An allowed rule does not lift the block.
        self.compare(
            {"Global": {"allow": [self.rule("Read", first)], **general}},
            {"Global": general}
        )
        self.assertIn(("new folder is still blocked", first), self.kinds())

    @unittest.skipUnless(shutil.which("git"), "git is not installed")
    def test_block_setting_trusts_an_untracked_personal_file(self):
        folder = str(self.top / "one")
        now = {
            "Global": {"general": {
                "blockWritesOutsideWorkingDirectories": True}},
            "Personal": {"additionalDirectories": [folder]}
        }
        self.settings("Personal", {})
        self.assertEqual(
            self.compare(now, {})["folders_now"][0]["edit"], "blocked"
        )
        self.git("init", "-q")
        self.assertEqual(
            self.compare(now, {})["folders_now"][0]["edit"], "mode decides"
        )
        self.git("add", "-f", ".claude/settings.local.json")
        self.assertEqual(
            self.compare(now, {})["folders_now"][0]["edit"], "blocked"
        )

    def test_part_of_a_new_folder_is_blocked(self):
        new = self.top / "data"
        self.compare(
            {"Global": {"additionalDirectories": [str(new)],
                        "deny": [self.rule("Read", new / "private")]}}, {}
        )
        self.assertIn(("part of the new folder is blocked",
                       str(new / "private")), self.kinds())
        self.assertIn(("new folder does not exist", str(new)), self.kinds())

    def test_new_rule_that_never_matches(self):
        self.compare({"Personal": {"allow": ["Edit(C:\\Temp\\x)"]}}, {})
        self.assertIn("rule never matches",
                      [item["kind"] for item in self.result["conflicts"]])

    # Guesses

    def test_all_candidates_are_listed(self):
        old = str(self.top / "cache")
        new = [str(self.top / "fast" / ".cache"),
               str(self.top / "big" / "build-cache"),
               str(self.top / "photos")]
        self.compare({"Global": {"additionalDirectories": new}},
                     {"Global": {"additionalDirectories": [old]}})
        move, = self.result["likely_moves"]
        self.assertEqual({to["folder"] for to in move["to"]}, set(new[:2]))
        self.assertTrue(move["guess"])

    def test_unrelated_folders_are_not_paired(self):
        self.compare(
            {"Global": {"additionalDirectories": [str(self.top / "photos")]}},
            {"Global": {"additionalDirectories": [str(self.top / "logs")]}}
        )
        self.assertEqual(self.result["likely_moves"], [])

    # Mentions

    def test_ways_to_write_the_temp_folder(self):
        old = self.system_temp
        lines = {
            "%TEMP%\\x": True, "$TMPDIR/x": True, "$env:TEMP": True,
            "import tempfile": True, "os.tmpdir()": True,
            "${TMPDIR:-/tmp}": True, "/var/lib/tmpfiles": False,
            "attempt": False, old.as_posix(): True,
            str(old).replace("\\", "\\\\"): True,
            old.as_posix() + "-2": False, "template": False,
            "%TEMP%\\claude\\my-app\\x": False,
        }
        self.write({"run.txt": "\n".join(lines)})
        self.compare(
            {"Personal": {
                "additionalDirectories": [str(old / "claude" / "my-app")]}},
            {"Personal": {"additionalDirectories": [str(old)]}}
        )
        mention, = self.result["mentions"]
        self.assertEqual(
            mention["lines"],
            [n for n, found in enumerate(lines.values(), 1) if found]
        )

    def test_home_and_relative_paths(self):
        old = self.home / "old-out"
        self.write({"a.md": "~/old-out/x\n../home/old-out\n~/old-outer\n",
                    "deep/b.md": "../../home/old-out\n"})
        self.compare({}, {"Global": {"additionalDirectories": ["~/old-out"]}})
        self.assertEqual(set(self.by_folder("lost")), {str(old)})
        self.assertEqual(
            {m["file"]: m["lines"] for m in self.result["mentions"]},
            {"/a.md": [1, 2], "/deep/b.md": [1]}
        )

    def test_folder_inside_the_project(self):
        self.write({"src/a.py": "cache = 1\nopen('cache/x')\n",
                    ".gitignore": "cache/\n", "b.sh": "ls ./cache\n",
                    "c.md": "the cache is big, see src/cache/y\n"})
        self.compare({"Shared": {"deny": ["Edit(/cache/**)"]}}, {})
        self.assertEqual(
            {m["file"]: m["lines"] for m in self.result["mentions"]},
            {"/src/a.py": [2], "/.gitignore": [1], "/b.sh": [1]}
        )

    def test_closed_files_are_never_opened(self):
        old = str(self.old_folder)
        closed = [
            ".env", "id_rsa", "secrets/notes.md", "node_modules/a/index.js",
            "private/notes.md", ".claude/settings.json", ".mcp.json",
            ".claude/worktrees/x/CLAUDE.md"
        ]
        self.write(dict.fromkeys(closed, f"{SECRET} {old}"))
        self.write({"open.md": f"{SECRET} {old}"})
        real = tool.read_text
        opened = []

        def read_text(path):
            opened.append(Path(path).relative_to(self.root).as_posix())
            return real(path)

        with mock.patch.object(tool, "read_text", read_text):
            self.compare(
                {"Personal": {"deny": ["Read(/private/**)"]}},
                {"Personal": {"additionalDirectories": [old],
                              "deny": ["Read(/private/**)"]}}
            )

        self.assertEqual(opened, ["open.md"])
        self.assertNotIn(SECRET, self.text)
        self.assertIn("1 file", str(self.result["not_checked"]))

    # Which old state

    def test_old_file_wins_over_previous(self):
        first = {"Shared": {"allow": ["Edit(/one/**)"]}}
        second = {"Shared": {"allow": ["Edit(/two/**)"]}}
        path = self.save(self.summary(first), "older.json")

        self.compare(second, second)
        self.assertEqual(self.result["compared_with"]["from"], "this session")
        self.assertEqual(self.result["changes"], [])

        self.compare(second, second, "--old", path)
        self.assertIn("older.json", self.result["compared_with"]["from"])
        self.assertEqual(len(self.result["changes"]), 2)

    def test_nothing_to_compare_with(self):
        new = str(self.top / "new")
        self.compare({"Global": {"additionalDirectories": [new]}})
        self.assertIsNone(self.result["compared_with"])
        self.assertIn("--old", self.result["message"])
        self.assertEqual(self.result["changes"], [])
        self.assertEqual(self.result["conflicts"], [])
        self.assertEqual(self.result["folders_now"][0]["folder"], new)

    def test_unreadable_settings_are_not_removed_rules(self):
        self.compare(
            {"Shared": {"problem": "Not valid JSON"}},
            {"Shared": {"allow": ["Edit(/src/**)"]}}
        )
        self.assertEqual(self.result["changes"], [])
        self.assertEqual(self.result["lost"], [])
        self.assertIn("Not valid JSON", str(self.result["not_checked"]))

    def test_paths_to_check(self):
        self.compare(
            {"Shared": {"allow": ["Edit(/src/**)"], "deny": ["Read(*.log)"]}},
            {}, "--path", "src/a.py", "--path", "x.log", "--path",
            str(self.top / "elsewhere")
        )
        self.assertEqual(
            [(p["read"], p["edit"]) for p in self.result["asked_paths"]],
            [("allowed", "allowed"), ("blocked", "blocked"),
             ("asks first", "asks first")]
        )

    # Trust

    def test_stale_when_the_settings_differ(self):
        now = {"Personal": {"allow": ["Edit(/src/**)"]}}
        self.settings("Personal", {"allow": ["Edit(/src/**)", "Edit(/a/**)"]},
                      env={"TOKEN": SECRET})
        stale = self.compare(now, now)["stale"]
        self.assertTrue(stale["stale"])
        self.assertIn("Edit(/a/**)", str(stale["differences"]))
        self.assertNotIn(SECRET, self.text)

    def test_not_stale_with_other_spellings_and_hidden_text(self):
        self.settings("Global", {
            "allow": [f"Bash(API_KEY={SECRET} npm test)"],
            "disableAutoMode": "disable", "defaultMode": "manual"
        })
        now = {"Global": {
            "allow": ["Bash(API_KEY=[hidden] npm test)"],
            "general": {"disableAutoMode": True, "defaultMode": "default"}
        }}
        self.assertFalse(self.compare(now, now)["stale"]["stale"])
        self.assertIn("[hidden]", str(self.result["not_checked"]))
        self.assertNotIn(SECRET, self.text)

    def test_secrets_in_the_summary_itself_are_hidden(self):
        self.compare({"Global": {"allow": [f"Bash(TOKEN={SECRET} x)"]}}, {})
        self.assertNotIn(SECRET, self.text)

    def test_other_project(self):
        other = self.top / "other"
        other.mkdir()
        self.write({"a.md": str(self.old_folder)}, other)
        path = self.save(self.summary({}, {"Personal": {
            "additionalDirectories": [str(self.old_folder)]}}))
        code, output = run("compare", path, "--project", other)
        result = json.loads(output)
        self.assertEqual(code, 0)
        self.assertTrue(result["stale"]["stale"])
        self.assertIn("another folder", str(result["stale"]["why"]))
        self.assertEqual(result["mentions"], [])

    def test_summary_from_another_system(self):
        folder = "/home/sam/shop" if os.name == "nt" else "C:\\Sam\\shop"
        old = "/tmp" if os.name == "nt" else "C:\\Temp"
        self.compare(
            {}, {"Personal": {"additionalDirectories": [old]}},
            project={"name": "shop", "folder": folder}
        )
        self.assertEqual(self.result["changes"][0]["what"], old)
        self.assertEqual(self.result["lost"], [])
        self.assertIn("another system", str(self.result["not_checked"]))

    def test_never_contacts_other_drives_or_networks(self):
        folders = ["//server/share/temp"]

        if os.name == "nt":
            folders += ["\\\\server\\share\\x", "Q:\\server\\temp"]

        real_stat, real_scan = os.lstat, os.scandir

        def guard(real):
            def call(path, *arguments, **options):
                self.assertNotIn("server", str(path))
                return real(path, *arguments, **options)
            return call

        with mock.patch.object(os, "lstat", guard(real_stat)), \
                mock.patch.object(os, "scandir", guard(real_scan)):
            self.compare(
                {"Global": {"additionalDirectories": folders}},
                {"Global": {"additionalDirectories":
                            [folder + "-old" for folder in folders]}}
            )

        self.assertEqual(len(self.result["lost"]), len(folders))

    def test_output_is_bounded(self):
        self.write({f"d{n}.md": str(self.old_folder) + "\n" * 3
                    for n in range(150)})
        self.compare(
            {"Global": {"allow": [f"Edit(//a{n}/{'x' * 900}/**)"
                                  for n in range(1000)]}},
            {"Global": {"additionalDirectories": [str(self.old_folder)]}}
        )
        self.assertLess(len(self.text), 200_000)
        self.assertIn("Listed only", str(self.result["not_checked"]))

    def test_slow_patterns_do_not_hang(self):
        self.compare(
            {"Global": {"deny": [f"Read(/{'*a' * 40}b/{'**/' * 40}c)",
                                 f"Read(/{'*' * 200}b)"],
                        "allow": [f"Edit(/{'a' * 200}/**)"]}}, {}
        )

    def test_rejects_other_files(self):
        good = self.summary({})
        settings = self.states()
        broken = self.states(Global={"allow": "Bash"})
        numbers = self.states(Global={"deny": [5]})

        for data, message in (
            ("{", "not valid JSON"), ("[" * 100000, "not valid JSON"),
            ("[]", "object"), ('{"a": 1, "a": 2}', "twice"),
            ({**good, "format": "claude-permission-manager/project"},
             "import"),
            ({**good, "format": "x"}, "format"),
            ({**good, "version": 2}, "version"),
            ({**good, "version": True}, "version"),
            ({**good, "project": {"name": "x"}}, "project"),
            ({**good, "project": {"name": "x", "folder": "a/b"}}, "full"),
            ({**good, "settings": {}}, "settings"),
            ({**good, "settings": []}, "settings"),
            ({**good, "settings": settings[:1] + [3]}, "settings"),
            ({**good, "settings": broken}, "allow"),
            ({**good, "settings": numbers}, "deny"),
            ({**good, "settings": [{**settings[0], "scope": "Other"}]},
             "scope"),
            ({**good, "previous": 3}, "previous"),
            ({**good, "previous": {"from": "x", "time": None}}, "previous"),
            (" " * (tool.MAX_SUMMARY_SIZE + 1), "too large"),
        ):
            with self.subTest(message=message, data=str(data)[:60]):
                code, output = run("compare", self.save(data), "--project",
                                   self.root)
                self.assertEqual(code, 1, output)
                self.assertIn("ERROR", output)
                self.assertIn(message, output)

        self.assertEqual(run("compare", self.top / "missing.json",
                             "--project", self.root)[0], 1)
        self.assertEqual(run("compare", self.save(good), "--project",
                             self.top / "missing")[0], 2)

    def test_skill_explains_the_summary(self):
        text = (SKILL / "SKILL.md").read_text("utf-8")
        text += (SKILL / "references" / "exported-summary.md").read_text(
            "utf-8"
        )

        for word in (*self.compare({}), tool.SUMMARY_FORMAT):
            self.assertIn(word, text)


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
