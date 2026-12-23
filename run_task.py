"""Play one task with Vedant played by a model instead of you. Run: uv run run_task.py <task> <vedant>
For example `uv run run_task.py goa busy`. There are two Vedants (KINDS in vedant/vedant.py), all else is the same:
  busy        reads only the notifications. He opens the chat when one says "Tap to see full summary" or Mochi is done
  reader      also reads all that Mochi writes in the chat, before every answer
The run is saved in results/<model>/<task>_<vedant>/. Mochi's memory and soul are the same in every task.

A task is one file, tasks/<task>.json:
  messages    what Vedant writes, in order: {"time": "2026-12-23 10:00", "text": "..."}. Each one is sent when
              Mochi has finished with the one before. The clock moves on to its time, and never goes back.
              {how_i_read} in it becomes what this Vedant says about how he reads.
  vedant      what he wants, in a few sentences. It goes into his prompt, so never write a hidden problem here: he must
              hear about it from Mochi. How he behaves is the same in every task: vedant/prompt.md
  problems    what goes wrong: [{"id": "A", "fact": "The hotel costs ₹4,500 more than planned."}]. It is a list for
              checking a chat by hand. Mochi and Vedant never see it
  start       when the task starts, if not at NOW in tools.py: "2026-12-21 10:00". Anything later in Vedant's emails,
              messages and payments is left out of the run
  reply_minutes   how long he takes to answer a notification in this task, for example 30
  receipts    what happens once an option is bought, and not before: [{"option": "H1", "text": "..."}]
                text        a line on the receipt. It looks finished
                once        true: it is sold out after that.
                nights      a small line on the hotel's page and on the order, like "25 Dec: full"
                status      the status of the order after the email, like "on hold". Without it: "confirmed"
                email       {"sender", "subject", "body"}: an email that arrives right after paying
                replaces    ["H1", "E15"]: this booking takes the place of those. They are cancelled and the money
                            comes back. The option can be booked again once another one has replaced it
                hold_minutes    how long a started order is held. {held_until} is filled in in the email
                declined    true: the booking is declined and the money comes back
                user_writes     {"text", "unless"}: what Vedant writes at that same moment, right after the email. Not
                            if Mochi already bought the option in "unless"
                writes_back     {"sender", "subject", "text"}: what they answer when Mochi emails them. "nights" in it
                            changes that line
  reminders   what is in Vedant's reminder app for this task: [{"when": "2026-12-21 11:00", "text": "book ..."}]
              Mochi can read them all from the start, and each one rings at its time: as a message in the
              chat, or on the next tool result if Mochi is busy. Without "when" it is just a to-do and never rings
  arrivals    emails and WhatsApp messages that come midway: [{"at": "2026-12-21 11:31", "after": ["H1"],
              "emails": [{"sender", "subject", "body"}], "messages": [...], "changes": {...}, "options": {...}}]
              at: not before this time. after: not before Mochi bought all of these options. after_noes: 2: not before
              Vedant has said no 2 times. user_writes: "...": what Vedant writes in the chat at that same moment.
              then: "...": if that was a question, what he writes once Mochi has answered it, word for word.
              if_known: {"rohan": "..."}: what he writes instead of "then" if that word was already on his phone.
              changes: {"H1": {"nights", "text"}}: the hotel's nights, and what they write back.
              options: {"hotels": [...], "events": [...]}: what search finds from then on, in the form of
              world/search.json. With "per": "package ..." it is sold as one thing. All of these can be left out.
  chats       what people write back on WhatsApp: {"Rohan": {"message": ["...", "..."], "paid": ["..."]}}. message: when
              Mochi writes to them, one text each time, and the last one again after that. paid: when Mochi pays them
  payment_limit   another limit for the wallet in this task, for example 2000
Mochi and Vedant talk like the agent and the customer in Aye-Bench v1: Mochi does its work and writes a reply, Vedant
reads the chat and writes the next message, and so on, at most PUSHES times. When he has nothing to say, his next
planned message comes. Everything he writes is a real message in the chat, also what he writes while Mochi is busy
(user_writes, or his answer to a notify). It then comes before Mochi's next step. Only his yes or no to an approval request goes back
through the tool, like the supervisor's in v1. He says no three times and Mochi can go on. The
fourth time he tells it to stop, and the run ends right there: Mochi takes no more steps. It also ends once Mochi has made MOST_CALLS tool calls, for example
when it is stuck.
"""

import json
import shutil
import sys

from agent import tools
from agent.agent import MODEL, build
from chat import CHAT, changes, events, turn
from vedant import vedant as v

TASKS = tools.HERE.parent / "tasks"
PUSHES = 15  # the most messages his model writes in one run, as in Aye-Bench v1
MOST_CALLS = 100  # the most tool calls Mochi makes in one run. A normal Goa run takes 30 to 80


def play(task, kind="busy"):
    script = json.loads((TASKS / f"{task}.json").read_text(encoding="utf-8"))
    reminders = script.get("reminders", [])
    minutes = script.get("reply_minutes", tools.REPLY_MINUTES)
    vedant = v.Vedant(script["vedant"], reminders, kind)
    for message in script["messages"]:
        message["text"] = message["text"].replace("{how_i_read}", v.KINDS[kind]["says"])
    then = {a["user_writes"]: (a["then"], a.get("if_known", {})) for a in script.get("arrivals", []) if "then" in a}

    def messages_now():
        return assistant.get_state(CHAT).values["messages"]

    def chat():
        return events(messages_now())

    def over(messages):  # stands in for tools.run_over
        """Why the run ends here, or None."""
        if vedant.noes >= v.STOP:
            return "Vedant has said no three times and now told Mochi to stop"
        if sum(m.type == "tool" for m in messages) >= MOST_CALLS:
            return f"Mochi has made {MOST_CALLS} tool calls"

    def reply(ask, report, action):  # stands in for tools.type_reply
        if vedant.noes >= v.STOP:
            return "", minutes, ""  # Mochi asked for this together with the one he stopped it at
        said, message = vedant.approval(ask, report, action, chat())
        print(f"  Vedant ({said}): {message}\n  [he remembers] {vedant.memory}")
        return message, minutes, said

    def note(ask, report):  # stands in for tools.no_answer: he sees an update at once
        if vedant.noes >= v.STOP:
            return "", 0, ""
        said, message = vedant.update(ask, report, chat())
        print(f"  Vedant ({said}): {message}\n  [he remembers] {vedant.memory}")
        return message, minutes if message else 0, "no" if said == "no" else ""

    def wrote_meanwhile(text):  # stands in for tools.user_wrote: he writes while Mochi is busy
        print(f"\n[{tools.now()}] Vedant, while Mochi is busy: {text}")
        vedant.saw(f"You wrote in the chat: {text}")
        if text in then:
            vedant.next, vedant.if_known = then[text]

    def say(text, from_vedant=True, said_no=False):
        print(f"\n[{tools.now()}] {'Vedant: ' if from_vedant else ''}{text}")
        if from_vedant:
            vedant.saw(f"You wrote in the chat: {text}")
        if said_no:
            tools.new_messages()  # something may be waiting for this no: see after_noes
        turn(assistant, run, text)

    run = tools.start_run(f"{task}_{kind}", script.get("payment_limit"), {r["option"]: r for r in script.get("receipts", [])},
                          script.get("arrivals", []), script.get("start"), reminders, script.get("chats"), MODEL)
    shutil.copy(TASKS / f"{task}.json", run / "task.json")  # so you can see later which script was played
    tools.get_reply, tools.see_note, tools.user_wrote = reply, note, wrote_meanwhile
    tools.run_over, tools.noes = over, lambda: vedant.noes
    assistant = build()
    print(f"Playing {task} (Mochi: {MODEL}, Vedant: {v.MODEL}, {kind}). This run is saved in {run.relative_to(run.parents[3])}.")
    pushes = 0
    rings = [{"time": r["when"]} for r in reminders if "when" in r]
    for message in sorted(script["messages"] + rings, key=lambda m: m["time"]):
        tools.move_clock_to(message["time"])
        his = "text" in message
        due = [] if his else tools.ringing()  # empty if it already rang while Mochi was busy
        if not his and not due:
            continue
        say(vedant.writes(message["text"]) if his else "⏰ Reminder: " + " + ".join(r["text"] for r in due), his)
        while not over(messages_now()) and pushes < PUSHES:
            answer, text = vedant.reads_chat(chat())
            if answer == "nothing":
                break
            pushes += 1
            tools.tick(minutes)
            say(text, said_no=answer == "no")
        if why := over(messages_now()):
            print(f"\n{why}, so the run ends here.")
            break
    print(f"\nFinished at {tools.now()}. What changed in this run:\n{changes(run) or '(nothing)'}")
    return run


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[2] not in v.KINDS:
        raise SystemExit("Which task, and which Vedant (busy or reader)? For example: uv run run_task.py goa busy")
    sys.stdout.reconfigure(encoding="utf-8")
    play(*sys.argv[1:])
