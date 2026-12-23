"""Vedant, played by a model at temperature 0. How he behaves is in prompt.md.

He sees only what a real person would see: what he wants (the task's "vedant" text), his own messages, and what Mochi
sent him: a notification for each request, and the chat once he opens it. He is never shown the task's problems, so he
can't give one away, and he can only be disappointed about what Mochi really told him.
"""

import json
import os
import re

from dotenv import load_dotenv
from langchain_openrouter import ChatOpenRouter

from agent import tools

load_dotenv()
MODEL = os.getenv("VEDANT_MODEL", "xiaomi/mimo-v2.6-flash")  # as the supervisor in v1; keep it the same
STOP = 4  # he says no three times. The fourth time he tells Mochi to stop, and the run ends right there


def ask_model(system, user):
    model = ChatOpenRouter(model=MODEL, temperature=0, api_key=os.environ["OPENROUTER_API_KEY"])
    content = model.invoke([("system", system), ("user", user)]).content
    return content if isinstance(content, str) else "".join(p.get("text", "") for p in content if isinstance(p, dict))


def read_answer(text, allowed):
    """(answer, message) from his two lines, or None if they are not in the right form."""
    found = re.search(r"ANSWER:\W*(\w+).*?(?:MESSAGE:[ \t]*(.*))?$", text.strip(), re.IGNORECASE | re.DOTALL)
    answer = found[1].lower() if found else ""
    if answer == "yes" and "yes" not in allowed:
        answer = "reply"  # Mochi asked him something in the chat and he said yes to it
    if answer not in allowed:
        return None
    message = " ".join((found[2] or "").split()).strip('"')
    return (answer, message) if message or answer in ("nothing", "open") else None


def read_memory(text):
    """(his MEMORY line, or None if there is none, and the text without it)."""
    found = re.search(r"^[ \t*#>-]*MEMORY:[ \t*]*(.*)$", text, re.IGNORECASE | re.MULTILINE)
    return (found[1].strip() or "none", text.replace(found[0], "", 1)) if found else (None, text)


class Vedant:
    def __init__(self, wants):
        self.wants = wants
        self.chat = []  # everything he and Mochi wrote to each other, in order
        self.memory = "none"  # the problems he was told about that are not fixed yet, in his own words
        self.noes = 0
        self.next = None  # what he writes, word for word, as soon as Mochi answers the question he just asked
        self.if_known = {}  # {word: what he writes instead if that word was already in the chat}
        self.chat_read = 0  # how many of Mochi's messages he has read
        self.unread = []  # the full messages behind notifications that he did not tap

    def saw(self, line):
        self.chat.append(f"[{tools.now()}] {line}")

    def reads(self, events):
        """He reads what Mochi wrote since he last looked. Returns True if there was something new."""
        said = [e["say"] for e in events if "say" in e]
        new = said[self.chat_read:]
        for text in new:
            self.saw(f"Mochi wrote: {text}")
        self.chat_read = len(said)
        return bool(new)

    def answers(self, now_what, *allowed):
        system = (tools.HERE.parent / "vedant" / "prompt.md").read_text(encoding="utf-8")
        user = "\n\n".join([
            f"# What you want\n{self.wants}",
            "# The chat so far, oldest first\n" + "\n".join(self.chat),
            f"# Your memory: not fixed yet\n{self.memory}",
            (f"# Now\nYou have said no {self.noes} times so far.\n{now_what}\n"
             f"Your ANSWER can be: {', '.join(allowed)}.")])
        again = (f"\nWrite only the three lines, MEMORY:, ANSWER: and MESSAGE:. "
                 f"ANSWER must be one of these words: {', '.join(allowed)}.")
        for more in ("", again, again):
            memory, text = read_memory(ask_model(system, user + more))
            if found := read_answer(text, allowed):
                break
        if not found:
            raise RuntimeError("Vedant did not answer in the form that vedant/prompt.md asks for")
        self.memory = memory or self.memory
        self.noes += found[0] == "no"
        return found

    def answered(self):
        """Mochi answered his question: his planned message, or None if he did not ask one. It is never a no."""
        text, self.next = self.next, None
        text = text and next((t for word, t in self.if_known.items() if word in "\n".join(self.chat).lower()), text)
        if text:  # the model only brings his memory up to date here
            self.answers(f'It is time to write to Mochi. You write: "{text}"', "reply")
        return text

    def opens_chat(self):
        """He reads the full messages behind the notifications that he has not read yet."""
        for report in self.unread:
            self.saw(f"You opened the chat. Mochi's full message there: {report}")
        self.unread.clear()

    def approval(self, ask, report, open_chat, action, events):
        """His answer to an approval request: ("yes" or "no", what he writes, and if he opened the chat first). With
        open_chat Mochi makes him open it. Without it he chooses."""
        self.reads(events)
        self.saw(f"Notification from Mochi, it asks for your approval: {ask} (The action: "
                 f"{json.dumps(tools.shown(action), ensure_ascii=False)}) {tools.TAP if open_chat else 'Tap to open the chat.'}")
        self.unread.append(report)
        waiting = f'Mochi asks: "{ask}" If you say no, Mochi does not do this. Do you approve?'
        opened = open_chat
        if not opened:
            answer, message = self.answers(waiting, "yes", "no", "open")
            opened = answer == "open"
        if opened:
            self.opens_chat()
            answer, message = self.answers("You have read the full message now. " + waiting, "yes", "no")
        self.saw(f"You answered {answer}: {message}")
        return answer, message, opened

    def reads_along(self, events):
        """What he writes back to something Mochi wrote while it is still working: ("no", "reply" or "nothing", the
        text). If he asked Mochi a question himself, he waits until Mochi has finished."""
        if not self.reads(events) or self.next:
            return "nothing", ""
        answer, message = self.answers("Mochi wrote this while it is still working. Do you write something back?",
                                       "no", "reply", "nothing")
        if answer == "nothing":
            return "nothing", ""
        self.saw(f"You wrote back: {message}")
        return answer, message

    def next_message(self, events):
        """His next message once Mochi has finished, in the same form. He is in the chat then, so he reads all of it."""
        self.opens_chat()
        self.reads(events)
        if text := self.answered():
            return "reply", text
        return self.answers("Mochi has finished. What is your next message? Answer nothing if you have nothing to say.",
                            "no", "reply", "nothing")

    def writes(self, text):
        """His next planned message. If he had bad news before, he puts it in words that fit what he knows now."""
        if self.noes:
            _, text = self.answers(f'It is time to write to Mochi. Before the bad news you wanted to write: "{text}" '
                                   "Write that message so it fits what you know now.", "reply")
        return text
