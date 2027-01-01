"""Help texts, with links to the official Claude Code documentation.

Each line of a topic is a paragraph, with this markup:

    # Title             a heading
    [diagram: name]     a diagram from claude_diagrams.py
    [video: name]       a link to the video in VIDEOS
    Text. [[key]]       a link to the section in SOURCES that says so

Give every fact about Claude Code a source. Text about this app, or our own
advice, has none, so that readers can tell the two apart.
"""

import re

from collections import namedtuple

from claude_settings import DOCS, MODES


Topic = namedtuple("Topic", "title text")
Line = namedtuple("Line", "text heading diagram video sources")
Video = namedtuple("Video", "title length url")

# Each is made from the folder in videos/ with the same name.
VIDEOS = {
    name: Video(title, length, "https://github.com/islanq/claude-permissions/"
                f"releases/download/help-videos/{name}.mp4")
    for name, title, length in (
        ("who-is-it-for", "Who is this rule for?", "0:52"),
        ("ignored-allow", "Why is my \"allow\" ignored?", "0:31"),
        ("look-dont-touch", "Look, but don't touch", "0:26"),
        ("no-rule", "What if there's no rule?", "0:34"),
        ("colors", "What do the colors mean?", "0:29"),
        ("locked-out", "I locked everything and Claude broke", "0:31"),
        ("programs", "Can a program get past my rules?", "0:33"),
        ("mistake", "I made a mistake", "0:28"),
    )
}

DOCS_MENU = (
    ("Permissions documentation", DOCS + "permissions"),
    ("Permission modes documentation", DOCS + "permission-modes"),
    ("Settings files documentation", DOCS + "settings"),
    ("All settings documentation", DOCS + "settings-reference"),
)

# The sections that support the texts, as {key: (title, address)}.
SOURCES = {
    key: (title, DOCS + address) for key, title, address in (
        ("system", "Permission system", "permissions#permission-system"),
        ("rules", "Manage permissions", "permissions#manage-permissions"),
        ("syntax", "Rule syntax", "permissions#permission-rule-syntax"),
        ("wildcards", "Wildcards", "permissions#wildcard-patterns"),
        ("bash-limits", "What a Bash rule doesn't match",
         "permissions#bash-rule-limits"),
        ("auto-rules", "Auto mode rules", "settings-reference#automode"),
        ("paths", "Read and Edit rules", "permissions#read-and-edit"),
        ("links", "Symlinks and junctions", "permissions#symlinks"),
        ("protected", "Protected paths", "permission-modes#protected-paths"),
        ("hooks", "Rules, hooks and mods",
         "permissions#precedence-among-rules-hooks-and-mods"),
        ("directories", "Working directories",
         "permissions#working-directories"),
        ("mcp", "Files and MCP servers",
         "permissions#limit-file-access-through-mcp-servers"),
        ("sandbox-rules", "Permissions and sandboxing",
         "permissions#how-permissions-interact-with-sandboxing"),
        ("trust", "Trusting a folder",
         "permissions#project-allow-rules-and-workspace-trust"),
        ("local-trust", "Trust for personal settings",
         "permissions#when-your-local-settings-file-needs-trust"),

        ("modes", "Permission modes", "permission-modes#available-modes"),
        ("start-mode", "Mode of a new session",
         "permission-modes#which-mode-a-session-starts-in"),
        ("switch-mode", "Switch modes",
         "permission-modes#switch-permission-modes"),
        ("mode-acceptEdits", "Accept edits mode",
         "permission-modes#auto-approve-file-edits-with-acceptedits-mode"),
        ("mode-plan", "Plan mode",
         "permission-modes#analyze-before-you-edit-with-plan-mode"),
        ("mode-auto", "Auto mode",
         "permission-modes#eliminate-prompts-with-auto-mode"),
        ("mode-dontAsk", "Don't ask mode",
         "permission-modes#allow-only-pre-approved-tools-with-dontask-mode"),
        ("mode-bypassPermissions", "Bypass mode",
         "permission-modes#skip-all-checks-with-bypasspermissions-mode"),

        ("files", "Settings files",
         "settings#compare-the-scope-of-each-settings-file"),
        ("reload", "When edits take effect",
         "settings#when-edits-take-effect"),
        ("session", "Settings for one session",
         "settings#change-a-setting-for-one-session"),
        ("precedence", "Settings precedence",
         "settings#settings-precedence"),
        ("merge", "Lists merge",
         "settings#lists-merge-instead-of-overriding"),
        ("exceptions", "Exceptions for organizations",
         "settings#exceptions-to-managed-settings-precedence"),
        ("check", "What your organization enforces",
         "settings#check-what-your-organization-enforces"),

        ("managed-only", "Only managed rules",
         "settings-reference#allowmanagedpermissionrulesonly"),
        ("block-reads", "Block reads",
         "settings-reference#permissions-blockreadsoutsideworkingdirectories"),
        ("block-writes", "Block writes",
         "settings-reference#permissions-blockwritesoutsideworkingdirectories"
         ),
        ("open-folder", "Let one folder through",
         "settings-reference#let-one-directory-through-the-read-or-write-block"
         ),
        ("default-mode", "defaultMode",
         "settings-reference#permissions-defaultmode"),
        ("no-bypass", "Block Bypass mode",
         "settings-reference#permissions-disablebypasspermissionsmode"),
        ("no-auto", "Block Auto mode", "settings-reference#disableautomode"),

        ("developer", "What a developer can change",
         "managed-settings#what-a-developer-can-change"),
        ("claude-folder", "The .claude folder",
         "claude-directory#explore-the-directory"),
        ("sandbox", "What the sandbox covers",
         "sandboxing#commands-that-bash-sandboxing-covers"),
    )
}


def parse_line(line):
    """Split a line of a topic into its text and its markup."""

    extra = re.fullmatch(r"\[(diagram|video): ([\w-]+)\]", line)

    if extra:
        kind, name = extra.groups()
        return Line("", False, name if kind == "diagram" else None,
                    name if kind == "video" else None, [])

    return Line(
        re.sub(r"\s*\[\[[^]]+\]\]", "", line).removeprefix("# "),
        line.startswith("# "), None, None,
        re.findall(r"\[\[([^]]+)\]\]", line)
    )


def mode_text(name, mode):
    source = "modes" if name == "default" else f"mode-{name}"
    return f"# {mode.name}\n{mode.text} [[{source}]]"


TOPICS = (
    Topic("Getting started", """
# Change what Claude can do with a file or folder
1. In File explorer, check the boxes of the files, folders or drives.
2. Choose what applies to "Read files" and "Edit files".
3. Click "Review and apply permissions" and check each line.
4. Save. Start a new Claude session if the change does not show.

Claude Code picks up most changes while it runs. [[reload]]

# One file, or something that is not listed
With a project open, your user folder and drives are at the bottom of the list, under "Outside this project". You can check places there and in the project together. The rules apply only while Claude works in this project. In the Shared scope, other people get them too, although their folders may be elsewhere.
"Choose files..." picks single files. "Add path..." takes a typed path, even for a drive that is not connected. Its "Browse..." button lets you check several files and folders at once. All of these add the paths under "Added paths" and check them. Entries last until you close the app; rules you save from them are permanent.

# See where you are working
The large text at the top right names the open project and whose settings you are changing. Choose another scope next to "Settings scope".

# See what applies now
The colors in the list show it at a glance. Select a row to see which rule decides. The Current permissions tab lists every rule in the open settings file. You can search it, sort it and remove rules there.

Group by puts the rules in groups by drive, permission or access. The lists next to it show only some rules. Show links and junctions lists links below the rule that covers them, and says whether the real place is covered too. Double-click the line between two column headings to fit the column to its text.

# Include subfolders and future files
When checked, a rule covers everything in the folder at every depth, including files added later. When unchecked, each file directly inside the folder gets its own rule, and files added later are not covered.

# Undo
[video: mistake]
Before each save, the app keeps a copy of the settings file. The last 10 copies are in .claude/permission-manager-backups in your user folder.
"""),

    Topic("What the words mean", """
This app uses plain words for what the settings files say.

# Permissions
Read files: open, list and search files. The settings file calls this "Read". [[paths]]
Edit files: change and create files with Claude's file tools. The settings file calls this "Edit". [[paths]]
Run commands: run programs in a shell. Other tools appear under their own name.

# Access
Allowed: Claude does it without asking. The settings file calls this "allow". [[rules]]
Asks first: Claude asks you each time. The settings file calls this "ask". [[rules]]
Blocked: Claude cannot do it. The settings file calls this "deny". [[rules]]
Default: this settings file has no rule, so other rules or the permission mode decide. [[modes]]
Project only: a general setting keeps Claude's file tools inside the project, apart from files Claude needs. [[block-reads]] [[block-writes]]
Same as project: Claude can use a folder outside the project as if it were part of it. [[directories]]

# Choices
No change: keeps the rules as they are.
Default: removes this file's own rule for exactly this item.
Allow, Ask first, Block: adds a rule.
"""),

    Topic("Colors in the file tree", """
[video: colors]
The tree shows what your saved rules do, before you click anything. It combines global, shared and personal settings.
Red: blocked. Amber: asks first. Green: allowed. Without a color, no rule covers the whole item, so the permission mode decides. [[rules]] [[modes]]

# The words beside a name
Edits blocked: Claude may still read it.
Read allowed: only reading is allowed by a rule.
Allowed, mixed: something inside has a stronger rule.
Rules inside: no rule for the whole folder, but some for parts of it.
Project only: allowed, but a general setting blocks it unless Claude works in that folder. [[block-reads]] [[block-writes]]

# Good to know
If reading and editing differ, the color shows the stronger rule.
Rules for names that could be anywhere, such as every .env file, color those files but not the folders around them.
The colors show saved settings. Changes you are still choosing are not included.
"""),

    Topic("Which settings file wins", """
The same setting can be in several places. What happens then depends on the kind of setting.

# One value: the highest place wins
Some settings have a single value, such as the permission mode for new sessions. If several places set it, Claude Code uses the highest of these places. [[precedence]]
[diagram: places]
The order comes from the docs. The reasons are our explanation.

Example: your global settings say Manual, and the shared settings of a project say Plan. New terminal sessions in that project start in Plan. To start in Manual there, choose it in your personal settings for that project. [[start-mode]]
Conversations that the VS Code extension starts do not read the mode from project files. [[default-mode]]

# Rules: all places count together
Rules that block, ask or allow are lists. Claude Code combines the lists from all places, so no file replaces another. [[merge]]
Then it checks them in this order, and the first match decides. How specific a rule is does not matter. [[rules]]
[diagram: rules]

# What can be overridden
A rule that allows: by a rule that asks first or blocks, in any place. [[rules]]
A rule that asks first: by a rule that blocks, in any place. [[rules]]
A single value: by any higher place in the first diagram, or for one session when you start Claude. [[session]]
The permission mode: by you, during a session, even if your organization chose the mode for new sessions. It can block a mode completely. [[developer]]

# What cannot be overridden
A rule that blocks. No rule in any place can make an exception. It applies in every permission mode, also in Bypass. To lift it, remove it from the file it is in. [[rules]] [[modes]]
One exception: in some setups, a mod (an add-on for Claude Code that you install) can approve calls that a rule blocks. [[hooks]]
Blocking files outside the project. Once any place turns this on, no other place can turn it off. [[block-reads]] [[block-writes]]
What your organization sets. Nothing in your own files changes it. For a few settings, a stricter value of yours still counts. [[precedence]] [[exceptions]]
An organization can also decide that only its own rules count. [[managed-only]]

# What has no effect in a project
Auto and Bypass as the mode for new sessions do not work in shared or personal settings. Set them in global settings. [[default-mode]]
Shared rules that allow something wait until you trust the folder in Claude Code. Rules that block or ask first apply right away. [[trust]]

# What this app can see
The app reads global, shared and personal settings. It cannot see what an organization or a single session adds.
In Claude Code, /permissions lists all rules and the file each one comes from. [[rules]]
/status shows whether your organization enforces settings. [[check]]
"""),

    Topic("Which rule wins", """
# Block, then ask, then allow
[video: ignored-allow]
If several rules match, a rule that blocks always wins. Next comes a rule that asks first, and last a rule that allows. How specific a rule is does not matter. [[rules]]

Example: if C:\\ is blocked, a rule that allows C:\\Projects does nothing. Block smaller folders instead.

# All settings files count
Global, shared and personal rules are combined. A personal rule that allows something cannot undo a global or shared rule that blocks it. [[merge]] [[rules]]
The topic "Which settings file wins" explains this with diagrams.

# Reading and editing
[video: look-dont-touch]
Blocking "Read files" also blocks editing the same place, except for Jupyter notebooks. To protect those too, also block "Edit files". [[paths]]
Blocking "Edit files" does not block reading.

# Help with conflicts
When you save, the app lists rules that would have no effect, and what overrides them. It checks global, shared and personal settings, but not rules set by an organization or for one session.
"""),

    Topic("Links and junctions", """
A link or junction shows a folder or file in a second place. Claude Code checks both the path it was asked for and the real place. [[links]]

# What happens
A link into a blocked folder stays blocked, even from a folder that is allowed. [[links]]
A rule that allows something has to cover the link and the real place. Otherwise it does not count there. [[links]]
A link that leads out of a blocked folder is the gap. Through the link it is blocked, but the real folder is not, unless a rule blocks it too.
On Windows, block the real folder and not a link to it. On macOS and Linux, Claude Code applies a block on a linked folder to the real one too. [[links]]

# What the app does
Before saving, it looks for links in the folders you block or allow. If something stays open, it shows you once and offers to cover the real place too. Permissions > Check links and junctions... checks all your saved rules.
It reads names only, for a few seconds. In very large folders it may not see everything, and says so.
For a single blocked file, it also says if the file has a second name elsewhere (a hard link).

# What rules cannot stop
A program that Claude runs opens files by itself. Rules for reading and editing do not cover that. Use the sandbox if you need it. [[sandbox-rules]]
"""),

    Topic("Common patterns", """
Permissions > Common patterns... has ready-made rules for common wishes. You see every rule before it is saved. They go into the settings you have open: choose This PC first for all projects.

# Let agents ask you for access
Lets Claude open the window of the project-permissions skill, and read the permission settings of your projects. Claude cannot answer in that window for you.
You may have seen advice to allow editing **/settings.local.json for this. That has no effect: Claude Code protects .claude folders, and checks that before your rules. [[protected]] The skill does not need it, because its own script saves what you allowed.

# Work freely in the project folder
Lets Claude read and change everything in the project it works in. It is also a checkbox in Settings > General Claude settings. Blocks still win, and Claude Code still asks for its own settings and for git's files. [[protected]]
"""),

    Topic("How rules are written", """
The app writes these for you. This helps you read "Rule as written".

# Paths
Read(//c/Photos/**): an absolute path, here C:\\Photos and everything in it.
Read(~/Documents/**): a path in your user folder.
Read(/src/**): a path in the project. In global settings it starts at the .claude folder instead.
Read(.env): any file with this name, in the current folder or below it. [[paths]]

# Wildcards
* matches any part of one name, such as *.pdf.
** matches folders at every depth.
? matches one character.
A name may contain !, but a rule must not start with it. For a name such as !old directly in the project, the app writes ?old.
"Add path..." accepts these too. While you type, it says in words what the path covers, suggests a correction if something is wrong, and lists files it applies to right now. For example, C:\\Work\\*\\notes.txt covers notes.txt in folders one level below Work, and C:\\Work\\**\\notes.txt covers it at any depth.
A folder that ends in /* covers its subfolders too, just like /**. [[paths]]

# Without a path
"Read" or "Edit" alone covers all files. [[syntax]]

# Commands
Permissions > Commands... lists the rules for commands and adds new ones. Bash(npm test) covers exactly that command. Bash(git push *) covers it with anything after it. [[wildcards]]
"""),

    Topic("Settings files", """
[video: who-is-it-for]

# Global
.claude/settings.json in your user folder, or in the folder that CLAUDE_CONFIG_DIR names. It applies to all your projects. [[files]]

# Shared
.claude/settings.json in the project. It is meant for everyone who works on the project. [[files]]
Its rules that allow something apply only after you trust the folder in Claude Code. [[trust]]

# Personal
.claude/settings.local.json in the project. It is meant for you alone, on this computer. [[files]]
If the file is part of the git repository, its rules that allow something also wait until you trust the folder. [[local-trust]]

# Find the file
"Open settings folder" shows the file for the scope you chose. "View settings JSON" shows its contents.

# When changes apply
Claude Code picks up most changes while it runs. After you lift a block on reading files outside the project, restart each session. [[reload]]
The same applies after you lift the block on editing. [[block-writes]]

# Check whether Claude uses your changes
The line below the app's name compares the last change to your settings files with the time Claude started. It covers every file that applies here: global, shared and personal. Claude Code does not tell other programs which settings it has loaded, so this is the best available sign.
Settings applied: Claude started after the last change.
Probably applied: Claude started before the last change. It normally picks up changes by itself, and a full restart makes sure.
Restart needed: running sessions keep the old settings for part of the change.

After saving, the app reminds you and can restart the Claude app for you. Quit Claude in a terminal yourself. Turn the reminder off or on with Settings > Remind me to restart Claude.
Applies when Claude starts: Claude is not running.
It finds programs named "claude", and the one that has been running longest decides. Changes made outside this app count too, but only for your own saves does the app know that a restart is needed.
"""),

    Topic("Permission modes", "\n[video: no-rule]\n"
          "The permission mode decides what happens when no rule applies. "
          "Rules that block something apply in every mode. "
          "[[modes]]\n\n" + "\n\n".join(
              mode_text(name, mode) for name, mode in MODES.items()
          ) + "\n\n# Choose the mode for new sessions\nUse Settings > General "
          "Claude settings.\nAuto and Bypass do not work in shared or "
          "personal settings, so set them in global settings. "
          "[[default-mode]]\nDuring a session in a terminal, Shift+Tab "
          "switches the mode. [[switch-mode]]\n"),

    Topic("General Claude settings", """
Settings > General Claude settings changes options that are not tied to one file or folder. You see each change before it is saved.

# Block reading or editing outside the project
Keeps Claude's file tools inside the project, whatever the other rules allow. Claude can still use the files it needs, such as your skills. [[block-reads]] [[block-writes]]

# Additional folders
Lets Claude use folders outside the project like the project itself. [[directories]]
While the blocks above are on, only this opens another folder; a rule that allows it does not. For that, list the folder in global settings. [[open-folder]]

# Permission mode for new sessions
See the Permission modes topic.

# Block the Bypass or Auto mode
Makes sure that no session skips the checks or lets a second model approve actions for you. [[no-bypass]] [[no-auto]]

# Sandbox
Limits what Bash commands can reach. It does not work directly on Windows. [[sandbox]]
"""),

    Topic("Claude's own files", """
[video: locked-out]
Claude reads skills, memory, plans and saved results from the .claude folder in your user folder. [[claude-folder]]
Blocking the whole drive or your user folder stops them from working. A rule that allows them cannot make an exception. [[rules]]

# What to do instead
Permissions > Apply recommended Claude access replaces such rules in the global settings with one setting. Your login, account details and SSH keys stay blocked by name.
The setting keeps file reads inside the project, except for files Claude needs. [[block-reads]]

You can remove the setting later in the Current permissions tab.
"""),

    Topic("What rules do not cover", """
[video: programs]

# Shell commands
Rules for files cover Claude's file tools and file commands that Claude Code recognizes, such as cat. A script or program that Claude runs can still open a blocked file. [[paths]]
To limit commands as well, use the sandbox. [[sandbox-rules]]

# Private Windows records
Windows lets your programs read most event logs, and that includes the commands Claude runs. Blocking the folder with the logs does not change this.
Permissions > Ask before private Windows records adds global rules, so that Claude asks before it runs commands that show event logs, crash dumps or reliability history. Rules that ask also work in Auto mode. [[mode-auto]]
It also tells the model that checks actions in Auto mode to stop other ways to read them. [[auto-rules]]
Rules match a command as it is written, so a script or an unusual command can still get past them. [[bash-limits]]

# Other tools
Connected tools (MCP servers) can reach files in their own way. [[mcp]]

# Rules this app does not show
An organization or a single session can add more rules. [[precedence]]

Do not rely on rules alone to protect secrets from programs you let Claude run.
"""),

    Topic("Import and export", """
File > Import project permissions adds suggested rules for one project from a JSON file. The project-permissions skill can make such a file: ask Claude to suggest permissions for a project folder.

You can also ask it to look at the rules you have. For example: "This is our project folder. I feel like our permissions are too permissive, but I'm not sure. What are the best practices for this type of project?"

# What happens
1. If no project is open, you choose its folder.
2. You choose the JSON file.
3. You review every line, with the reason for it. Uncheck what you do not want.
4. You save.

# Limits
A file can only cover the project's own files, additional folders, and what to ask about or block. It cannot allow commands, and it never loosens a rule you already have.

The rules go into the settings scope that is open: Personal for you alone, or Shared for everyone on the project. [[files]]

# Tell Claude what you changed
File > Export permissions summary saves the global, shared and personal permissions of the open project, together with the older ones. Give the file to Claude in that project, for example: "My permissions changed. Use the project-permissions skill with this file." Claude then finds out which folders it can no longer use and what probably replaces them, and tells you what is unclear.
Export to the same file each time. The new summary then compares with the last one. Text that looks like a password is hidden, but folder names are not.

# Commands you want to allow
In Claude Code, choose "Yes, and don't ask again" when it asks to run a command. It then saves a rule for that command. [[system]]
"""),
)
