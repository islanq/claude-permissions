"""I made a mistake.

Facts come from the topic "Getting started" in claude_help.py.
"""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).parents[1]))

from demo import SIZE, VOICE, tell  # noqa: E402

url, size, voice, offline = "page.html", SIZE, VOICE, True

lines = {
    "oops": "Oops. Sam blocked the wrong folder, and now Claude can't see the photos.",
    "calm": "Don't panic. A rule is only a sign on the door. The photos were never touched.",
    "list": "Open Current permissions, and pick the rule.",
    "remove": "Press Remove selected rules, check it, and save.",
    "fixed": "And the red is gone.",
    "copy": "The app also keeps a copy of your settings before every save, just in case.",
    "end": "So relax. Signs can come down again.",
}


def pick(demo):
    demo.wait(.4)
    demo.click("1-files", "rules tab", "2-rules")
    demo.wait(.6)
    demo.click("2-rules", "rule", "3-selected", x=90)
    demo.run("camera(1.024, 0, 170)")


def remove(demo):
    demo.wait(.4)
    demo.click("3-selected", "remove", "4-review")
    demo.wait(1)
    demo.click("4-review", "save")
    demo.wait(.3)


def fixed(demo):
    demo.leave()
    demo.wait(.8)
    demo.point_out("5-fixed", "photos")
    demo.wait(1)


scene = tell(Path(__file__).parent, lines, {"list": pick, "remove": remove, "fixed": fixed})
