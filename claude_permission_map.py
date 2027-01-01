"""A read-only view of saved permissions for one loaded Explorer folder."""

import math
import tkinter as tk

from collections import Counter, namedtuple
from tkinter import font, ttk

from claude_rules import RULE_TYPES
from claude_settings import ACCESS, permission_name
from claude_theme import ScrolledText
from claude_views import count_of, shorten


ITEMS_PER_PAGE = 28
DECISIONS = {
    **{action: ACCESS[action] for action in RULE_TYPES},
    "default": "No matching rule",
    "limited": "Project only",
    "unknown": "Settings unavailable",
}

MapRow = namedtuple("MapRow", "item name status folder")


def decision_for(status, tool):
    if status is None:
        return "unknown"
    if status.access[tool] is not None:
        return status.access[tool]
    return "limited" if tool in status.settings_tools else "default"


def row_label(row, tool):
    label = DECISIONS[decision_for(row.status, tool)]
    if row.status and row.status.mixed:
        label += ", mixed"
    return label


class TileMap(tk.Canvas):
    """Draw a bounded page of equally sized tiles."""

    def __init__(self, parent, on_select):
        super().__init__(parent, height=204, highlightthickness=0)
        self.on_select = on_select
        self.palette = None
        self.rows = ()
        self.drawn_items = {}
        self.tool = "Read"
        self.selected = ""
        self.pending = None
        self.label_font = font.nametofont("TkDefaultFont")
        self.title_font = font.Font(root=self, font=self.label_font)
        self.title_font.configure(weight="bold")
        self.bind("<Configure>", self.schedule_draw)
        self.bind("<Button-1>", self.click_tile)

    def click_tile(self, event):
        tags = self.gettags("current")
        if tags and tags[0] in self.drawn_items:
            self.on_select(self.drawn_items[tags[0]])

    def recolor(self, palette):
        self.palette = palette
        self.configure(background=palette["window"])
        self.schedule_draw()

    def show(self, rows, tool, selected):
        self.rows = rows
        self.tool = tool
        self.selected = selected
        self.schedule_draw()

    def schedule_draw(self, event=None):
        if self.pending is None:
            self.pending = self.after_idle(self.draw)

    def destroy(self):
        if self.pending is not None:
            self.after_cancel(self.pending)
        super().destroy()

    def fit(self, text, width, typeface):
        for size in range(len(text), 2, -1):
            label = shorten(text, size)
            if typeface.measure(label) <= width:
                return label
        return text if typeface.measure(text) <= width else "…"

    def draw(self):
        self.pending = None
        self.delete("all")
        self.drawn_items.clear()
        if not self.palette or not self.rows or self.winfo_width() < 2:
            return

        width, height = self.winfo_width(), self.winfo_height()
        count = len(self.rows)
        columns = min(count, max(4, width // 102))
        lines = math.ceil(count / columns)
        tile_width, tile_height = width / columns, height / lines
        palette = self.palette

        for index, row in enumerate(self.rows):
            line, column = divmod(index, columns)
            x, y = column * tile_width + 3, line * tile_height + 3
            right, bottom = x + tile_width - 6, y + tile_height - 6
            key = decision_for(row.status, self.tool)
            color = palette.get(key, palette["muted"])
            selected = row.item == self.selected
            tag = f"tile{index}"
            self.drawn_items[tag] = row.item
            self.create_rectangle(
                x, y, right, bottom, fill=palette["field"],
                outline=palette["accent"] if selected else palette["border"],
                width=2 if selected else 1, tags=tag
            )
            self.create_line(x + 1, y + 1, right - 1, y + 1,
                             fill=color, width=3, tags=tag)
            two_lines = tile_height >= 2 * self.label_font.metrics("linespace") + 12
            self.create_text(
                x + 7, y + (7 if two_lines else (tile_height - 6) / 2),
                text=self.fit(row.name, tile_width - 19, self.title_font),
                anchor="nw" if two_lines else "w", fill=palette["text"],
                font=self.title_font, tags=tag
            )
            if two_lines:
                self.create_text(
                    x + 7, bottom - 4, anchor="sw", fill=color,
                    text=self.fit(row_label(row, self.tool), tile_width - 19,
                                  self.label_font),
                    font=self.label_font, tags=tag
                )

class PermissionMap(ttk.Frame):
    """Keep the map, its keyboard-accessible list and explanation in sync."""

    def __init__(self, parent, on_open, on_explorer, on_inspect, on_rules):
        super().__init__(parent)
        self.on_open = on_open
        self.on_explorer = on_explorer
        self.on_inspect = on_inspect
        self.on_rules = on_rules
        self.folder = ""
        self.selected = ""
        self.rows = []
        self.page = 0
        self.palette = None
        self.related = set()
        self.tool = tk.StringVar(self, "Read")
        self.filter = tk.StringVar(self, "All decisions")
        self.location = tk.StringVar(self)
        self.coverage = tk.StringVar(self)
        self.counts = tk.StringVar(self)
        self.range_text = tk.StringVar(self)
        self.sources = tk.StringVar(self)
        self.create_controls()
        self.create_content()

    def create_controls(self):
        header = ttk.Frame(self)
        header.pack(fill="x", pady=(0, 9))
        self.ancestors = ttk.Menubutton(header, text="Parent folders")
        self.ancestors.pack(side="left")
        self.breadcrumbs = tk.Menu(self.ancestors, tearoff=False)
        self.ancestors.configure(menu=self.breadcrumbs)
        ttk.Label(header, textvariable=self.location,
                  style="Heading.TLabel").pack(side="left", padx=10)
        self.load = ttk.Button(header, text="Load folder",
                               command=lambda: self.on_open(self.folder))
        self.load.pack(side="right")

        ttk.Label(self, textvariable=self.sources,
                  style="Muted.TLabel").pack(anchor="w")
        ttk.Label(self, textvariable=self.coverage).pack(anchor="w", pady=(2, 4))

    def create_content(self):
        content = ttk.Frame(self)
        content.pack(fill="both", expand=True)
        content.columnconfigure(0, weight=3, minsize=380)
        content.columnconfigure(1, weight=2, minsize=280)
        content.rowconfigure(0, weight=1)

        chart = ttk.Frame(content, padding=(0, 0, 12, 0))
        chart.grid(row=0, column=0, sticky="nsew")
        controls = ttk.Frame(chart)
        controls.pack(fill="x", pady=(0, 6))
        for tool in ("Read", "Edit"):
            ttk.Radiobutton(
                controls, text=permission_name(tool), value=tool,
                variable=self.tool, command=self.change_filter
            ).pack(side="left", padx=(0, 8))

        chooser = ttk.Combobox(
            controls, textvariable=self.filter, width=21, state="readonly",
            values=("All decisions", *DECISIONS.values())
        )
        chooser.pack(side="right")
        chooser.bind("<<ComboboxSelected>>", self.change_filter)

        self.bar = tk.Canvas(chart, height=10, highlightthickness=0)
        self.bar.pack(fill="x")
        self.bar.bind("<Configure>", self.draw_bar)
        self.bar.bind("<Button-1>", self.click_bar)
        counts = ttk.Label(chart, textvariable=self.counts, wraplength=360,
                           style="Muted.TLabel")
        counts.pack(fill="x", pady=(3, 4))
        counts.bind("<Configure>", lambda event: counts.configure(
            wraplength=event.width
        ))
        self.tiles = TileMap(chart, self.select_tile)
        self.tiles.pack(fill="x")

        paging = ttk.Frame(chart)
        paging.pack(fill="x", pady=(6, 4))
        self.next = ttk.Button(paging, text="More items",
                               command=lambda: self.change_page(1))
        self.next.pack(side="right")
        self.previous = ttk.Button(paging, text="Previous items",
                                   command=lambda: self.change_page(-1))
        self.previous.pack(side="right", padx=(0, 5))
        ttk.Label(paging, textvariable=self.range_text).pack(side="left")

        listing = ttk.Frame(chart)
        listing.pack(fill="both", expand=True)
        self.items = ttk.Treeview(
            listing, columns=("decision",), selectmode="browse", height=4
        )
        self.items.heading("#0", text="Name", anchor="w")
        self.items.heading("decision", text="Decision", anchor="w")
        self.items.column("#0", width=205, minwidth=115)
        self.items.column("decision", width=185, minwidth=155, stretch=False)
        scroll = ttk.Scrollbar(listing, command=self.items.yview)
        self.items.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.items.pack(side="left", fill="both", expand=True)
        self.items.bind("<<TreeviewSelect>>", self.select_row)
        self.items.bind("<Return>", lambda event: self.open_selected())
        self.items.bind("<Double-1>", self.open_row)

        panel = ttk.Frame(content, padding=(10, 0, 0, 0))
        panel.grid(row=0, column=1, sticky="nsew")
        ttk.Label(panel, text="Permission details",
                  style="Heading.TLabel").pack(anchor="w", pady=(0, 6))
        actions = ttk.Frame(panel)
        actions.pack(side="bottom", fill="x")
        self.open = ttk.Button(actions, text="Open folder",
                               command=self.open_selected)
        self.open.pack(fill="x", pady=(5, 0))
        self.explorer = ttk.Button(actions, text="Show in File explorer",
                                   command=self.open_explorer)
        self.explorer.pack(fill="x", pady=(5, 0))
        self.rules = ttk.Button(actions, text="Show related rules in this file",
                                command=self.open_rules)
        self.rules.pack(fill="x", pady=(5, 0))
        self.details = ScrolledText(
            panel, wrap="word", width=30, height=6, padx=9, pady=8,
            font="TkDefaultFont", state="disabled"
        )
        self.details.pack(fill="both", expand=True)

    def recolor(self, palette):
        self.palette = palette
        self.bar.configure(background=palette["window"])
        self.draw_bar()

    def show(self, folder, trail, rows, listing, sources, problems):
        if folder != self.folder:
            self.page = 0
            self.selected = ""
            self.filter.set("All decisions")

        self.folder, self.rows = folder, rows
        self.breadcrumbs.delete(0, "end")
        for item, path in trail[:-1]:
            self.breadcrumbs.add_command(
                label=shorten(str(path), 72),
                command=lambda item=item: self.on_open(item)
            )
        self.ancestors.state(["!disabled" if len(trail) > 1 else "disabled"])
        self.location.set(
            shorten(str(trail[-1][1]), 76) if trail else "Select a folder in File explorer"
        )
        self.load.state(["!disabled" if listing == "unopened" else "disabled"])
        loaded = count_of(len(rows), "loaded item")
        coverage = {
            "unopened": "Folder contents have not been loaded. Choose Load folder.",
            "inaccessible": "The folder could not be read.",
            "partial": f"{loaded}. The listing is incomplete.",
            "loaded": f"{loaded}." if rows else "This folder is empty.",
        }
        self.coverage.set(coverage.get(listing, ""))
        settings = ", ".join(sources) if sources else "none available"
        if problems:
            self.sources.set(f"Saved settings · {settings} · Incomplete settings")
        else:
            self.sources.set(f"Saved settings · {settings}")

        self.render_items()

    def draw_bar(self, event=None):
        self.bar.delete("all")
        if not self.palette or not self.rows:
            return
        tool = self.tool.get()
        counts = Counter(decision_for(row.status, tool) for row in self.rows)
        width, height = self.bar.winfo_width(), self.bar.winfo_height()
        left = 0
        for key, label in DECISIONS.items():
            if not counts[key]:
                continue
            right = left + width * counts[key] / len(self.rows)
            color = self.palette.get(key, self.palette["muted"])
            self.bar.create_rectangle(left, 0, right, height, fill=color,
                                      outline="", tags=key)
            left = right

    def click_bar(self, event):
        tags = self.bar.gettags("current")
        if tags:
            self.apply_filter(DECISIONS[tags[0]])

    def apply_filter(self, label):
        self.filter.set(label if self.filter.get() != label else "All decisions")
        self.change_filter()

    def change_filter(self, event=None):
        self.page = 0
        self.render_items()

    def change_page(self, direction):
        self.page += direction
        self.render_items()

    def render_items(self):
        tool, chosen = self.tool.get(), self.filter.get()
        counts = Counter(decision_for(row.status, tool) for row in self.rows)
        matches = [
            row for row in self.rows
            if chosen == "All decisions"
            or chosen == DECISIONS[decision_for(row.status, tool)]
        ]
        self.page = min(self.page, max(0, (len(matches) - 1) // ITEMS_PER_PAGE))
        start = self.page * ITEMS_PER_PAGE
        self.visible_rows = matches[start:start + ITEMS_PER_PAGE]
        self.previous.state(["!disabled" if start else "disabled"])
        more = start + ITEMS_PER_PAGE < len(matches)
        self.next.state(["!disabled" if more else "disabled"])
        summary = ", ".join(
            f"{count} {label.lower()}" for key, label in DECISIONS.items()
            if (count := counts[key])
        )
        self.counts.set(summary)
        self.range_text.set(
            f"Showing {start + 1}–{start + len(self.visible_rows)} of "
            f"{len(matches)}" if matches else "0 matches" if self.rows else ""
        )
        self.draw_bar()
        self.items.delete(*self.items.get_children())
        for row in self.visible_rows:
            key = decision_for(row.status, tool)
            self.items.insert("", "end", iid=row.item, text=row.name,
                              values=(row_label(row, tool),), tags=(key,))

        if self.selected and self.items.exists(self.selected):
            self.items.selection_set(self.selected)
            self.items.focus(self.selected)
        else:
            self.selected = ""
        self.show_details()

    def select_tile(self, item):
        if not self.items.exists(item):
            return
        self.items.selection_set(item)
        self.items.focus(item)
        self.items.see(item)
        self.select_row()

    def select_row(self, event=None):
        selection = self.items.selection()
        if selection and selection[0] != self.selected:
            self.selected = selection[0]
            self.show_details()

    def show_details(self):
        self.tiles.show(self.visible_rows, self.tool.get(), self.selected)
        item = self.selected or self.folder
        text, self.related = self.on_inspect(item) if item else (
            "Choose a location in File explorer, then open Permission map.",
            set()
        )
        self.details.configure(state="normal")
        self.details.delete("1.0", "end")
        self.details.insert("1.0", text)
        self.details.configure(state="disabled")
        row = next((row for row in self.visible_rows if row.item == self.selected),
                   None)
        self.open.state(["!disabled" if row and row.folder else "disabled"])
        self.explorer.state(["!disabled" if item else "disabled"])
        self.rules.state(["!disabled" if self.related else "disabled"])

    def open_row(self, event):
        item = self.items.identify_row(event.y)
        if item:
            self.select_tile(item)
            self.open_selected()

    def open_selected(self):
        if not self.open.instate(["disabled"]):
            self.on_open(self.selected)

    def open_explorer(self):
        self.on_explorer(self.selected or self.folder)

    def open_rules(self):
        self.on_rules(self.selected or self.folder, self.related)
