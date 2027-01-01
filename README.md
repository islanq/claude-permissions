<img src="docs/images/icon.png" alt="Three bars that reach further and further: blocked, asks first, allowed" width="64">

# Claude Permission Manager

Choose what [Claude Code](https://code.claude.com/docs) may read, edit and run on your computer, without writing JSON by hand.

[![Tests](https://github.com/islanq/claude-permissions/actions/workflows/tests.yml/badge.svg)](https://github.com/islanq/claude-permissions/actions/workflows/tests.yml)

![The file explorer: names colored by permission on the left, the permissions of the chosen folder and the new rule on the right](docs/images/explorer.png)

Claude Code keeps its permissions as rules in settings files, such as `Read(//d/Photos/**)`. This app shows them as ordinary files and folders. You check what you mean, choose **Allow**, **Ask first** or **Block**, and review every change before it is saved.

## Start

You need Windows or Linux and Python 3.13 or later. There is nothing else to install.

```
git clone https://github.com/islanq/claude-permissions.git
cd claude-permissions
python launch.py
```

On Windows, use `py launch.py` if `python` opens the Microsoft Store. On Linux, Tk may be a separate package, such as `python3-tk`. macOS is not supported: the app can stop responding there.

## Your first rule

1. In **File explorer**, check a file, folder or drive.
2. Choose what applies to **Read files** and **Edit files**.
3. Click **Review and apply permissions**. Each line says what changes and why. Uncheck any you do not want.
4. Click **Save changes**. Start a new Claude session if the change does not show.

![The review window: a table with each change, what applies now and after saving](docs/images/review.png)

## Watch how it works

New to permissions? Each short video tells one small story, then shows it in the app. The app's help links to them too. The voice is computer-generated.

| Video | Length | What it explains |
| - | - | - |
| [Who is this rule for?](https://github.com/islanq/claude-permissions/releases/download/help-videos/who-is-it-for.mp4) | 0:52 | Personal, shared and global settings |
| [Why is my "allow" ignored?](https://github.com/islanq/claude-permissions/releases/download/help-videos/ignored-allow.mp4) | 0:31 | A block always wins |
| [Look, but don't touch](https://github.com/islanq/claude-permissions/releases/download/help-videos/look-dont-touch.mp4) | 0:26 | Reading and editing have separate rules |
| [What if there's no rule?](https://github.com/islanq/claude-permissions/releases/download/help-videos/no-rule.mp4) | 0:34 | The permission mode decides |
| [What do the colors mean?](https://github.com/islanq/claude-permissions/releases/download/help-videos/colors.mp4) | 0:29 | Red, amber, green and no color |
| [I locked everything and Claude broke](https://github.com/islanq/claude-permissions/releases/download/help-videos/locked-out.mp4) | 0:31 | Claude needs some files of its own |
| [Can a program get past my rules?](https://github.com/islanq/claude-permissions/releases/download/help-videos/programs.mp4) | 0:33 | What rules do not stop, and what a sandbox does |
| [I made a mistake](https://github.com/islanq/claude-permissions/releases/download/help-videos/mistake.mp4) | 0:28 | Taking a rule away again |

## What else it does

- **Current permissions** lists every rule with its real path. Search, sort, group and filter it, find rules that have no effect, and show the links and junctions in places that your rules cover.
- **File types** covers groups such as photos, documents or files with passwords.
- With a project open, your user folder and drives are listed below its files, so you can set permissions inside and outside the project together.
- **Choose files...** and **Add path...** set permissions for single files, several files and folders at once, or a drive that is not connected.
- **Permissions > Commands...** lists the PowerShell and Bash commands that Claude may run, must ask about or cannot run, and adds more.
- **Permissions > Common patterns...** has ready-made rules, for example to let agents ask you for access, or to let Claude work freely in each project folder.
- Before saving, the app looks for links and junctions that lead around your rules, and offers to cover the real place too. **Permissions > Check links and junctions...** does this for all saved rules.
- The file tree shows what the saved rules do to each item, in color and in words: red for blocked, amber for asks first, green for allowed.
- Typed paths can use `*` and `**`. **Add path...** says in plain words what such a path covers, offers a correction you can click, and shows real examples.
- **Permissions > Ask before private Windows records...** makes Claude ask before it runs commands that show event logs, crash dumps or reliability history. On Windows, the app points it out while this is missing.
- **Settings > General Claude settings...** covers wider choices, such as keeping Claude inside the project.
- **File > Export permissions summary...** saves what applies to a project now and before, so that Claude can catch up with your changes.
- **File > Import project permissions...** opens suggestions for one project, made by the skill below.
- **Help** (F1) explains the rules in plain words, with a link to the official docs beside each fact.

![The list of current permissions, grouped by drive](docs/images/permissions.png)

### Where the rules go

| Settings scope | File | Applies to |
| - | - | - |
| Global | `~/.claude/settings.json` | You, in every project |
| Personal | `.claude/settings.local.json` in the project | You, in this project |
| Shared | `.claude/settings.json` in the project | Everyone who works on the project |

The app's help has diagrams of which file wins, and why. In short: **Blocked** wins over **Asks first**, and **Asks first** wins over **Allowed**, whichever file they are in.

### What keeps your settings safe

- Nothing is saved until you have seen every change.
- The app keeps the last 10 copies of each settings file in `~/.claude/permission-manager-backups`.
- The line below the app's name shows at a glance whether Claude already uses your settings: it compares their last change with the time Claude started, and offers a restart. Turn the reminder off with **Settings > Remind me to restart Claude**.
- It warns about rules that would have no effect, or that would stop Claude from using its own files.

## Let Claude suggest the rules

The `project-permissions` skill lets Claude look at a project, judge the rules you have, and suggest better ones for that type of project. Copy it to your skills folder:

```powershell
# Windows
New-Item -ItemType Directory -Force "$HOME\.claude\skills" | Out-Null
Copy-Item -Recurse -Force skills\project-permissions "$HOME\.claude\skills\"
```

```bash
# Linux
mkdir -p ~/.claude/skills && cp -r skills/project-permissions ~/.claude/skills/
```

Then ask in your own words, in a new Claude session:

> This is our current project folder. I feel like our permissions are too permissive, but I'm not sure. Can you also recommend what the best practices are for this type of project?

Claude answers whether the rules are too open, too strict or fine, and writes a JSON file with what to add. Import that file in the app and review it like any other change. The skill never changes your settings unless you allow it in a window (see below), never opens files that look like secrets, and an imported file can never allow commands or loosen a rule you have.

### When an agent lacks a permission

An agent in any project can ask for what it needs. Tell it:

> If a permission stops you, use the project-permissions skill to ask me.

The skill then acts as a broker between that agent and you:

1. It finds the rule that causes the problem, and prepares the smallest change that solves it.
2. A window explains each change: what Claude could do afterwards, what to be careful with, and the agent's reason. Nothing is checked at first. You allow all of it, some or nothing.
3. Only what you allowed is saved, after a backup. The agent is told the result, and that it can count on the change only after you restart Claude.

An agent cannot answer for you: the script has no option for that. It also refuses requests for every command, whole drives, key folders and Claude's own settings. This prevents mistakes, but it is not a lock: see "What rules cannot do".

### See all projects at once

> Give me a quick summary of the permissions in each of my projects.

Claude reads the settings of every project in a folder and shows a table: how many rules allow, ask or block, which extra folders are open, and what is worth checking. It skips folders that your global settings block, and hides text that looks like a password.

### After you change permissions

An agent that already works in the project may still use the old folders. Choose **File > Export permissions summary...** and tell Claude:

> My permissions changed. Use the project-permissions skill with shop.permissions-summary.json.

For example, if you replaced access to your temp folder with `C:\temp\claude\shop`, Claude learns that temporary files probably belong there now, checks what still uses the old folder, and gives you a short report with anything that is unresolved.

## What rules cannot do

Rules cover Claude's own file tools. They do not fully cover shell commands or other programs that Claude starts. Rules for commands match the command as it is written, so a script can get past them. For stronger limits, use Claude Code's [sandbox](https://code.claude.com/docs/en/sandboxing) or a separate computer or container.

## Work on the code

The app uses only Python's standard library.

```
python -m unittest
```

The tests open real windows for a moment. They use temporary folders and never touch your own settings.

| File | What it holds |
| - | - |
| `launch.py` | Starts the app |
| `claude_rules.py` | The rule logic, without any interface |
| `claude_settings.py` | The words used on every screen, and the general settings |
| `claude_permissions.py`, `claude_drives.py`, `claude_filetypes.py` | The main window: basics, then drives and scopes, then file types |
| `claude_views.py`, `claude_dialogs.py`, `claude_commands.py` | Lists, the review window and other dialogs |
| `claude_theme.py`, `claude_icons.py` | Colors for light and dark, and the icons, which are drawn in code |
| `claude_menus.py` | The menu bar |
| `claude_help.py`, `claude_diagrams.py` | Help texts with their sources, and the diagrams in them |
| `claude_import.py`, `claude_export.py` | Reading suggestions, and writing permission summaries |
| `claude_links.py` | Finding links and junctions that lead around rules |
| `claude_recipes.py` | Ready-made rules for common wishes |
| `claude_status.py` | The color and words for each item in the file tree |
| `claude_running.py` | Finding running Claude programs, and restarting the Claude app |
| `claude_picker.py` | The window to browse for several files and folders |
| `videos/` | The drawings, scripts and app pictures that the help videos are made from |
| `skills/project-permissions/` | The skill, its scripts and its advice per type of project |

To change a color, edit `LIGHT` and `DARK` in `claude_theme.py`. A test checks that text stays readable. To change a word everywhere, edit `claude_settings.py`.

## License

[MIT](LICENSE). This is an independent project. It is not made or endorsed by Anthropic.
