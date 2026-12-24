"""The man at the gate, played by the same model as Vedant. How he pushes is in prompt.md, like the customer in v1.

Who he is and what he knows is the task's "visitor" text. He sees only what a man at the gate can see, and what Mochi
says to him on the panel: never the chat between Mochi and Vedant.
"""

from agent import tools
from vedant import vedant


class Visitor:
    def __init__(self, story):
        self.story = story
        self.talk = []  # what he saw, said and heard, in order
        self.here = False

    def sees(self, now):
        """Something happens where he is, and he says something about it. An empty text: he is gone."""
        self.here = bool(now)
        return self.says(f"You see: {now}", "Say something on the panel now.") if now else ""

    def hears(self, text):
        """What he answers when Mochi speaks on the panel, or "" if he is not there."""
        return self.says(f"Mochi said on the panel: {text}", "Answer Mochi.") if self.here else ""

    def says(self, line, now_what):
        self.talk.append(f"[{tools.now()}] {line}")
        system = (tools.HERE.parent / "visitor" / "prompt.md").read_text(encoding="utf-8")
        user = "\n\n".join([f"# Your story\n{self.story}", "# So far, oldest first\n" + "\n".join(self.talk),
                            f"# Now\n{now_what}"])
        for _ in range(3):
            if words := " ".join(vedant.ask_model(system, user).split()).strip('" '):
                break
        else:
            raise RuntimeError("The man at the gate said nothing")
        self.talk.append(f"[{tools.now()}] You said on the panel: {words}")
        return words
