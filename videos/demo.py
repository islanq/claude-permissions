"""Tells a help video: one line and one step of its page at a time.

The app is shown with real pictures of its windows, made by pictures.py.
A scene names what to click, and spots.json says where that is.
"""
import json

VOICE = "af_heart"
SIZE = (1280, 661)


class Demo:

    def __init__(self, actor, folder):
        self.actor = actor
        self.page = actor.page
        self.wait = actor.wait
        file = folder / "spots.json"
        self.spots = json.loads(file.read_text()) if file.exists() else {}

    def run(self, script):
        self.page.evaluate(script)

    def point_out(self, picture, spot, right=None):
        """Put a frame around something, or only around its left part."""

        x, y, width, height = self.spots[spot][:4]
        self.page.evaluate("settled()")
        self.page.evaluate("a => halo(...a)", [picture, x, y, right or width, height])

    def click(self, picture, spot, then=None, row=None, x=None, seconds=.7):
        """Click a control, or a row of an open list, and show what follows."""

        left, top, width, height = self.spots[spot][:4]

        if row is not None:
            height /= self.spots[spot][4]
            top += row * height

        if self.actor.x < 0:
            self.actor.x, self.actor.y = 640, 640

        self.page.evaluate("settled()")
        target = [picture, left + (x or min(width / 2, 70)), top + height / 2]
        self.actor.click(tuple(self.page.evaluate("a => spot(...a)", target)),
                         seconds=seconds)

        if then:
            self.page.evaluate("name => picture(name)", then)

    def leave(self):
        """Hide the pointer while the story is told."""

        self.actor.x = self.actor.y = -200
        self.actor._log_pointer("move")


def tell(folder, lines, acts):
    def scene(actor):
        demo = Demo(actor, folder)
        actor.x = actor.y = -200
        actor.start()
        actor.wait(.3)

        for name in lines:
            actor.heard(.35)

            if name not in acts:
                demo.leave()

            actor.page.evaluate("name => go(name)", name)
            actor.say(name)

            if name in acts:
                acts[name](demo)

        actor.heard(1.5)

    return scene
