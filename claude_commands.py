"""The window that lists the commands Claude may run, and adds more."""

import os
import re
import tkinter as tk

from tkinter import ttk

from claude_rules import RULE_TYPES
from claude_settings import ACCESS, CHOICES
from claude_theme import primary_button
from claude_views import count_of, make_modal


SHELLS = ("PowerShell", "Bash") if os.name == "nt" else ("Bash",)

# The same words as for files, without the ones that add no rule.
ACCESS_CHOICES = {
    name: action for name, action in CHOICES.items() if action in RULE_TYPES
}

MEANINGS = {
    "allow": "Claude can run {what} without asking. It runs with your "
             "rights, and rules about files don't limit it.",
    "ask": "Claude asks before it runs {what}.",
    "deny": "Claude cannot run {what}. Another way to write the same "
            "command can still get past this."
}

# Text that joins commands, which Claude Code checks one by one.
JOINED = re.compile(r"&&|\|\||[;|]")


def read_command(text, shell):
    """Return (shell, command) for a command or a whole pasted rule."""

    text = text.strip()
    match = re.fullmatch(r"(Bash|PowerShell)\((.*)\)", text, re.DOTALL)
    return match.groups() if match else (shell, text)


def command_rule(shell, command, more):
    """Return the rule for a command, or raise ValueError.

    more also covers the command with anything after it.
    """

    command = command.strip()

    if not command:
        raise ValueError("Type a command first.")

    if "\n" in command or "\r" in command:
        raise ValueError("Use one line for each command.")

    if more and not command.endswith("*"):
        command += " *"

    return f"{shell}({command})"


def command_of(rule):
    """Return (shell, command). A rule without one covers every command."""

    shell, bracket, command = rule.partition("(")
    return shell, command[:-1] if bracket else "*"


def explain(action, command):
    """Return (what a rule means, whether to take care)."""

    everything = not command.strip("* ")
    what = "every command" if everything else (
        f"“{command[:-1].rstrip()}” with anything after it"
        if command.endswith(" *") else f"exactly “{command}”"
        if "*" not in command else "every command that fits this pattern"
    )
    text = MEANINGS[action].format(what=what)

    if JOINED.search(command):
        text += (" Claude Code checks the parts of a joined command one by "
                 "one, so add each part by itself.")

    return text, action == "allow" and everything


class CommandsDialog(tk.Toplevel):
    """Lists command rules. Changes are collected here, then reviewed."""

    def __init__(self, parent, label, path, permissions, on_review):
        super().__init__(parent)

        self.on_review = on_review
        self.saved = {
            rule: action for action in reversed(RULE_TYPES)
            for rule in permissions.get(action, [])
            if isinstance(rule, str)
            and rule.partition("(")[0] in ("PowerShell", "Bash")
        }

        # {rule: action}, or None for a saved rule that will be removed.
        self.entries = dict(self.saved)

        self.shell = tk.StringVar(self, SHELLS[0])
        self.command = tk.StringVar(self)
        self.access = tk.StringVar(self, "Allow")
        self.more = tk.BooleanVar(self, False)
        self.meaning = tk.StringVar(self)
        self.count = tk.StringVar(self)

        self.title("Commands")
        self.geometry("780x600")
        self.minsize(700, 520)
        self.transient(parent)

        body = ttk.Frame(self, padding=16)
        body.pack(fill="both", expand=True)

        ttk.Label(
            body, text=f"Commands ({label} settings)", style="Heading.TLabel"
        ).pack(anchor="w")
        ttk.Label(
            body, text=path, style="Accent.TLabel", wraplength=740
        ).pack(anchor="w", pady=(2, 12))

        self.create_form(body)
        self.create_buttons(body)
        self.create_table(body)

        for variable in (self.shell, self.command, self.access, self.more):
            variable.trace_add("write", self.update_form)

        self.bind("<Escape>", lambda event: self.destroy())
        self.show_entries()
        self.update_form()
        make_modal(self)
        self.entry.focus_set()

    def create_form(self, body):
        form = ttk.Frame(body)
        form.pack(fill="x")
        form.columnconfigure(1, weight=1)

        def choice(column, title, variable, values, width):
            ttk.Label(form, text=title).grid(row=0, column=column, sticky="w")
            ttk.Combobox(
                form, textvariable=variable, values=values, state="readonly",
                width=width
            ).grid(row=1, column=column, sticky="ew", padx=(0, 8))

        choice(0, "Shell", self.shell, SHELLS, 11)
        choice(2, "Access", self.access, tuple(ACCESS_CHOICES), 10)

        ttk.Label(form, text="Command").grid(row=0, column=1, sticky="w")
        self.entry = ttk.Entry(form, textvariable=self.command)
        self.entry.grid(row=1, column=1, sticky="ew", padx=(0, 8))
        self.entry.bind("<Return>", lambda event: self.add())

        self.add_button = ttk.Button(
            form, text="Add to list", width=17, command=self.add
        )
        self.add_button.grid(row=1, column=3)

        ttk.Checkbutton(
            form, text="Also with anything after it, such as other options",
            variable=self.more
        ).grid(row=2, column=1, columnspan=3, sticky="w", pady=(8, 0))

        # A fixed height, so that the list stays in place while typing.
        space = ttk.Frame(body, height=46)
        space.pack(fill="x", pady=(8, 8))
        space.pack_propagate(False)
        self.meaning_label = ttk.Label(
            space, textvariable=self.meaning, wraplength=740, justify="left"
        )
        self.meaning_label.pack(anchor="nw")

    def create_buttons(self, body):
        bar = ttk.Frame(body)
        bar.pack(side="bottom", fill="x", pady=(14, 0))

        self.remove_button = ttk.Button(
            bar, text="Remove", command=self.remove
        )
        self.remove_button.pack(side="left")
        ttk.Label(
            bar, textvariable=self.count, style="Muted.TLabel"
        ).pack(side="left", padx=12)

        self.review_button = primary_button(
            bar, text="Review changes...", command=self.review
        )
        self.review_button.pack(side="right")
        ttk.Button(
            bar, text="Cancel", command=self.destroy
        ).pack(side="right", padx=8)

    def create_table(self, body):
        frame = ttk.Frame(body)
        frame.pack(fill="both", expand=True)

        self.table = ttk.Treeview(
            frame, columns=("command", "access", "change"),
            selectmode="extended"
        )

        for column, title, width, stretch in (
            ("#0", "Shell", 130, False), ("command", "Command", 380, True),
            ("access", "Access", 110, False), ("change", "Change", 90, False)
        ):
            self.table.heading(column, text=title, anchor="w")
            self.table.column(column, width=width, stretch=stretch)

        scroll = ttk.Scrollbar(frame, command=self.table.yview)
        self.table.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.table.pack(fill="both", expand=True)

        self.table.bind("<<TreeviewSelect>>", self.choose)
        self.table.bind("<Delete>", lambda event: self.remove())

    def state_of(self, rule):
        if self.entries[rule] is None:
            return "Removed"

        if rule not in self.saved:
            return "New"

        return "" if self.entries[rule] == self.saved[rule] else "Changed"

    def show_entries(self, select=()):
        self.table.delete(*self.table.get_children())

        for rule, action in self.entries.items():
            shell, command = command_of(rule)
            self.table.insert(
                "", "end", iid=rule, text=shell,
                values=(
                    command, ACCESS[action or self.saved[rule]],
                    self.state_of(rule)
                ),
                tags=(action or "skipped",)
            )

        self.table.selection_set([
            rule for rule in select if rule in self.entries
        ])

        for rule in select[:1]:
            if rule in self.entries:
                self.table.see(rule)

        changes = len(self.changes())
        self.count.set(
            count_of(changes, "change") + " to review" if changes
            else count_of(len(self.entries), "command")
        )
        self.review_button.configure(
            state="normal" if changes else "disabled"
        )
        self.update_remove_button()

    def update_remove_button(self):
        selected = self.table.selection()
        gone = selected and all(
            self.entries[rule] is None for rule in selected
        )
        self.remove_button.configure(text="Keep" if gone else "Remove")
        self.remove_button.state(["!disabled" if selected else "disabled"])

    def choose(self, event=None):
        """Put the selected command in the fields, to change or reuse it."""

        self.update_remove_button()
        selected = self.table.selection()

        if len(selected) != 1:
            return

        rule, = selected
        action = self.entries[rule] or self.saved[rule]
        shell, command = command_of(rule)
        self.more.set(False)
        self.shell.set(shell)
        self.command.set(command)
        self.access.set(next(
            name for name, value in ACCESS_CHOICES.items() if value == action
        ))

    def typed_rule(self):
        shell, command = read_command(self.command.get(), self.shell.get())
        return command_rule(shell, command, self.more.get())

    def update_form(self, *_):
        action = ACCESS_CHOICES[self.access.get()]
        label, state = "Add to list", "!disabled"

        try:
            rule = self.typed_rule()
        except ValueError as error:
            text, care = str(error), False
            state = "disabled"

            if not self.command.get().strip():
                text = ("Type a command, or select one below to change it or "
                        "to start from it. * stands for any text.")
        else:
            text, care = explain(action, command_of(rule)[1])

            if rule in self.entries:
                label = "Change access"

                if self.entries[rule] == action:
                    state = "disabled"

        self.meaning.set(text)
        self.meaning_label.configure(
            style="Ask.TLabel" if care else "Muted.TLabel"
        )
        self.add_button.configure(text=label)
        self.add_button.state([state])

    def add(self):
        try:
            rule = self.typed_rule()
        except ValueError:
            return

        self.entries[rule] = ACCESS_CHOICES[self.access.get()]
        self.show_entries()
        self.table.see(rule)
        self.more.set(False)
        self.command.set("")
        self.entry.focus_set()

    def remove(self):
        """Remove the selected commands, or keep them after all."""

        selected = self.table.selection()
        keep = all(self.entries[rule] is None for rule in selected)

        for rule in selected:
            if keep:
                self.entries[rule] = self.saved[rule]
            elif rule in self.saved:
                self.entries[rule] = None
            else:
                del self.entries[rule]

        self.show_entries(selected)

    def changes(self):
        return [
            (action or "default", rule)
            for rule, action in self.entries.items()
            if action != self.saved.get(rule)
        ]

    def review(self):
        changes = self.changes()
        self.destroy()
        self.on_review(changes)
