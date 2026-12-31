"""The app's own icon, marks and controls, drawn in code.

Everything is made of rounded shapes with smooth edges and becomes a PNG,
which Tk can show with real transparency. No image files are needed.

The app's sign is three bars that reach further and further: Blocked, Asks
first and Allowed. The same bars mark rules in the lists.
"""

import math
import struct
import zlib

from collections import namedtuple


# Sizes for the title bar, the taskbar and Alt+Tab.
WINDOW_SIZES = (16, 24, 32, 48, 64)

# How far each bar reaches, as a part of the whole width.
REACH = {"deny": 0.3, "ask": 0.6, "allow": 1}

ICON_TILE = "#1F2227"
ICON_COLORS = {"deny": "#FF8A80", "ask": "#F2C14E", "allow": "#6FD69B"}

Box = namedtuple("Box", "x y width height radius color")

# A line through several points, with round ends.
Stroke = namedtuple("Stroke", "points thickness color")


def draw(width, height, shapes):
    """Return a PNG with the shapes on a transparent background."""

    rows = bytearray()

    for y in range(height):
        rows.append(0)      # Each PNG row starts with its filter type.

        for x in range(width):
            rows += _pixel(x + 0.5, y + 0.5, shapes)

    header = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)

    return b"\x89PNG\r\n\x1a\n" + b"".join(
        struct.pack(">I", len(data)) + name + data
        + struct.pack(">I", zlib.crc32(name + data))
        for name, data in (
            (b"IHDR", header), (b"IDAT", zlib.compress(bytes(rows))),
            (b"IEND", b"")
        )
    )


def _pixel(x, y, shapes):
    red = green = blue = alpha = 0.0

    for shape in shapes:
        # Pixels less than half a pixel from the edge are partly covered.
        cover = min(max(0.5 - _distance(x, y, shape), 0), 1)

        if cover:
            rest = 1 - cover
            r, g, b = (int(shape.color[i:i + 2], 16) for i in (1, 3, 5))
            red = r * cover + red * rest
            green = g * cover + green * rest
            blue = b * cover + blue * rest
            alpha = cover + alpha * rest

    if not alpha:
        return bytes(4)

    return bytes(
        round(value) for value in
        (red / alpha, green / alpha, blue / alpha, alpha * 255)
    )


def _distance(x, y, shape):
    """Return the distance to the edge of a shape, negative inside it."""

    if isinstance(shape, Stroke):
        return min(
            _line_distance(x, y, *start, *end)
            for start, end in zip(shape.points, shape.points[1:])
        ) - shape.thickness / 2

    dx = abs(x - shape.x - shape.width / 2) - shape.width / 2 + shape.radius
    dy = abs(y - shape.y - shape.height / 2) - shape.height / 2 + shape.radius

    return (
        math.hypot(max(dx, 0), max(dy, 0)) + min(max(dx, dy), 0)
        - shape.radius
    )


def _line_distance(x, y, x1, y1, x2, y2):
    dx, dy = x2 - x1, y2 - y1
    along = ((x - x1) * dx + (y - y1) * dy) / (dx * dx + dy * dy)
    along = min(max(along, 0), 1)
    return math.hypot(x - x1 - along * dx, y - y1 - along * dy)


def app_icon(size):
    """Three bars that reach further and further, on a dark tile."""

    unit = size / 16
    shapes = [Box(0, 0, size, size, 3.5 * unit, ICON_TILE)]

    # Whole pixels keep the bars sharp in the title bar.
    left, thick, step = round(3 * unit), round(2 * unit), round(4 * unit)
    top = (size - 2 * step - thick) // 2

    for row, (action, reach) in enumerate(REACH.items()):
        shapes.append(Box(
            left, top + row * step, round((size - 2 * left) * reach), thick,
            thick / 2, ICON_COLORS[action]
        ))

    return draw(size, size, shapes)


def access_mark(action, palette):
    """One bar of the app's icon. Its length shows the access."""

    # The extra width separates the mark from the label.
    return draw(24, 12, [
        Box(0, 4, 18, 4, 2, palette["border"]),
        Box(0, 4, round(18 * REACH[action]), 4, 2, palette[action])
    ])


def check_box(palette, checked, enabled=True, gap=5):
    """A check box, with a transparent gap to separate it from the label."""

    size = 15
    edge, fill, tick = _control_colors(palette, checked, enabled)
    shapes = [
        Box(0, 0, size, size, 3.5, edge),
        Box(1, 1, size - 2, size - 2, 2.5, fill)
    ]

    if checked:
        shapes.append(Stroke(((3.8, 7.8), (6.4, 10.4), (11.2, 4.9)), 1.7, tick))

    return draw(size + gap, size, shapes)


def radio_button(palette, chosen, enabled=True, gap=5):
    size = 15
    edge, fill, dot = _control_colors(palette, chosen, enabled)
    shapes = [
        Box(0, 0, size, size, size / 2, edge),
        Box(1, 1, size - 2, size - 2, size / 2 - 1, fill)
    ]

    if chosen:
        shapes.append(Box(4.5, 4.5, 6, 6, 3, dot))

    return draw(size + gap, size, shapes)


def _control_colors(palette, on, enabled):
    """Return the colors of the edge, the inside and the tick or dot."""

    if not enabled:
        return palette["border"], palette["window"], palette["muted"]

    if on:
        return (
            palette["selected_text"] if palette["dark"]
            else palette["selected"],
            palette["selected"], palette["selected_text"]
        )

    return palette["edge"], palette["field"], palette["field"]
