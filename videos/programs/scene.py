"""Can a program get past my rules?

Facts come from the topics "What rules do not cover" and "General Claude settings" in claude_help.py.
"""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).parents[1]))

from demo import SIZE, VOICE, tell  # noqa: E402

url, size, voice, offline = "page.html", SIZE, VOICE, True

lines = {
    "stays": "Claude sees the keep out sign, and stays out. Good!",
    "runs": "But Claude can also start a program. And programs don't read signs.",
    "why": "Rules cover Claude's own file tools, and the file commands it knows. Not every program.",
    "walls": "To stop programs, you need walls. That's called a sandbox.",
    "app": ("It's in the general settings. It works on Linux, Mac, and W S L 2, but not directly on Windows.",
            "It's in the general settings. It works on Linux, Mac and WSL2, but not directly on Windows."),
    "secrets": "So don't count on signs alone to guard real secrets.",
    "end": "Signs are for Claude. Walls are for programs.",
}


def app(demo):
    demo.leave()
    demo.wait(.6)
    demo.run("halo('1-general', 16, 380, 744, 48)")


scene = tell(Path(__file__).parent, lines, {"app": app})
