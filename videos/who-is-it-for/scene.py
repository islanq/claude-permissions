"""Who is this rule for? One small story, then the same thing in the app.

Facts come from the topic "Settings files" in claude_help.py. The app's
pictures are real windows with made-up folders. Nothing was saved.
"""
import json

from pathlib import Path

HERE = Path(__file__).parent
SPOTS = json.loads((HERE / "spots.json").read_text())

voice = "af_heart"
url = "page.html"
size = (1280, 661)
offline = True

lines = {
    "sam": "Sam has a private folder, and tells Claude: keep out.",
    "mate": "The next day, a teammate's Claude walks right in. Did the rule break?",
    "personal": "Nope! Sam's rule was personal. It only works for Sam.",
    "three": "So for every rule, the app needs to know: who is it for? There are just three answers.",
    "just": "Personal is just you, in this project.",
    "team": "Shared is everyone on the project.",
    "global": "And global is just you, in all of your projects.",
    "menu": "Let's fix Sam's rule. Open the scope menu, and pick Shared.",
    "words": "Now the big words at the top say who it's for: everyone on this project.",
    "folder": "Next, check the folder, choose Block, and press the blue button.",
    "save": "Read it once more, and save.",
    "team2": "Once the team gets the updated project, everybody's Claude keeps out.",
    "end": "That's it. Before you save, just ask: who is this for?",
}


def scene(actor):
    page = actor.page

    def step(name):
        actor.heard(.45)
        page.evaluate("name => go(name)", name)
        actor.say(name)

    def click(name, picture, then=None, row=None, seconds=.8):
        """Click the middle of a control, or a row of an open menu."""
        x, y, w, h = SPOTS[name][:4]
        if row is not None:
            h /= SPOTS[name][4]
            y += row * h
        x += 28 + 20 if name == "private" else min(w / 2, 60)
        actor.click(tuple(page.evaluate("a => spot(...a)", [picture, x, y + h / 2])), seconds=seconds)
        if then:
            page.evaluate("name => show(name)", then)

    actor.x = actor.y = -200  # no pointer during the story
    actor.start()
    actor.wait(.4)

    for name in list(lines)[:7]:
        step(name)

    step("menu")
    actor.wait(1.2)
    actor.x, actor.y = 640, 600
    click("scope", "1-personal", "2-menu")
    actor.wait(.7)
    click("2-menu", "2-menu", "3-shared", row=2, seconds=.5)
    step("words")
    step("folder")
    actor.wait(1)
    click("private", "3-shared", "4-checked")
    actor.wait(.2)
    click("read", "4-checked", "5-choices")
    actor.wait(.3)
    click("5-choices", "5-choices", "6-block", row=4, seconds=.4)
    page.evaluate("camera(1.024, 0, 175)")
    actor.wait(1)
    click("apply", "6-block")
    step("save")
    actor.wait(1.2)
    x, y, w, h = SPOTS["review Save changes"]
    actor.click((234 + (x + w / 2) * 812 / 920, 12 + (y + h / 2) * 636 / 720), seconds=.9)
    actor.wait(.5)
    actor.x = actor.y = -200
    actor._log_pointer("move")
    step("team2")
    step("end")
    actor.heard(1.8)
