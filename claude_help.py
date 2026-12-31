"""Help texts, with links to the official Claude Code documentation."""

from collections import namedtuple

from claude_settings import DIRECTORY_DOCS, DOCS, MODES


# "text" has a heading on each line that starts with "# ".
Topic = namedtuple("Topic", "title text links")

PERMISSION_DOCS = DOCS + "permissions"
SETTINGS_DOCS = DOCS + "settings"

DOCS_MENU = (
    ("Permissions documentation", PERMISSION_DOCS),
    ("Permission modes documentation", DOCS + "permission-modes"),
    ("Settings files documentation", SETTINGS_DOCS),
    ("All settings documentation", DOCS + "settings-reference"),
)

TOPICS = (
    Topic("Getting started", """
# Change what Claude can do with a file or folder
1. In File explorer, check the boxes of the files, folders or drives.
2. Choose what applies to "Read files" and "Edit files".
3. Click "Review and apply permissions" and check each line.
4. Save. Start a new Claude session if the change does not show.

# One file, or something that is not listed
"Choose files..." picks single files. "Add path..." takes a typed path, even for a drive that is not connected. Both add the path under "Added paths" and check it. Entries last until you close the app; rules you save from them are permanent.

# See what applies now
Select a row to see its permissions. The Current permissions tab lists every rule in the open settings file. You can search it, sort it and remove rules there.

# Include subfolders and future files
When checked, a rule covers everything in the folder at every depth, including files added later. When unchecked, each file directly inside the folder gets its own rule, and files added later are not covered.

# Undo
Before each save, the app keeps a copy of the settings file. The last 10 copies are in .claude/permission-manager-backups in your user folder.
""", (("How permissions work", PERMISSION_DOCS),)),

    Topic("What the words mean", """
# Permissions
Read files: open, list and search files.
Edit files: change, create and delete files with Claude's file tools.
Run commands: run programs in a shell. Other tools appear under their own name.

# Access
Allowed: Claude does it without asking. The settings file calls this "allow".
Asks first: Claude asks you each time. The settings file calls this "ask".
Blocked: Claude cannot do it. The settings file calls this "deny".
Default: this settings file has no rule, so other rules or the permission mode decide.
Project only: a general setting keeps Claude's file tools inside the project, apart from files Claude needs.
Same as project: Claude can use a folder outside the project as if it were part of it.

# Choices
No change: keeps the rules as they are.
Default: removes this file's own rule for exactly this item.
Allow, Ask first, Block: adds a rule.
""", (("Manage permissions", PERMISSION_DOCS + "#manage-permissions"),)),

    Topic("Which rule wins", """
# Block, then ask, then allow
If several rules match, a blocking rule always wins. Next comes a rule that asks first, and last a rule that allows. The order in the file does not matter, and neither does how specific a rule is.

Example: if C:\\ is blocked, a rule that allows C:\\Projects does nothing. Block smaller folders instead.

# All settings files count
Global, shared and personal rules are combined. A personal rule that allows something cannot undo a global or shared rule that blocks it.

# Reading and editing
Blocking "Read files" also blocks editing the same place. Blocking "Edit files" does not block reading.

# Help with conflicts
When you save, the app lists rules that would have no effect, and what overrides them. It checks global, shared and personal settings, but not rules set by an organization or for one session.
""", (
        ("Manage permissions", PERMISSION_DOCS + "#manage-permissions"),
        ("Settings precedence", SETTINGS_DOCS + "#settings-precedence"),
    )),

    Topic("How rules are written", """
The app writes these for you. This helps you read "Rule as written".

# Paths
Read(//c/Photos/**): an absolute path, here C:\\Photos and everything in it.
Read(~/Documents/**): a path in your user folder.
Read(/src/**): a path in the project. In global settings it starts at the .claude folder instead.
Read(.env): any file with this name, in the current folder or below it.

# Wildcards
* matches any part of one name, such as *.pdf.
** matches folders at every depth.
A folder that ends in /* covers its subfolders too, just like /**.

# Without a path
"Read" or "Edit" alone covers all files.

# Commands
Bash(npm test) covers exactly that command. Bash(git push *) covers it with anything after it.
""", (
        ("Rule syntax", PERMISSION_DOCS + "#permission-rule-syntax"),
        ("Read and Edit rules", PERMISSION_DOCS + "#read-and-edit"),
    )),

    Topic("Settings files", """
# Global
.claude/settings.json in your user folder, or in the folder that CLAUDE_CONFIG_DIR names. It applies to all your projects.

# Shared
.claude/settings.json in the project. It is meant for everyone who works on the project. Its rules that allow something apply only after you trust the folder in Claude Code.

# Personal
.claude/settings.local.json in the project. It is meant for you alone, on this computer.

# Find the file
"Open settings folder" shows the file for the scope you chose. "View settings JSON" shows its contents.

# When changes apply
Claude Code picks up most changes while it runs. After you lift a block on files outside the project, restart each session.
""", (("Settings files", SETTINGS_DOCS),)),

    Topic("Permission modes", "\nThe permission mode decides what happens "
          "when no rule applies. Rules that block something apply in every "
          "mode.\n\n" + "\n\n".join(
              f"# {mode.name}\n{mode.text}" for mode in MODES.values()
          ) + "\n\n# Choose the mode for new sessions\nUse Settings > General "
          "Claude settings. Auto and Bypass work only in global settings. "
          "During a session, Shift+Tab switches the mode.\n",
          (("Permission modes", DOCS + "permission-modes"),)),

    Topic("General Claude settings", """
Settings > General Claude settings changes options that are not tied to one file or folder. You see each change before it is saved.

# Block reading or editing outside the project
Keeps Claude's file tools inside the project, whatever the other rules allow. Claude can still use the files it needs, such as your skills.

# Additional folders
Lets Claude use folders outside the project like the project itself. While the blocks above are on, only this opens another folder; a rule that allows it does not. Folders listed only in shared settings do not count for the blocks.

# Permission mode for new sessions
See the Permission modes topic.

# Block the Bypass or Auto mode
Makes sure that no session skips the checks or lets a second model approve actions for you.

# Sandbox
Limits what Bash commands can reach. It does not work directly on Windows.
""", (
        ("Working directories", PERMISSION_DOCS + "#working-directories"),
        ("Additional folders", DIRECTORY_DOCS),
        ("All settings", DOCS + "settings-reference"),
    )),

    Topic("Claude's own files", """
Claude reads skills, memory, plans and saved results from the .claude folder in your user folder. Blocking the whole drive or your user folder stops them from working, and a rule that allows them cannot make an exception.

# What to do instead
Permissions > Apply recommended Claude access replaces such rules in the global settings with one setting. It keeps file reads inside the project, except for files Claude needs. Your login, account details and SSH keys stay blocked by name.

You can remove the setting later in the Current permissions tab.
""", (("What is in the .claude folder", DOCS + "claude-directory"),)),

    Topic("What rules do not cover", """
# Shell commands
Rules for files cover Claude's file tools and file commands that Claude Code recognizes, such as cat. A script or program that Claude runs can still open a blocked file. To limit commands as well, use the sandbox.

# Other tools
Connected tools (MCP servers) can reach files in their own way.

# Rules this app does not show
An organization or a single session can add more rules.

Do not rely on rules alone to protect secrets from programs you let Claude run.
""", (
        ("Permissions and sandboxing",
         PERMISSION_DOCS + "#how-permissions-interact-with-sandboxing"),
        ("Sandboxing", DOCS + "sandboxing"),
    )),

    Topic("Import project permissions", """
File > Import project permissions adds suggested rules for one project from a JSON file. The project-permissions skill can make such a file: ask Claude to suggest permissions for a project folder.

You can also ask it to look at the rules you have. For example: "This is our project folder. I feel like our permissions are too permissive, but I'm not sure. What are the best practices for this type of project?"

# What happens
1. If no project is open, you choose its folder.
2. You choose the JSON file.
3. You review every line, with the reason for it. Uncheck what you do not want.
4. You save.

# Limits
A file can only cover the project's own files, additional folders, and what to ask about or block. It cannot allow commands, and it never loosens a rule you already have.

The rules go into the settings scope that is open: Personal for you alone, or Shared for everyone on the project.
""", (("Project settings", SETTINGS_DOCS),)),
)
