"""Why is my allow ignored?

Facts come from the topic "Which rule wins" in claude_help.py.
"""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).parents[1]))

from demo import SIZE, VOICE, tell  # noqa: E402

url, size, voice, offline = "page.html", SIZE, VOICE, True

lines = {
    "sam": "Sam blocks a whole drive, but allows one folder on it: Photos.",
    "stuck": "Claude still won't open Photos. Why not?",
    "why": "Because keep out always wins. The front door is shut, so Claude never reaches the rooms behind it.",
    "look": "The app spots this. Open Current permissions: this rule has no effect, and here's what blocks it.",
    "remove": "So take down the big block. Pick it, remove it, and save.",
    "small": "Then block only what's really private.",
    "end": "Block small, not big.",
}


def look(demo):
    demo.wait(.9)
    demo.click("1-files", "rules tab", "2-rules")
    demo.wait(.5)
    demo.run("camera(1.024, 0, 60)")
    demo.point_out("2-rules", "allow")


def remove(demo):
    demo.run("mark()")
    demo.wait(.9)
    demo.click("2-rules", "block", "3-selected", x=60)
    demo.run("camera(1.024, 0, 170)")
    demo.wait(.9)
    demo.click("3-selected", "remove", "4-review")
    demo.wait(.9)
    demo.click("4-review", "save")
    demo.wait(.3)


scene = tell(Path(__file__).parent, lines, {"look": look, "remove": remove})
