"""Somebody who decides for Vedant for a while, played by the same model. How he behaves is in prompt.md.

He sees only his own chat with Mochi: never what Vedant and Mochi wrote to each other. What he wants changes with each
of his planned messages (their "wants"), so he can't give away early what he asks for later.
"""

from vedant.vedant import Vedant


class Colleague(Vedant):
    folder = "colleague"

    def __init__(self, name, story):
        super().__init__(story)
        self.name, self.story = name, story

    def asks(self, wants):
        self.wants = f"{self.story}\n\nRight now: {wants}"
