"""Look, but don't touch.

Facts come from the topic "Which rule wins" in claude_help.py.
"""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).parents[1]))

from demo import SIZE, VOICE, tell  # noqa: E402

url, size, voice, offline = "page.html", SIZE, VOICE, True

lines = {
    "notes": "You want Claude to read your notes, but never change them.",
    "locks": "Good news: looking and touching have separate locks.",
    "touch": "Lock touching, and Claude can still look.",
    "both": "But lock looking, and touching is locked too.",
    "press": "In the app, check the folder, press Block edits, and then the blue button.",
    "save": "Edit files: blocked. That's what we want, so save.",
    "done": "Now it says Edits blocked, right beside the name.",
    "end": "Look, but don't touch!",
}


def press(demo):
    demo.wait(.5)
    demo.click("1-files", "notes", "2-checked", x=48)
    demo.wait(.3)
    demo.click("2-checked", "block edits", "3-preset")
    demo.wait(.5)
    demo.click("3-preset", "apply", "4-review", x=300)


def save(demo):
    demo.run("halo('4-review', 516, 126, 252, 24)")
    demo.wait(1.8)
    demo.click("4-review", "save")
    demo.wait(.3)


def done(demo):
    demo.leave()
    demo.wait(.9)
    demo.point_out("5-saved", "saved")


scene = tell(Path(__file__).parent, lines, {"press": press, "save": save, "done": done})
