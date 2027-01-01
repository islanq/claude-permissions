"""Browse saved permissions one folder at a time."""

import math
import tkinter as tk

from collections import Counter, namedtuple
from tkinter import font, ttk

from claude_rules import RULE_TYPES
from claude_settings import ACCESS, permission_name
from claude_theme import ScrolledText, primary_button
from claude_views import count_of, shorten


ITEMS_PER_PAGE = 15
DECISIONS = {
    **{action: ACCESS[action] for action in RULE_TYPES},
    "default": "Uses permission mode",
    "limited": "Project only",
    "unknown": "Settings unavailable",
}

TILE_LABELS = {"default": "Uses mode", "unknown": "Unavailable"}

MapRow = namedtuple("MapRow", "item name status kind")


def decision_color(palette, decision):
    if decision == "limited":
        return "#C9ACFF" if palette["dark"] else "#624193"
    if decision == "default":
        return palette["accent"]
    return palette.get(decision, palette["muted"])


def tinted(background, color, amount):
    channels = (
        round(int(background[i:i + 2], 16) * (1 - amount)
              + int(color[i:i + 2], 16) * amount)
        for i in (1, 3, 5)
    )
    return "#" + "".join(f"{channel:02x}" for channel in channels)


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

    def __init__(self, parent, on_select, on_open):
        super().__init__(parent, height=222, highlightthickness=0)
        self.on_select = on_select
        self.on_open = on_open
        self.palette = None
        self.rows = ()
        self.drawn_items = {}
        self.tool = "Read"
        self.selected = ""
        self.placeholder = ""
        self.pending = None
        self.label_font = font.nametofont("TkDefaultFont", root=self)
        self.title_font = font.Font(root=self, font=self.label_font)
        self.title_font.configure(weight="bold")
        self.bind("<Configure>", self.schedule_draw)
        self.bind("<Button-1>", self.click_tile)
        self.bind("<Double-1>", self.open_tile)

    def click_tile(self, event):
        tags = self.gettags("current")
        if tags and tags[0] in self.drawn_items:
            self.on_select(self.drawn_items[tags[0]].item)

    def open_tile(self, event):
        tags = self.gettags("current")
        if tags and tags[0] in self.drawn_items:
            row = self.drawn_items[tags[0]]
            if row.kind == "folder":
                self.on_open(row.item)

    def recolor(self, palette):
        self.palette = palette
        self.configure(background=palette["window"])
        self.schedule_draw()

    def show(self, rows, tool, selected, placeholder):
        self.rows = rows
        self.tool = tool
        self.selected = selected
        self.placeholder = placeholder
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
        if not self.palette or self.winfo_width() < 2:
            return

        width, height = self.winfo_width(), self.winfo_height()
        palette = self.palette
        if not self.rows:
            self.create_rectangle(
                3, 3, width - 3, height - 3, fill=palette["field"],
                outline=palette["border"], dash=(3, 3)
            )
            self.create_text(
                width / 2, height / 2, text=self.placeholder, width=width - 32,
                justify="center", fill=palette["muted"], font=self.label_font
            )
            return

        count = len(self.rows)
        columns = min(count, max(3, width // 126))
        lines = math.ceil(count / columns)
        tile_width = min(225, width / columns)
        tile_height = min(95, height / lines)

        for index, row in enumerate(self.rows):
            line, column = divmod(index, columns)
            x, y = column * tile_width + 3, line * tile_height + 3
            right, bottom = x + tile_width - 6, y + tile_height - 6
            key = decision_for(row.status, self.tool)
            color = decision_color(palette, key)
            selected = row.item == self.selected
            tag = f"tile{index}"
            self.drawn_items[tag] = row
            self.create_rectangle(
                x, y, right, bottom,
                fill=tinted(palette["field"], color, 0.24 if selected else 0.12),
                outline=palette["text"] if selected else color,
                width=2 if selected else 1, tags=tag
            )
            two_lines = tile_height >= 2 * self.label_font.metrics("linespace") + 8
            title_y = y + 12 if two_lines else (y + bottom) / 2
            self.draw_kind(row.kind, x + 9, title_y - 6, color, tag)
            self.create_text(
                x + 29, title_y, anchor="w", fill=palette["text"],
                text=self.fit(row.name, tile_width - 43, self.title_font),
                font=self.title_font, tags=tag
            )
            if two_lines:
                label = TILE_LABELS.get(key, DECISIONS[key])
                if row.status and row.status.mixed:
                    label += ", mixed"
                self.create_text(
                    x + 9, min(bottom - 9, title_y + 20), anchor="w", fill=color,
                    text=self.fit(label, tile_width - 24, self.label_font),
                    font=self.label_font, tags=tag
                )

    def draw_kind(self, kind, x, y, color, tag):
        if kind == "folder":
            self.create_line(
                x, y + 12, x, y + 2, x + 5, y + 2, x + 7, y + 4,
                x + 14, y + 4, x + 14, y + 12, x, y + 12,
                fill=color, tags=tag
            )
        elif kind == "link":
            self.create_line(
                x + 2, y + 11, x + 12, y + 1, x + 6, y + 1,
                x + 12, y + 1, x + 12, y + 7, fill=color, tags=tag
            )
        else:
            self.create_line(
                x + 2, y, x + 8, y, x + 12, y + 4, x + 12, y + 13,
                x + 2, y + 13, x + 2, y, fill=color, tags=tag
            )

class PermissionMap(ttk.Frame):
    """Keep the map, its keyboard-accessible list and explanation in sync."""

    def __init__(self, parent, on_open, on_explorer, on_inspect, on_choose,
                 on_path, on_parent, on_rules, on_waterfall):
        super().__init__(parent)
        self.on_open = on_open
        self.on_explorer = on_explorer
        self.on_inspect = on_inspect
        self.on_rules = on_rules
        self.on_waterfall = on_waterfall
        self.on_path = on_path
        self.folder = ""
        self.path = None
        self.listing = None
        self.selected = ""
        self.rows = []
        self.page = 0
        self.palette = None
        self.related = set()
        self.tool = tk.StringVar(self, "Read")
        self.filter = tk.StringVar(self, "All decisions")
        self.view = tk.StringVar(self, "Tiles")
        self.location = tk.StringVar(self)
        self.coverage = tk.StringVar(self)
        self.counts = tk.StringVar(self)
        self.range_text = tk.StringVar(self)
        self.sources = tk.StringVar(self)
        self.guide = tk.StringVar(self)
        self.details_title = tk.StringVar(self)
        self.create_controls(on_choose, on_parent)
        self.create_start(on_choose)
        self.create_content()

    def create_controls(self, on_choose, on_parent):
        header = self.header = ttk.Frame(self)
        self.choose = primary_button(
            header, text="Choose folder…", command=on_choose
        )
        self.choose.pack(side="left")
        self.locations = ttk.Menubutton(header, text="Locations ▾")
        self.locations.pack(side="left", padx=6)
        self.location_menu = tk.Menu(self.locations, tearoff=False)
        self.locations.configure(menu=self.location_menu)
        self.up = ttk.Button(header, text="Up one folder", command=on_parent)

        self.context = ttk.Frame(self)
        ttk.Label(self.context, textvariable=self.location,
                  style="Heading.TLabel").pack(anchor="w")
        ttk.Label(self.context, textvariable=self.sources,
                  style="Muted.TLabel").pack(anchor="w", pady=(2, 0))
        ttk.Label(self.context, textvariable=self.coverage,
                  style="Muted.TLabel").pack(anchor="w", pady=(2, 7))

    def create_start(self, on_choose):
        self.start = ttk.Frame(self, padding=28)
        card = ttk.Frame(self.start)
        card.place(relx=0.5, rely=0.4, anchor="center")
        ttk.Label(
            card, text="See what Claude can read or edit",
            style="Title.TLabel"
        ).pack()
        ttk.Label(
            card, text="See which saved Read and Edit rules apply to the items inside a folder.",
            style="Muted.TLabel", wraplength=390, justify="center"
        ).pack(pady=(7, 16))
        actions = ttk.Frame(card)
        actions.pack()
        self.start_choose = primary_button(
            actions, text="Choose folder…", command=on_choose
        )
        self.start_choose.pack(side="left", padx=(0, 8))
        self.start_shortcut = ttk.Button(actions)
        self.start_shortcut.pack(side="left")

    def set_locations(self, places):
        self.location_menu.delete(0, "end")
        for label, path in places:
            self.location_menu.add_command(
                label=label, command=lambda path=path: self.on_path(path)
            )
        if places:
            label, path = places[0]
            self.start_shortcut.configure(
                text=label, command=lambda: self.on_path(path)
            )

    def create_content(self):
        content = self.content = ttk.Frame(self)
        content.columnconfigure(0, weight=2, minsize=380, uniform="map")
        content.columnconfigure(1, weight=1, minsize=280, uniform="map")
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

        self.chooser = ttk.Combobox(
            controls, textvariable=self.filter, width=21, state="readonly",
            values=("All decisions", *DECISIONS.values())
        )
        self.chooser.pack(side="right")
        self.chooser.bind("<<ComboboxSelected>>", self.change_filter)

        self.bar = tk.Canvas(chart, height=12, highlightthickness=0)
        self.bar.pack(fill="x")
        self.bar.bind("<Configure>", self.draw_bar)
        self.bar.bind("<Button-1>", self.click_bar)
        counts = ttk.Label(chart, textvariable=self.counts, wraplength=360,
                           style="Muted.TLabel")
        counts.pack(fill="x", pady=(3, 4))
        counts.bind("<Configure>", lambda event: counts.configure(
            wraplength=event.width
        ))
        paging = ttk.Frame(chart)
        paging.pack(side="bottom", fill="x", pady=(6, 2))
        self.next = ttk.Button(paging, text="More items",
                               command=lambda: self.change_page(1))
        self.next.pack(side="right")
        self.previous = ttk.Button(paging, text="Previous items",
                                   command=lambda: self.change_page(-1))
        self.previous.pack(side="right", padx=(0, 5))
        for mode in ("Tiles", "List"):
            ttk.Radiobutton(
                paging, text=mode, value=mode, variable=self.view,
                style="Toolbutton", command=self.select_view
            ).pack(side="left", padx=(0, 4))
        ttk.Label(paging, textvariable=self.range_text).pack(side="left", padx=4)
        ttk.Label(chart, textvariable=self.guide, style="Muted.TLabel").pack(
            side="bottom", anchor="w", pady=(4, 0)
        )

        body = ttk.Frame(chart)
        body.pack(fill="both", expand=True)
        self.tiles = TileMap(body, self.select_tile, self.on_open)
        self.listing_frame = ttk.Frame(body)
        self.items = ttk.Treeview(
            self.listing_frame, columns=("kind", "decision"), selectmode="browse",
            height=4
        )
        self.items.heading("#0", text="Name", anchor="w")
        self.items.heading("kind", text="Type", anchor="w")
        self.items.heading("decision", text="Decision", anchor="w")
        self.items.column("#0", width=205, minwidth=115)
        self.items.column("kind", width=68, minwidth=65, stretch=False)
        self.items.column("decision", width=185, minwidth=155, stretch=False)
        scroll = ttk.Scrollbar(self.listing_frame, command=self.items.yview)
        self.items.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.items.pack(side="left", fill="both", expand=True)
        self.items.bind("<<TreeviewSelect>>", self.select_row)
        self.items.bind("<Return>", lambda event: self.open_selected())
        self.items.bind("<Double-1>", self.open_row)

        panel = ttk.Frame(content, padding=(10, 0, 0, 0))
        panel.grid(row=0, column=1, sticky="nsew")
        ttk.Label(panel, textvariable=self.details_title,
                  style="Heading.TLabel").pack(anchor="w", pady=(0, 6))
        actions = ttk.Frame(panel)
        actions.pack(side="bottom", fill="x")
        self.open = ttk.Button(actions, text="Open folder",
                               command=self.open_selected)
        self.open.pack(fill="x", pady=(5, 0))
        self.trace = ttk.Button(
            actions, text="Trace in Waterfall",
            command=lambda: self.on_waterfall(self.selected or self.folder)
        )
        self.trace.pack(fill="x", pady=(5, 0))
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
        self.details.tag_configure("heading", font=self.tiles.title_font)
        self.select_view()

    def select_view(self):
        if self.view.get() == "List":
            self.tiles.pack_forget()
            self.listing_frame.pack(fill="both", expand=True)
        else:
            self.listing_frame.pack_forget()
            self.tiles.pack(fill="both", expand=True)
        self.update_guide()

    def update_guide(self):
        if not self.rows:
            self.guide.set("")
        elif self.view.get() == "List":
            self.guide.set("Select an item for details. Press Enter to open a folder.")
        else:
            self.guide.set("Select a tile for details. Double-click a folder to open it.")

    def recolor(self, palette):
        self.palette = palette
        self.bar.configure(background=palette["window"])
        self.draw_bar()

    def show(self, folder, path, rows, listing, sources, problems):
        if folder != self.folder:
            self.page = 0
            self.selected = ""
            self.filter.set("All decisions")

        self.folder, self.path, self.rows = folder, path, rows
        self.listing = listing
        self.incomplete = bool(problems)
        if path:
            self.start.pack_forget()
            if not self.content.winfo_manager():
                self.header.pack(fill="x", pady=(0, 8))
                self.up.pack(side="left")
                self.context.pack(fill="x")
                self.content.pack(fill="both", expand=True)
            self.up.state(["!disabled" if path != path.parent else "disabled"])
        else:
            self.header.pack_forget()
            self.context.pack_forget()
            self.content.pack_forget()
            self.start.pack(fill="both", expand=True)
        self.location.set(shorten(str(path), 92) if path else "")
        loaded = count_of(len(rows), "loaded item")
        coverage = {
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
        for key in DECISIONS:
            if not counts[key]:
                continue
            right = left + width * counts[key] / len(self.rows)
            color = decision_color(self.palette, key)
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
        summary = "   ·   ".join(
            f"{label} {count}" for key, label in DECISIONS.items()
            if (count := counts[key])
        )
        self.chooser.state(["!disabled" if self.rows else "disabled"])
        self.update_guide()
        if counts["default"] and not self.incomplete:
            if counts["default"] == len(self.rows):
                summary = "No saved rule matches these items. Claude’s permission mode decides."
            else:
                summary += "   ·   Blue means the permission mode decides"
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
                              values=(row.kind.capitalize(), row_label(row, tool)),
                              tags=(key,))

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
        placeholder = ""
        if self.listing == "inaccessible":
            placeholder = "Choose another folder or go up one level."
        elif self.rows:
            placeholder = "No items match this filter. Try All decisions."
        else:
            placeholder = "There are no files or folders here."
        self.tiles.show(self.visible_rows, self.tool.get(), self.selected, placeholder)
        item = self.selected or self.folder
        text, self.related = self.on_inspect(item) if item else (
            "", set()
        )
        row = next((row for row in self.visible_rows if row.item == self.selected),
                   None)
        if row:
            self.details_title.set(shorten(row.name, 38))
        elif self.path:
            name = self.path.name or str(self.path)
            self.details_title.set(f"Folder details · {shorten(name, 29)}")
        self.details.configure(state="normal")
        self.details.delete("1.0", "end")
        for line in text.splitlines():
            tag = "heading" if line.startswith(("Read files ·", "Edit files ·")) else ""
            self.details.insert("end", line + "\n", tag)
        self.details.configure(state="disabled")
        self.open.state(["!disabled" if row and row.kind == "folder" else "disabled"])
        self.trace.state(["!disabled" if item else "disabled"])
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
