"""What do the colors mean?

Facts come from the topic "Colors in the file tree" in claude_help.py.
"""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).parents[1]))

from demo import SIZE, VOICE, tell  # noqa: E402

url, size, voice, offline = "page.html", SIZE, VOICE, True

lines = {
    "doors": "Sam's project has lots of folders. Which ones can Claude open?",
    "paint": "No need to check them one by one. The app colors the names.",
    "red": "Red: keep out.",
    "yellow": "Yellow: knock first.",
    "green": "Green: come on in.",
    "none": "No color? No rule covers all of it, so Claude's mode decides.",
    "words": "The words say more. Edits blocked means: look, but don't touch.",
    "inside": "And rules inside means that some things in there have their own signs.",
    "end": "So look at the colors first, then click.",
}


def show(name, later=0):
    def act(demo):
        demo.wait(later)
        demo.point_out("1-files", name)

    return act


scene = tell(Path(__file__).parent, lines, {
    "red": show("backups", .8), "yellow": show("exports"),
    "green": show("README.md"), "none": show("photos"), "words": show("docs"),
    "inside": show("src")
})
