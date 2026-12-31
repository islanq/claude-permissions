"""The help window and the general settings window."""

import os
import tkinter as tk
import webbrowser

from datetime import datetime
from tkinter import filedialog, messagebox, ttk

import claude_theme

from claude_diagrams import DIAGRAMS
from claude_help import SOURCES, TOPICS, VIDEOS, parse_line
from claude_patterns import PatternError, read_path
from claude_recipes import RECIPES, project_rules
from claude_rules import (
    MODE, RECORDS, absolute_location, additional_directories, apply_changes,
    change_setting, directory_key, general_settings
)
from claude_running import NEEDS_RESTART, is_desktop
from claude_settings import DIRECTORY_DOCS, MODE_DOCS, MODES, OPTIONS
from claude_theme import UI_FONT, ScrolledText, primary_button
from claude_views import count_of, doc_link, make_modal, shorten


# Fits the help window at its smallest.
DIAGRAM_WIDTH = 540


class HelpView(ttk.Frame):
    """Help topics on the left and the chosen one on the right."""

    def __init__(self, parent):
        super().__init__(parent)

        self.topics = ttk.Treeview(
            self, show="tree", selectmode="browse", height=len(TOPICS)
        )
        self.topics.column("#0", width=230, stretch=False)
        self.topics.pack(side="left", fill="y", padx=(0, 10))

        for topic in TOPICS:
            self.topics.insert("", "end", iid=topic.title, text=topic.title)

        ttk.Label(
            self, style="Muted.TLabel", wraplength=580, text="Links open the "
            "official Claude Code docs behind a statement. Text without one "
            "is about this app, or our advice. Videos open in your browser, "
            "which may download them first."
        ).pack(side="bottom", anchor="w", pady=(8, 0))

        self.palette = claude_theme.LIGHT
        self.text = ScrolledText(
            self, font=(UI_FONT, 10), wrap="word", padx=18, pady=12,
            state="disabled"
        )
        self.text.tag_configure(
            "heading", font=(UI_FONT, 11, "bold"), spacing1=6, spacing3=3
        )
        self.text.pack(fill="both", expand=True)

        # Links and diagrams keep their distance from the text around them.
        self.text.tag_configure("diagram", spacing1=8, spacing3=10)
        self.text.configure(spacing3=4)

        self.topics.bind("<<TreeviewSelect>>", self.show_selected)
        self.show(TOPICS[0].title)

    def recolor(self, palette):
        """Remember the colors for diagrams that are drawn later."""

        self.palette = palette

    def show(self, title):
        self.topics.selection_set(title)
        self.topics.focus(title)
        self.display(next(t for t in TOPICS if t.title == title))

    def show_selected(self, event):
        for title in self.topics.selection():
            self.show_if_new(title)

    def show_if_new(self, title):
        if title != self.shown:
            self.display(next(t for t in TOPICS if t.title == title))

    def display(self, topic):
        self.shown = topic.title
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")

        for line in map(parse_line, topic.text.strip().splitlines()):
            if line.diagram:
                self.embed(DIAGRAMS[line.diagram](
                    self.text, self.palette, DIAGRAM_WIDTH
                ))
                self.text.tag_add("diagram", "end-1c linestart", "end-1c")
            elif line.video:
                video = VIDEOS[line.video]
                self.embed(doc_link(
                    self.text, f"\u25b6 Watch: {video.title} "
                    f"({video.length})", video.url, style="Page.Link.TButton"
                ))
            else:
                self.text.insert(
                    "end", line.text, ("heading",) if line.heading else ()
                )

            for key in line.sources:
                self.text.insert("end", "  ")
                self.embed(doc_link(
                    self.text, *SOURCES[key], style="Page.Link.TButton"
                ))

            self.text.insert("end", "\n")

        self.text.configure(state="disabled")

    def embed(self, widget):
        """Add a widget to the text, without stopping the mouse wheel."""

        self.text.window_create("end", window=widget, align="bottom")

        for event in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            widget.bind(event, self.scroll)

    def scroll(self, event):
        up = event.delta > 0 or event.num == 4
        self.text.yview_scroll(-3 if up else 3, "units")
        return "break"


class HelpWindow(tk.Toplevel):

    def __init__(self, parent, title):
        super().__init__(parent)

        self.title("Help")
        self.geometry("960x680")
        self.minsize(880, 420)
        self.transient(parent)

        self.view = HelpView(self)
        self.view.pack(fill="both", expand=True, padx=12, pady=12)

        if title:
            self.view.show(title)

        self.bind("<Escape>", self.close)

    def close(self, event=None):
        self.destroy()
        return "break"


class RestartDialog(tk.Toplevel):
    """Says that Claude started before the last save, and offers a restart."""

    def __init__(
        self, parent, result, programs, can_restart, on_restart, on_remind
    ):
        """programs are those that started before the save."""

        super().__init__(parent)

        self.on_restart = on_restart
        self.on_remind = on_remind
        self.remind = tk.BooleanVar(self, True)
        self.restart = None

        needed = result == NEEDS_RESTART
        apps = [program for program in programs if is_desktop(program)]

        self.title("Restart Claude")
        self.resizable(False, False)
        self.transient(parent)

        body = ttk.Frame(self, padding=18)
        body.pack(fill="both", expand=True)

        ttk.Label(
            body, style="Heading.TLabel",
            text="Saved, but Claude needs a restart" if needed
            else "Saved. Restart Claude to be sure"
        ).pack(anchor="w")

        self.message = ttk.Label(
            body, wraplength=500,
            text="Sessions that are already running keep using the old "
                 "settings for part of this change." if needed else
                 "Claude Code normally picks up this kind of change by "
                 "itself. A full restart makes sure that every session uses "
                 "it."
        )
        self.message.pack(anchor="w", pady=(6, 0))
        doc_link(body, *SOURCES["reload"]).pack(anchor="w", pady=(2, 10))

        self.programs = ttk.Label(body, text="\n".join(
            f"{'Claude app' if program in apps else 'Claude in a terminal'}: "
            f"running since {start_text(program.started)}"
            for program in programs
        ))
        self.programs.pack(anchor="w")

        ttk.Label(
            body, text=self.advice(apps, programs, can_restart),
            style="Muted.TLabel", wraplength=500
        ).pack(anchor="w", pady=(6, 12))

        ttk.Checkbutton(
            body, text="Remind me after saving", variable=self.remind
        ).pack(anchor="w")

        buttons = ttk.Frame(body)
        buttons.pack(fill="x", pady=(14, 0))

        if apps and can_restart:
            self.restart = primary_button(
                buttons, text="Restart Claude app", command=self.accept
            )
            self.restart.pack(side="right")

        ttk.Button(
            buttons, text="Later" if self.restart else "Close",
            command=self.close
        ).pack(side="right", padx=8 if self.restart else 0)

        self.protocol("WM_DELETE_WINDOW", self.close)
        self.bind("<Escape>", lambda event: self.close())
        make_modal(self)
        self.focus_set()

    @staticmethod
    def advice(apps, programs, can_restart):
        lines = []

        if apps and can_restart:
            lines.append(
                "Restarting the app stops everything that Claude is doing in "
                "it. Let important work finish first."
            )
        elif apps:
            lines.append(
                "To restart the app, quit it from its icon next to the clock "
                "and open it again. Closing only the window is not enough."
            )

        if len(apps) < len(programs):
            lines.append(
                "In a terminal, type /exit and start Claude again."
            )

        return "\n".join(lines)

    def accept(self):
        self.close()
        self.on_restart()

    def close(self):
        if not self.remind.get():
            self.on_remind("Off")

        self.destroy()


def start_text(started):
    """Write a start time, with the day unless it is today."""

    time = datetime.fromtimestamp(started)
    today = time.date() == datetime.now().date()
    return time.strftime("%H:%M" if today else "%Y-%m-%d %H:%M")


def short_time(moment):
    """Write a time for a narrow place: 14:02, Mon 14:02 or 3 Dec."""

    time = datetime.fromtimestamp(moment)
    days = (datetime.now().date() - time.date()).days

    if days == 0:
        return time.strftime("%H:%M")
    if 0 < days < 7:
        return time.strftime("%a %H:%M")

    return f"{time.day} {time.strftime('%b' if days < 300 else '%b %Y')}"


class GeneralSettingsDialog(tk.Toplevel):
    """Changes Claude Code settings that are not tied to a file or folder."""

    def __init__(self, parent, data, label, path, on_review, on_help):
        super().__init__(parent)

        self.data = data
        self.on_review = on_review

        # This window does not offer the protection of records, so leave it.
        self.current = {
            name: value for name, value in general_settings(data).items()
            if name != RECORDS
        }
        self.directories = additional_directories(data)

        self.title("General Claude settings")
        self.resizable(False, False)
        self.transient(parent)

        body = ttk.Frame(self, padding=16)
        body.pack(fill="both", expand=True)

        ttk.Label(
            body, text=f"General Claude settings ({label})",
            style="Heading.TLabel"
        ).pack(anchor="w")
        ttk.Label(
            body, text=str(path), style="Accent.TLabel", wraplength=760
        ).pack(anchor="w", pady=(2, 8))

        self.create_project_files(body, everywhere=label == "Global")
        self.create_switches(body)
        self.create_mode(body, everywhere=label == "Global")
        self.create_directories(body, label)
        self.create_buttons(body, on_help)

        self.bind("<Escape>", lambda event: self.destroy())
        make_modal(self)
        self.focus_set()

    def create_project_files(self, body, everywhere):
        """Offer rules that open the whole project folder."""

        self.project_rules = project_rules(everywhere)
        allowed = self.data.get("permissions", {}).get("allow", [])
        self.had_project_files = self.project_rules[-1] in allowed
        self.project_files = tk.BooleanVar(self, self.had_project_files)

        row = ttk.Frame(body)
        row.pack(fill="x", pady=(4, 0))
        ttk.Checkbutton(
            row, text="Let Claude read and change every file in the project",
            variable=self.project_files
        ).pack(side="left")
        doc_link(row, "Learn more", SOURCES["paths"][1]).pack(side="right")
        ttk.Label(
            body, style="Muted.TLabel", wraplength=730,
            text=("In each project that Claude works in, " if everywhere
                  else "In this project, ")
            + "without asking. Claude Code still asks before it changes its "
              "own settings or git's files, and blocks still win."
        ).pack(anchor="w", padx=(22, 0))

    def create_switches(self, body):
        self.switches = {}

        for option in OPTIONS:
            self.switches[option.name] = variable = tk.BooleanVar(
                self, option.name in self.current
            )
            row = ttk.Frame(body)
            row.pack(fill="x", pady=(4, 0))

            box = ttk.Checkbutton(row, text=option.title, variable=variable)
            box.pack(side="left")

            # It would look protected without being so. A saved one can
            # still be turned off.
            if (
                option.name == "sandbox.enabled" and os.name == "nt"
                and not variable.get()
            ):
                box.state(["disabled"])

            doc_link(row, "Learn more", option.doc).pack(side="right")

            ttk.Label(
                body, text=option.text, style="Muted.TLabel", wraplength=730
            ).pack(anchor="w", padx=(22, 0))

    def create_mode(self, body, everywhere):
        current = self.current.get(MODE)

        # The label of each mode that can be chosen. None is no setting.
        self.mode_labels = {None: "Default"} | {
            name: mode.name for name, mode in MODES.items()
            if name == current or (
                name != "bypassPermissions"
                and (everywhere or not mode.global_only)
            )
        }

        if current and current not in self.mode_labels:
            self.mode_labels[current] = current

        self.mode = tk.StringVar(self, self.mode_labels[current])
        self.mode_text = tk.StringVar(self)

        row = ttk.Frame(body)
        row.pack(fill="x", pady=(12, 0))
        ttk.Label(row, text="Permission mode for new sessions").pack(
            side="left"
        )
        ttk.Combobox(
            row, textvariable=self.mode, state="readonly", width=16,
            values=tuple(self.mode_labels.values())
        ).pack(side="left", padx=10)
        doc_link(row, "Learn more", MODE_DOCS).pack(side="right")

        ttk.Label(
            body, textvariable=self.mode_text, style="Muted.TLabel",
            wraplength=730
        ).pack(anchor="w", padx=(22, 0), pady=(2, 0))

        self.mode.trace_add("write", self.explain_mode)
        self.explain_mode()

    def chosen_mode(self):
        return next(
            name for name, label in self.mode_labels.items()
            if label == self.mode.get()
        )

    def explain_mode(self, *args):
        mode = self.chosen_mode()
        self.mode_text.set(
            MODES[mode].text if mode in MODES
            else "Other settings files, or Claude Code itself, decide."
        )

    def create_directories(self, body, label):
        row = ttk.Frame(body)
        row.pack(fill="x", pady=(12, 0))
        ttk.Label(
            row, text="Additional folders that Claude can use like the project"
        ).pack(side="left")
        doc_link(row, "Learn more", DIRECTORY_DOCS).pack(side="right")

        note = (
            "Needed to reach other folders while the blocks above are on."
        )

        if label != "Global":
            note += (
                " For the blocks, folders in project settings may not count. "
                "Add them to the global settings instead."
            )

        ttk.Label(
            body, text=note, style="Muted.TLabel", wraplength=730
        ).pack(anchor="w", padx=(22, 0), pady=(2, 4))

        frame = ttk.Frame(body)
        frame.pack(fill="x", padx=(22, 0))

        buttons = ttk.Frame(frame)
        buttons.pack(side="right", fill="y", padx=(8, 0))
        ttk.Button(
            buttons, text="Add folder...", command=self.choose_directory
        ).pack(fill="x")
        ttk.Button(
            buttons, text="Remove", command=self.remove_selected
        ).pack(fill="x", pady=4)

        scroll = ttk.Scrollbar(frame)
        self.folder_list = ttk.Treeview(
            frame, show="tree", height=3, yscrollcommand=scroll.set
        )
        scroll.configure(command=self.folder_list.yview)
        scroll.pack(side="right", fill="y")
        self.folder_list.pack(fill="x", expand=True)
        self.show_directories()

    def create_buttons(self, body, on_help):
        bar = ttk.Frame(body)
        bar.pack(fill="x", pady=(14, 0))

        ttk.Button(bar, text="Help", command=on_help).pack(side="left")
        primary_button(
            bar, text="Review changes...", command=self.review
        ).pack(side="right")
        ttk.Button(
            bar, text="Cancel", command=self.destroy
        ).pack(side="right", padx=8)

    def show_directories(self):
        self.folder_list.delete(*self.folder_list.get_children())

        for index, folder in enumerate(self.directories):
            self.folder_list.insert("", "end", iid=str(index), text=folder)

    def choose_directory(self):
        folder = filedialog.askdirectory(
            parent=self, title="Choose a folder Claude can use"
        )

        if folder:
            self.add_directory(os.path.normpath(folder))

    def add_directory(self, folder):
        if folder not in self.directories:
            self.directories.append(folder)
            self.show_directories()

    def remove_selected(self):
        self.remove_directories([
            self.directories[int(item)]
            for item in self.folder_list.selection()
        ])

    def remove_directories(self, folders):
        self.directories = [
            folder for folder in self.directories if folder not in folders
        ]
        self.show_directories()

    def result(self):
        """Return the settings with only the changed choices applied."""

        wanted = {
            name: True for name, variable in self.switches.items()
            if variable.get()
        } | {directory_key(folder): True for folder in self.directories}

        if self.chosen_mode():
            wanted[MODE] = self.chosen_mode()

        updated = self.data

        if self.project_files.get() != self.had_project_files:
            action = "allow" if self.project_files.get() else "default"
            updated = apply_changes(
                updated, [(action, rule) for rule in self.project_rules]
            )

        for name in dict.fromkeys((*self.current, *wanted)):
            if self.current.get(name) != wanted.get(name):
                updated = change_setting(updated, name, wanted.get(name))

        return updated

    def review(self):
        updated = self.result()

        if updated == self.data:
            messagebox.showinfo(
                "No changes", "Change a setting first.", parent=self
            )
            return

        self.destroy()
        self.on_review(updated)


class RecipesDialog(tk.Toplevel):
    """Offers rules for common wishes, which the user can then review."""

    def __init__(self, parent, label, path, home, project, broker,
                 on_review):
        """broker is the path of the skill's script, or None without it."""

        super().__init__(parent)

        self.home = home
        self.project = project
        self.everywhere = label == "Global"
        self.broker = broker
        self.on_review = on_review
        self.recipe = RECIPES[0]
        self.changes = []

        self.folder = tk.StringVar(self)
        self.level = tk.IntVar(self, 0)
        self.text = tk.StringVar(self)
        self.care = tk.StringVar(self)
        self.error = tk.StringVar(self)
        self.preview = tk.StringVar(self)

        self.title("Common patterns")
        self.resizable(False, False)
        self.transient(parent)

        body = ttk.Frame(self, padding=16)
        body.pack(fill="both", expand=True)

        ttk.Label(
            body, text=f"Common patterns ({label} settings)",
            style="Heading.TLabel"
        ).pack(anchor="w")
        ttk.Label(
            body, text=shorten(str(path), 100), style="Accent.TLabel"
        ).pack(anchor="w", pady=(2, 10))

        bar = ttk.Frame(body)
        bar.pack(side="bottom", fill="x", pady=(14, 0))
        self.review_button = primary_button(
            bar, text="Review changes...", command=self.review
        )
        self.review_button.pack(side="right")
        ttk.Button(
            bar, text="Cancel", command=self.destroy
        ).pack(side="right", padx=8)

        self.names = ttk.Treeview(
            body, show="tree", selectmode="browse", height=len(RECIPES)
        )
        self.names.column("#0", width=230, stretch=False)
        self.names.pack(side="left", anchor="n", padx=(0, 16))

        for index, recipe in enumerate(RECIPES):
            self.names.insert("", "end", iid=str(index), text=recipe.title)

        self.create_details(body)

        self.names.bind("<<TreeviewSelect>>", self.show)
        self.folder.trace_add("write", self.update_preview)
        self.level.trace_add("write", self.update_preview)
        self.choose(RECIPES[0].title)

        self.bind("<Escape>", lambda event: self.destroy())
        make_modal(self)
        self.names.focus_set()
        self.names.focus("0")

    def create_details(self, body):
        # A fixed size, so that the window stays the same for every pattern.
        self.details = ttk.Frame(body, width=560, height=390)
        self.details.pack(side="left", fill="both", expand=True)
        self.details.pack_propagate(False)

        def label(variable, style="TLabel", gap=8):
            made = ttk.Label(
                self.details, textvariable=variable, style=style,
                wraplength=550, justify="left"
            )
            made.pack(anchor="w", pady=(0, gap))
            return made

        label(self.text)
        self.choices = ttk.Frame(self.details)
        self.choices.pack(fill="x")
        self.error_label = label(self.error, "Deny.TLabel")
        self.care_label = label(self.care, "Ask.TLabel")
        ttk.Label(
            self.details, text="Rules that this adds", style="Heading.TLabel"
        ).pack(anchor="w", pady=(4, 2))
        label(self.preview, "Muted.TLabel")

    def choose(self, title):
        index = [recipe.title for recipe in RECIPES].index(title)
        self.names.selection_set(str(index))
        self.show()

    def show(self, event=None):
        self.recipe = RECIPES[int(self.names.selection()[0])]
        self.text.set(self.recipe.text)
        self.care.set(self.recipe.care)

        for child in self.choices.winfo_children():
            child.destroy()

        # An emptied frame would keep its height.
        self.choices.configure(height=1)

        if self.recipe.folder:
            ttk.Label(self.choices, text=self.recipe.folder).pack(anchor="w")
            row = ttk.Frame(self.choices)
            row.pack(fill="x", pady=(2, 8))
            ttk.Button(
                row, text="Browse...", command=self.browse
            ).pack(side="right", padx=(8, 0))
            ttk.Entry(row, textvariable=self.folder).pack(
                side="left", fill="x", expand=True
            )

        for value, text in enumerate(self.recipe.levels):
            ttk.Radiobutton(
                self.choices, text=text, variable=self.level, value=value
            ).pack(anchor="w", pady=(0, 6))

        self.level.set(0)

    def browse(self):
        folder = filedialog.askdirectory(
            parent=self, title=self.recipe.folder
        )

        if folder:
            self.folder.set(os.path.normpath(folder))

    def update_preview(self, *_):
        self.changes = []
        self.error.set("")
        location = None

        try:
            if "ask you" in self.recipe.title and not self.broker:
                raise ValueError(
                    "The project-permissions skill is not installed. Copy "
                    "skills/project-permissions into the skills folder of "
                    "your .claude folder first."
                )

            if self.recipe.folder:
                if self.folder.get().strip():
                    path, _ = read_path(
                        self.folder.get(), True, self.home, self.project
                    )
                    location = absolute_location(path, True).rstrip("/")

                ready = location is not None
            else:
                ready = True

            if ready:
                self.changes = self.recipe.build(
                    location, self.level.get(), self.everywhere, self.broker
                )
        except PatternError as error:
            self.error.set(str(error) + (
                f"\nDid you mean {error.correction}?"
                if error.correction else ""
            ))
        except ValueError as error:
            self.error.set(str(error))

        if self.error.get():
            self.error_label.pack(
                anchor="w", pady=(0, 8), before=self.care_label
            )
        else:
            self.error_label.pack_forget()

        words = {"allow": "Allow", "ask": "Ask first", "deny": "Block"}
        self.preview.set("\n".join(
            f"{words[action]}:  {rule}" for action, rule in self.changes
        ) or ("None yet." if self.error.get() else "Choose a folder first."))
        self.review_button.configure(
            state="normal" if self.changes else "disabled"
        )

    def review(self):
        self.destroy()
        self.on_review(self.changes, self.recipe)


class LinksDialog(tk.Toplevel):
    """Lists links that lead around rules, and offers to cover them."""

    def __init__(self, parent, findings, complete, label, on_fix):
        """label names the open settings file. Only its rules are changed."""

        super().__init__(parent)

        # The ones that leave something open come first.
        self.findings = sorted(findings, key=lambda item: not item.serious)
        self.label = label
        self.on_fix = on_fix
        self.explanation = tk.StringVar(self)

        self.title("Links that lead elsewhere")
        self.geometry("860x480")
        self.minsize(720, 420)
        self.transient(parent)

        body = ttk.Frame(self, padding=16)
        body.pack(fill="both", expand=True)
        serious = sum(item.serious for item in findings)

        ttk.Label(
            body, style="Heading.TLabel",
            text=f"{count_of(serious, 'way')} around your rules" if serious
            else "Nothing is left open by links"
        ).pack(anchor="w")
        ttk.Label(
            body, wraplength=820, justify="left",
            text="Links and junctions show a folder in a second place. Claude "
                 "Code checks both places: blocked wins if either is blocked, "
                 "and allowed needs both. But when a link leads out of a "
                 "blocked folder, the real folder is still open under its own "
                 "path." + ("" if complete else " There was not enough time "
                            "to look everywhere, so there may be more.")
        ).pack(anchor="w", pady=(4, 0))
        doc_link(body, *SOURCES["links"]).pack(anchor="w", pady=(2, 10))

        bar = ttk.Frame(body)
        bar.pack(side="bottom", fill="x", pady=(12, 0))
        self.fix_button = ttk.Button(bar, command=self.fix)
        self.fix_button.pack(side="left")
        ttk.Button(
            bar, text="Close", command=self.destroy
        ).pack(side="right")
        ttk.Label(
            body, textvariable=self.explanation, wraplength=820,
            justify="left"
        ).pack(side="bottom", anchor="w", pady=(10, 0))

        frame = ttk.Frame(body)
        frame.pack(fill="both", expand=True)
        scroll = ttk.Scrollbar(frame)
        self.table = ttk.Treeview(
            frame, columns=("link", "target", "result"), show="headings",
            yscrollcommand=scroll.set
        )
        scroll.configure(command=self.table.yview)
        scroll.pack(side="right", fill="y")
        self.table.pack(fill="both", expand=True)

        for name, title, width in (
            ("link", "Link", 320), ("target", "Real place", 320),
            ("result", "Result", 130)
        ):
            self.table.heading(name, text=title, anchor="w")
            self.table.column(name, width=width)

        for index, item in enumerate(self.findings):
            self.table.insert("", "end", iid=str(index), values=(
                shorten(str(item.link), 52),
                shorten(str(item.target), 52) if item.target else "Unknown",
                "Still open" if item.serious
                else "May still ask" if item.fix else "Stays blocked"
            ))

        self.table.bind("<<TreeviewSelect>>", self.explain)
        self.table.selection_set("0")
        self.explain()

        self.bind("<Escape>", lambda event: self.destroy())
        make_modal(self)
        self.table.focus_set()
        self.table.focus("0")

    def chosen(self):
        return [self.findings[int(item)] for item in self.table.selection()]

    def fixes(self):
        return list(dict.fromkeys(
            item.fix for item in self.chosen()
            if item.fix and item.label == self.label
        ))

    def explain(self, event=None):
        lines = []

        for item in self.chosen()[:1]:
            lines.append(
                f"{item.link}" + (f"\nleads to {item.target}"
                                  if item.target else "")
            )
            lines.append(item.text)

            if item.label != self.label:
                lines.append(
                    f"The rule is in the {item.label} settings. Switch to "
                    "that scope to change it."
                )

        self.explanation.set("\n".join(lines))
        fixes = self.fixes()
        words = {"deny": "Also block", "ask": "Also ask first for",
                 "allow": "Also allow"}
        actions = {action for action, _ in fixes}
        self.fix_button.configure(text=(
            f"{words[actions.pop()]} the real place" if len(actions) == 1
            else "Also cover the real places" if fixes
            else "Cover the real place"
        ))
        self.fix_button.state(["!disabled" if fixes else "disabled"])

    def fix(self):
        fixes = self.fixes()
        self.destroy()
        self.on_fix(fixes)
