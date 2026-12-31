"""I locked everything, and Claude broke.

Facts come from the topic "Claude's own files" in claude_help.py.
"""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).parents[1]))

from demo import SIZE, VOICE, tell  # noqa: E402

url, size, voice, offline = "page.html", SIZE, VOICE, True

lines = {
    "lock": "Sam blocks the whole drive, just to be safe.",
    "lost": "But now, Claude can't find its own things!",
    "drawer": "Its skills and memory live in Sam's user folder. That got locked, too.",
    "allow": "And a green sign won't help. Keep out always wins.",
    "menu": "Here's the fix: Permissions, then Apply recommended Claude access.",
    "review": "It takes down the big block. Your login and keys stay locked. Then save.",
    "fence": "Now Claude can read the project and its own things, but not the rest.",
    "end": "Don't lock the whole house. Put up a fence.",
}


def menu(demo):
    demo.wait(.9)
    demo.click("1-app", "Permissions", "2-menu")
    demo.wait(1)
    demo.click("2-menu", "Apply recommended", "3-review", seconds=.6)


def review(demo):
    demo.wait(1.6)
    demo.run("halo('3-review', 16, 268, 870, 76)")
    demo.wait(1.7)
    demo.click("3-review", "save")
    demo.wait(.3)


scene = tell(Path(__file__).parent, lines, {"menu": menu, "review": review})
