"""What if there is no rule?

Facts come from the topic "Permission modes" and the modes in claude_settings.py in claude_help.py.
"""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).parents[1]))

from demo import SIZE, VOICE, tell  # noqa: E402

url, size, voice, offline = "page.html", SIZE, VOICE, True

lines = {
    "door": "This door has no sign at all. So what does Claude do?",
    "rule": "It follows the permission mode. That's the house rule for doors without signs.",
    "manual": "Manual means: ask me first.",
    "accept": "Accept edits means: go ahead, change my project files.",
    "plan": "And Plan means: show me your plan, then wait for my yes.",
    "red": "But in every mode, keep out still means keep out.",
    "menu": "To choose, open Settings, then General Claude settings.",
    "pick": "Pick the mode for new sessions. The line below says what it does. Then review, and save.",
    "end": "No sign? Then the mode decides.",
}


def menu(demo):
    demo.wait(.6)
    demo.click("1-app", "Settings", "2-menu")
    demo.wait(.7)
    demo.click("2-menu", "General Claude", "3-general", seconds=.4)


def pick(demo):
    demo.click("3-general", "mode", "4-modes")
    demo.wait(.4)
    demo.click("4-modes", "4-modes", "5-plan", row=3, seconds=.4)
    demo.run("halo('5-plan', 34, 462, 440, 24)")
    demo.wait(1.6)
    demo.click("5-plan", "review")


scene = tell(Path(__file__).parent, lines, {"menu": menu, "pick": pick})
