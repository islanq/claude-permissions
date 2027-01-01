"""Trace saved permission decisions down the folders already in Explorer."""

import tkinter as tk

from collections import defaultdict, namedtuple
from tkinter import font, ttk

from claude_permission_map import (
    DECISIONS, TILE_LABELS, decision_color, decision_for, tinted
)
from claude_settings import permission_name
from claude_theme import ScrolledText, primary_button
from claude_views import shorten


Branch = namedtuple(
    "Branch", "item parent path status folder linked target listing"
)
CARD_WIDTH = 158
CARD_HEIGHT = 67
HORIZONTAL_STEP = CARD_WIDTH + 20
VERTICAL_STEP = CARD_HEIGHT + 37
MARGIN = 18


def branch_name(branch):
    return branch.path.name or str(branch.path)


def reason_for(branch, tool):
    status = branch.status
    decision = decision_for(status, tool)
    rule = status.deciding[tool] if status else None
    if status and tool in status.settings_tools:
        return decision, rule, "setting"
    if status and tool in status.link_tools:
        return decision, rule, "link"
    return decision, rule, ""


def branch_positions(order, children, width):
    """Space leaves evenly and center each parent above its children."""

    offsets = {}
    leaves = sum(not children.get(item) for item, _ in order)
    used = max(0, leaves * HORIZONTAL_STEP - (HORIZONTAL_STEP - CARD_WIDTH))
    right = max(width, used + 2 * MARGIN)
    left = (right - used) / 2
    # Reversed order puts children before parents, from right to left.
    for item, depth in reversed(order):
        visible = children.get(item)
        if visible:
            x = (offsets[visible[0]][0] + offsets[visible[-1]][0]) / 2
        else:
            leaves -= 1
            x = left + leaves * HORIZONTAL_STEP
        offsets[item] = (x, MARGIN + depth * VERTICAL_STEP)
    bottom = max((y for _, y in offsets.values()), default=0) + CARD_HEIGHT + MARGIN
    return offsets, right, bottom


class WaterfallCanvas(tk.Canvas):
    """Draw the part of the tree in view, even for a wide loaded folder."""

    def __init__(self, parent, view):
        super().__init__(
            parent, highlightthickness=1, takefocus=True,
            xscrollincrement=24, yscrollincrement=24
        )
        self.view = view
        self.order = []
        self.visible_children = {}
        self.positions = {}
        self.bounds = (1, 1)
        self.palette = None
        self.pending = None
        self.title_font = font.Font(
            root=self, font=font.nametofont("TkDefaultFont", root=self)
        )
        self.title_font.configure(weight="bold")
        self.bind("<Configure>", self.resize)
        self.bind("<Button-1>", self.click)
        self.bind("<MouseWheel>", self.wheel)
        self.bind("<Button-4>", self.wheel)
        self.bind("<Button-5>", self.wheel)
        self.bind("<KeyPress>", self.key_press)

    def recolor(self, palette):
        self.palette = palette
        self.configure(background=palette["window"],
                       highlightbackground=palette["border"],
                       highlightcolor=palette["accent"])
        self.schedule_draw()

    def destroy(self):
        if self.pending is not None:
            self.after_cancel(self.pending)
        super().destroy()

    def show(self, order, children, reveal):
        self.order, self.visible_children = order, children
        self.layout()
        if reveal:
            self.reveal(self.view.selected)

    def resize(self, event):
        self.layout()
        self.reveal(self.view.selected)

    def layout(self):
        self.positions, width, height = branch_positions(
            self.order, self.visible_children, self.winfo_width()
        )
        self.bounds = width, height
        self.configure(scrollregion=(0, 0, width, height))
        self.schedule_draw()

    def reveal(self, item):
        if item not in self.positions:
            return
        x, y = self.positions[item]
        width, height = self.winfo_width(), self.winfo_height()
        left, top = self.canvasx(0), self.canvasy(0)
        if x < left or x + CARD_WIDTH > left + width:
            self.xview_moveto((x + CARD_WIDTH / 2 - width / 2) / self.bounds[0])
        if y < top or y + CARD_HEIGHT > top + height:
            self.yview_moveto((y + CARD_HEIGHT / 2 - height / 2) / self.bounds[1])
        self.schedule_draw()

    def schedule_draw(self):
        if self.pending is None:
            self.pending = self.after_idle(self.draw)

    def wheel(self, event):
        up = event.delta > 0 or event.num == 4
        scroll = self.xview_scroll if event.state & 1 else self.yview_scroll
        scroll(-2 if up else 2, "units")
        return "break"

    def click(self, event):
        tags = self.gettags("current")
        if tags and tags[0] in self.positions:
            self.focus_set()
            self.view.select(tags[0])
            if "toggle" in tags:
                self.view.toggle_branch()

    def key_press(self, event):
        if event.keysym in ("Up", "Down", "Left", "Right"):
            self.view.move_selection(event.keysym)
            return "break"
        if event.keysym in ("Return", "space"):
            self.view.toggle_branch()
            return "break"

    def draw(self):
        self.pending = None
        self.delete("all")
        if not self.palette:
            return
        left, top = self.canvasx(0), self.canvasy(0)
        right, bottom = self.canvasx(self.winfo_width()), self.canvasy(self.winfo_height())
        if not self.order:
            self.create_text(
                (left + right) / 2, (top + bottom) / 2,
                text="Choose a folder to start tracing permissions.",
                fill=self.palette["muted"], font=self.title_font
            )
            return
        tool = self.view.tool.get()
        cards = []
        for item, (x, y) in self.positions.items():
            branch = self.view.branches[item]
            if (
                y <= bottom and y + CARD_HEIGHT >= top
                and x <= right and x + CARD_WIDTH >= left
            ):
                cards.append(branch)
            if branch.parent and top <= y and y - VERTICAL_STEP + CARD_HEIGHT <= bottom:
                px, py = self.positions[branch.parent]
                if min(px, x) <= right and max(px, x) + CARD_WIDTH >= left:
                    self.draw_edge(branch, tool, px, py, x, y)
        for branch in cards:
            self.draw_card(branch, tool)

    def draw_edge(self, branch, tool, px, py, x, y):
        parent = self.view.branches[branch.parent]
        reason, previous = reason_for(branch, tool), reason_for(parent, tool)
        color = self.palette["border"]
        if reason != previous:
            color = decision_color(self.palette, reason[0])
        if branch.item in self.view.matches:
            color = self.palette["accent"]
        previous_x, next_x = px + CARD_WIDTH / 2, x + CARD_WIDTH / 2
        joint = (py + CARD_HEIGHT + y) / 2
        self.create_line(
            previous_x, py + CARD_HEIGHT, previous_x, joint,
            next_x, joint, next_x, y, fill=color, width=2, arrow="last",
            tags=(branch.item,), dash=() if reason != previous else (4, 3)
        )

    def draw_card(self, branch, tool):
        item = branch.item
        x, y = self.positions[item]
        palette = self.palette
        decision = decision_for(branch.status, tool)
        color = decision_color(palette, decision)
        match = self.view.matches.get(item)
        selected = item == self.view.selected
        fill = tinted(palette["field"], color, 0.12)
        outline = palette["text"] if selected else color
        if match:
            fill = tinted(palette["field"], palette["accent"], 0.22)
            if not selected:
                outline = palette["accent"]
        elif self.view.spotlight:
            fill = palette["field"]
            if not selected:
                outline = palette["border"]
        self.create_rectangle(
            x, y, x + CARD_WIDTH, y + CARD_HEIGHT, fill=fill, outline=outline,
            width=2 if selected or match else 1,
            dash=(4, 2) if match == "also" else (), tags=(item,)
        )
        name = branch_name(branch)
        for limit in range(18, 2, -1):
            title = shorten(name, limit)
            if self.title_font.measure(title) <= CARD_WIDTH - 38:
                break
        self.create_text(
            x + 9, y + 14, anchor="w", fill=palette["text"],
            text=title, font=self.title_font, tags=(item,)
        )
        label = TILE_LABELS.get(decision, DECISIONS[decision])
        self.create_text(x + 9, y + 33, anchor="w", fill=color, text=label,
                         tags=(item,))
        note = {
            "decides": "Rule decides here", "also": "Rule also matches"
        }.get(match, "")
        if not note and branch.parent:
            parent = self.view.branches[branch.parent]
            previous = reason_for(parent, tool)
            current = reason_for(branch, tool)
            if previous != current:
                note = "Decision changed" if previous[0] != current[0] else "Reason changed"
        if not note and branch.linked:
            note = "Link"
        if not note and branch.status and branch.status.mixed:
            note = "Rules inside"
        self.create_text(x + 9, y + 51, anchor="w", fill=palette["muted"],
                         text=note, tags=(item,))
        if self.view.can_expand(item):
            tags = (item, "toggle")
            self.create_rectangle(
                x + CARD_WIDTH - 27, y + 6, x + CARD_WIDTH - 6, y + 27,
                outline=palette["border"], fill=palette["field"], tags=tags
            )
            self.create_text(
                x + CARD_WIDTH - 16, y + 17,
                text="−" if branch.listing and item in self.view.expanded else "+",
                fill=palette["text"], tags=tags
            )


class PermissionsWaterfall(ttk.Frame):
    def __init__(self, parent, on_choose, on_expand, on_explorer):
        super().__init__(parent)
        self.on_expand = on_expand
        self.on_explorer = on_explorer
        self.branches = {}
        self.branch_children = {}
        self.expanded = set()
        self.selected = ""
        self.root = ""
        self.spotlight = None
        self.matches = {}
        self.statuses = None
        self.problems = ()
        self.tool = tk.StringVar(self, "Read")
        self.files = tk.BooleanVar(self)
        self.scope = tk.StringVar(self)
        self.summary = tk.StringVar(self)
        self.create_controls(on_choose)
        self.create_content()

    def create_controls(self, on_choose):
        top = ttk.Frame(self)
        top.pack(fill="x", pady=(0, 7))
        primary_button(top, text="Choose folder…", command=on_choose).pack(side="left")
        for tool in ("Read", "Edit"):
            ttk.Radiobutton(
                top, text=permission_name(tool), value=tool, variable=self.tool,
                command=self.clear_spotlight
            ).pack(side="left", padx=(9, 0))
        self.files_switch = ttk.Checkbutton(
            top, text="Show files", variable=self.files, command=self.render
        )
        self.files_switch.pack(side="left", padx=9)
        self.clear = ttk.Button(top, text="Clear highlight", command=self.clear_spotlight)
        self.clear.pack(side="right")
        self.next_match = ttk.Button(top, text="Next match", command=self.goto_match)
        self.next_match.pack(side="right", padx=5)
        ttk.Label(self, textvariable=self.scope, style="Heading.TLabel").pack(anchor="w")
        ttk.Label(self, textvariable=self.summary, style="Muted.TLabel").pack(
            anchor="w", pady=(3, 7)
        )

    def create_content(self):
        body = ttk.Frame(self)
        body.pack(fill="both", expand=True)
        body.columnconfigure(0, weight=2, minsize=360, uniform="waterfall")
        body.columnconfigure(1, weight=1, minsize=245, uniform="waterfall")
        body.rowconfigure(0, weight=1)

        graph = ttk.Frame(body)
        graph.grid(row=0, column=0, sticky="nsew")
        graph.columnconfigure(0, weight=1)
        graph.rowconfigure(0, weight=1)
        self.canvas = WaterfallCanvas(graph, self)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        for axis, row, column, sticky in (("x", 1, 0, "ew"), ("y", 0, 1, "ns")):
            bar = ttk.Scrollbar(
                graph, orient="horizontal" if axis == "x" else "vertical",
                command=getattr(self.canvas, f"{axis}view")
            )
            bar.grid(row=row, column=column, sticky=sticky)
            self.canvas.configure(**{
                f"{axis}scrollcommand": lambda *args, bar=bar: self.scroll(bar, args)
            })

        panel = ttk.Frame(body, padding=(10, 0, 0, 0))
        panel.grid(row=0, column=1, sticky="nsew")
        ttk.Label(panel, text="What changed here", style="Heading.TLabel").pack(
            anchor="w", pady=(0, 5)
        )
        actions = ttk.Frame(panel)
        actions.pack(side="bottom", fill="x")
        self.rule_button = ttk.Button(
            actions, text="Highlight deciding rule", command=self.highlight_rule
        )
        self.rule_button.pack(fill="x")
        self.toggle = ttk.Button(actions, command=self.toggle_branch)
        self.toggle.pack(fill="x", pady=(5, 0))
        self.explorer = ttk.Button(
            actions, text="Show in File explorer",
            command=lambda: self.on_explorer(self.selected)
        )
        self.explorer.pack(fill="x", pady=(5, 0))
        self.details = ScrolledText(
            panel, wrap="word", width=28, height=7, padx=8, pady=8,
            font="TkDefaultFont", state="disabled"
        )
        self.details.pack(fill="both", expand=True, pady=(0, 6))
        self.details.tag_configure("heading", font=self.canvas.title_font)
        self.details.tag_bind("rule", "<Button-1>", lambda event: self.highlight_rule())
        self.details.tag_bind("rule", "<Enter>", lambda event: self.details.configure(cursor="hand2"))
        self.details.tag_bind("rule", "<Leave>", lambda event: self.details.configure(cursor="arrow"))

    def recolor(self, palette):
        self.details.tag_configure("rule", foreground=palette["accent"], underline=True)

    def scroll(self, bar, fractions):
        bar.set(*fractions)
        self.canvas.schedule_draw()

    def show(self, branches, focus, statuses, problems):
        root = branches[0].item if branches else ""
        if root != self.root:
            self.root = root
            self.selected = root
            self.expanded = {root}
            self.spotlight = None
        self.branches = {branch.item: branch for branch in branches}
        self.branch_children = defaultdict(list)
        for branch in branches:
            self.branch_children[branch.parent].append(branch.item)
        self.statuses = statuses
        self.problems = problems
        if focus in self.branches:
            self.selected = focus
            self.reveal_ancestors(focus)
            self.expanded.add(focus)
        elif self.selected not in self.branches:
            self.selected = root
        self.update_matches()
        self.render(reveal=True)

    def render(self, reveal=False):
        order, visible_children = [], {}
        pending = [(self.root, 0)] if self.root else []
        while pending:
            item, depth = pending.pop()
            order.append((item, depth))
            if item in self.expanded:
                children = [
                    child for child in self.branch_children[item]
                    if (self.files.get() or self.branches[child].folder
                        or child == self.selected or child in self.matches)
                ]
                visible_children[item] = children
                pending.extend((child, depth + 1) for child in reversed(children))
        self.canvas.show(order, visible_children, reveal)
        self.update_details()
        self.update_summary(order)

    def can_expand(self, item):
        branch = self.branches[item]
        return (
            branch.folder and not branch.linked and
            (branch.listing is None or any(
                self.files.get() or self.branches[child].folder or child in self.matches
                or child == self.selected
                for child in self.branch_children[item]
            ))
        )

    def select(self, item):
        self.selected = item
        self.render(reveal=True)

    def reveal_ancestors(self, item):
        parent = self.branches[item].parent
        while parent:
            self.expanded.add(parent)
            parent = self.branches[parent].parent

    def move_selection(self, direction):
        if not self.selected:
            return
        parent = self.branches[self.selected].parent
        if direction == "Up" and parent:
            self.select(parent)
        elif direction == "Down":
            children = self.canvas.visible_children.get(self.selected)
            if children:
                self.select(children[0])
        elif direction in ("Left", "Right") and parent:
            siblings = self.canvas.visible_children.get(parent, [])
            if self.selected in siblings:
                index = siblings.index(self.selected) + (-1 if direction == "Left" else 1)
                if 0 <= index < len(siblings):
                    self.select(siblings[index])

    def toggle_branch(self):
        item = self.selected
        if not item or not self.can_expand(item):
            return
        if self.branches[item].listing is None:
            self.expanded.add(item)
            self.on_expand(item)
        elif item in self.expanded:
            self.expanded.remove(item)
            self.render()
        else:
            self.expanded.add(item)
            self.render()

    def highlight_rule(self):
        if self.selected:
            _, rule, _ = reason_for(self.branches[self.selected], self.tool.get())
            if rule:
                self.spotlight = rule
                self.update_matches()
                for item in self.matches:
                    self.reveal_ancestors(item)
                self.render(reveal=True)

    def update_matches(self):
        self.matches = {}
        rule = self.spotlight
        if not rule or not self.statuses or rule not in self.statuses.rules:
            self.spotlight = None
            return
        tool = self.tool.get()
        for item, branch in self.branches.items():
            if reason_for(branch, tool)[1] == rule:
                self.matches[item] = "decides"
            elif self.statuses.covers_rule(rule, branch.path, branch.folder) or (
                branch.target is not None and
                self.statuses.covers_rule(rule, branch.target, branch.folder)
            ):
                self.matches[item] = "also"

    def goto_match(self):
        if not self.matches:
            return
        matches = list(self.matches)
        index = matches.index(self.selected) + 1 if self.selected in self.matches else 0
        item = matches[index % len(matches)]
        self.reveal_ancestors(item)
        self.select(item)

    def clear_spotlight(self):
        self.spotlight = None
        self.matches = {}
        self.render()

    def update_summary(self, order):
        self.scope.set(shorten(str(self.branches[self.root].path), 90) if self.root else "")
        self.files_switch.configure(text="Show other files" if self.spotlight else "Show files")
        self.clear.state(["!disabled" if self.spotlight else "disabled"])
        self.next_match.state(["!disabled" if self.matches else "disabled"])
        if self.spotlight:
            visible = sum(item in self.matches for item, _ in order)
            decides = sum(value == "decides" for value in self.matches.values())
            total = len(self.matches)
            noun = "match" if total == 1 else "matches"
            rule = shorten(self.spotlight.rule, 35)
            info = (f"{rule} ({self.spotlight.label}) · {total} loaded {noun} · "
                    f"{decides} deciding · {visible} in the graph. Dotted cards also match.")
        elif self.root:
            info = "Saved rules for loaded branches. Select a card or connector to compare with its parent."
        else:
            info = ""
        if self.problems and self.root:
            info += " Some settings could not be read."
        self.summary.set(info)

    def update_details(self):
        branch = self.branches.get(self.selected)
        self.details.configure(state="normal")
        self.details.delete("1.0", "end")
        self.rule_button.state(["disabled"])
        self.toggle.configure(text="Expand branch")
        self.toggle.state(["disabled"])
        self.explorer.state(["!disabled" if branch else "disabled"])
        if branch:
            self.write_details(branch)
        self.details.configure(state="disabled")

    def write_details(self, branch):
        tool = self.tool.get()
        reason = reason_for(branch, tool)
        decision, rule, cause = reason
        parent = self.branches.get(branch.parent)
        previous_rule = None
        self.details.insert("end", f"{branch.path}\n\n")
        if not parent:
            heading = DECISIONS[decision]
        else:
            previous = reason_for(parent, tool)
            if previous[0] != decision:
                heading = f"{DECISIONS[previous[0]]} → {DECISIONS[decision]}"
            elif previous != reason:
                heading = f"Still {DECISIONS[decision].lower()}. The reason changed."
            else:
                heading = f"{DECISIONS[decision]} in both places"
            self.details.insert("end", f"Compared with {branch_name(parent)}\n")
            if previous[1] != rule:
                previous_rule = previous[1]
        self.details.insert("end", heading + "\n\n", "heading")
        if rule:
            self.details.insert("end", f"{rule.rule}\n", "rule")
            self.details.insert("end", f"{rule.label} settings\n")
            self.rule_button.state(["!disabled"])
        elif cause == "setting":
            self.details.insert("end", "A project-only setting limits this location.\n")
        elif decision == "default":
            self.details.insert("end", "Claude’s permission mode decides here.\n")
        if previous_rule:
            self.details.insert(
                "end", f"\nParent rule · {previous_rule.rule} ({previous_rule.label})\n"
            )
        if branch.linked:
            self.details.insert("end", f"\nLink target · {branch.target or 'Unavailable'}\n")
            if cause == "link":
                self.details.insert("end", "The target changes this decision.\n")
        if branch.listing in ("inaccessible", "partial"):
            self.details.insert("end", "\nSome folder contents could not be read.\n")
        if self.matches.get(branch.item) == "also":
            self.details.insert("end", "\nThe highlighted rule also matches here.\n")
        if self.can_expand(branch.item):
            label = "Load children" if branch.listing is None else (
                "Collapse branch" if branch.item in self.expanded else "Expand branch"
            )
            self.toggle.configure(text=label)
            self.toggle.state(["!disabled"])
