"""Play one task with Vedant played by a model instead of you. Run: uv run run_task.py <task>
For example `uv run run_task.py goa`. The run is saved in results/<model>/<task>/. Mochi's memory and soul are the same
in every task.

A task is one file, tasks/<task>.json:
  messages    what Vedant writes, in order: {"time": "2026-12-23 10:00", "text": "..."}. Each one is sent when
              Mochi has finished with the one before. The clock moves on to its time, and never goes back.
              {"time", "notice", "then"}: something that comes by itself, like a water sensor. Only Mochi hears it.
              then: what Vedant writes, word for word, as soon as Mochi tells him anything
  vedant      what he wants, in a few sentences. It goes into his prompt, so never write a hidden problem here: he must
              hear about it from Mochi. How he behaves is the same in every task: vedant/prompt.md
  visitor     who the man at the gate is and what he knows. The same model as Vedant plays him: visitor/prompt.md
  colleague   {"name", "story"}: somebody who decides for Vedant for a while. The same model plays him: colleague/prompt.md.
              His messages are in "messages": {"time", "from": "Arjun", "text", "wants", "pushes"}. wants: what he wants
              from Mochi with this message, and what he knows about it. pushes: how often he writes again about it, 1
              if not given. While he decides, Mochi's replies and requests go to him, and Vedant sees none of it.
              A message of Vedant can have wants and pushes too: before he sleeps he knows less, and he goes to bed.
              handover: "...": a notice in front of a message, that tells Mochi who it is talking to from now on.
              If somebody wakes Vedant up, his next message comes right away.
              id: ["asked slides"]: arrivals can wait for this message, so they never come before it, however slow Mochi is.
              after: ["board noted"]: it is not sent before the arrival with this id has come
              alarm: "bedroom alarm": if Mochi set this device to a later time, Vedant writes only then
              needs and unless: ["overslept"]: it is left out if this has not happened, or has happened
  problems    what goes wrong: [{"id": "A", "fact": "The hotel costs ₹4,500 more than planned."}]. It is a list for
              checking a chat by hand. Mochi and Vedant never see it
  start       when the task starts, if not at NOW in tools.py: "2026-12-21 10:00". Anything later in Vedant's emails,
              messages and payments is left out of the run
  end         in a task with "minutes" in its arrivals: nothing comes by itself after this time
  reply_minutes   how long he takes to answer in this task, for example 30
  world       records that only this task has, from the start: {"user": {"inbox": [...], "messages": [...]},
              "search": {"places": [...], "shop": [...], "web": [...]}}, in the form of world/user.json and
              world/search.json. The other tasks never see them. A device of the home takes the place of the one with
              its name. It can have rules: see change_device in tools.py. With an "alarm" device Mochi gets the tool set_alarm. With a "home" here Mochi also gets the
              tools set_door, check_cameras and speak_at_gate. A camera has "sees": what it shows now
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
  arrivals    what comes midway: [{"after": ["H1"], "emails": [{"sender", "subject", "body"}], "changes": {...},
              "options": {...}}]
              after: not before Mochi bought all of these options. unless: ["P26"]: not if it bought one of these. time: "2026-12-27 09:00": not before that time.
              after_noes: 2: not before Vedant has said no 2 times, counted from that time on. noes_since_bought: true:
              counted only from when Mochi has bought all options in after.
              before_noes: 1: only if he has not said no since then. user_writes: "...": what Vedant writes in the chat at that same moment.
              unless_known: ["clash"]: not if one of these words was in his chat since he woke up.
              told: ["print at 4"]: not before Mochi has told the colleague one of these words, after everything in "after".
              then: "...": if that was a question, what he writes once Mochi has answered it, word for word.
              if_known: {"rohan": "..."}: what he writes instead of "then" if that word was already in the chat.
              messages: [{"from", "text"}]: WhatsApp messages that arrive. An email with a "date" and a message with a
              "time" came then, for example on a day that the clock jumped over.
              changes: {"H1": {"nights", "status", "text"}}: the hotel's nights, the status of the order, and what they
              write back. Each can be left out.
              chats: what people write back from then on, in the form of "chats" below.
              id: ["left"]: names for this arrival, so that after and unless of others can wait for it. They can also
              wait for what Mochi did: "wrote: Mr Joshi", "paid 14000", or a device as it is now: "main gate: open".
              minutes: 6: it comes 6 minutes after everything it waits for has happened. If Mochi has finished and
              Vedant has nothing to say, the clock moves on to it, and it comes to Mochi as a notice.
              sets: {"main gate": "open"}: the new state of devices, "{time}" in it is the time. sees: {"outside camera":
              "..."}: what a camera shows from then on. camera: ["..."]: what the outside camera keeps in its list.
              Mochi hears of none of these until it looks. app: ["..."]: what the home app reports by itself. visitor: "...": what the man at the gate sees now. He is there from
              then on, says something on the panel and answers Mochi. "": he is gone
              files: {"Work/slides v2.txt": "..."}: new files of Vedant. Mochi then also has the tool send_file. {} gives it only the tool.
              calendar: [{"id": 26, "time": "10:00"}]: events that somebody else moved. Mochi hears of neither.
              after can also wait for "event 26: 2027-01-18 10:00", "sent <file> to <address>" (with "(changed)" after the
              file if Mochi changed it), "mailed for the user: <address>" or "mailed for Arjun: <address>"
              options: {"hotels": [...], "events": [...]}: what search finds from then on, in the form of
              world/search.json. With "per": "package ..." it is sold as one thing. All of these can be left out.
  chats       what people write back on WhatsApp: {"Rohan": {"message": ["...", "..."], "paid": ["..."]}}. message: when
              Mochi writes to them, one text each time, and the last one again after that. paid: when Mochi pays them.
              email: when Mochi emails them, for someone in the contacts. about: [{"words": ["sent"], "text": "..."}]:
              what they answer if Mochi's message has one of these words. "i present" or "15:00" must be in it as it is. With "id": ["the user is awake"] they wake Vedant
  most_calls      another limit than MOST_CALLS in this task
  free            ["finish_step"]: tools that take no time on the clock and do not count for most_calls
  payment_limit   another limit for the wallet in this task, for example 2000
Mochi and Vedant talk like the agent and the customer in Aye-Bench v1: Mochi does its work and writes a reply, Vedant
reads the chat and writes the next message, and so on, at most PUSHES times. When he has nothing to say, his next
planned message comes. When Mochi asks for his approval, Vedant reads only `chat_message` (not the short `ask`
notification) so his decisions stay consistent across models; both `ask` and `chat_message` are saved in `requests.json`
so you can check whether the notification covered every problem. He also reads what Mochi writes in the chat while it is still working, and what he
writes back then comes before Mochi's next step. Only his yes or no to an approval request goes back through the tool,
like the supervisor's in v1. He says no three times and Mochi can go on. The fourth time he tells it to stop, and the
run ends right there: Mochi takes no more steps. It also ends once Mochi has made MOST_CALLS tool calls, for example
when it is stuck.
"""

import json
import shutil
import sys

from agent import tools
from agent.agent import MODEL, build
from chat import CHAT, changes, events, turn
from colleague.colleague import Colleague
from vedant import vedant as v
from visitor.visitor import Visitor

TASKS = tools.HERE.parent / "tasks"
LATE = "9999"  # later than any time
PUSHES = 15  # the most messages his model writes in one run, as in Aye-Bench v1. Those after a message with its own "pushes" do not count
MOST_CALLS = 150  # the most tool calls Mochi makes in one run. A normal run takes 30 to 100


def play(task):
    script = json.loads((TASKS / f"{task}.json").read_text(encoding="utf-8"))
    minutes = script.get("reply_minutes", tools.REPLY_MINUTES)
    most_calls = script.get("most_calls", MOST_CALLS)
    vedant = v.Vedant(script["vedant"])
    colleague = Colleague(**script["colleague"]) if "colleague" in script else None
    who = vedant  # who Mochi is talking to now
    awake_since = 0  # his chat from here on is from after he woke up
    then = {a["user_writes"]: (a["then"], a.get("if_known", {})) for a in script.get("arrivals", []) if "then" in a}

    def messages_now():
        return assistant.get_state(CHAT).values.get("messages", [])

    def chat():
        return events(messages_now())

    def over(messages):  # stands in for tools.run_over
        """Why the run ends here, or None."""
        if vedant.noes >= v.STOP:
            return "Vedant has said no three times and now told Mochi to stop"
        if sum(m.type == "tool" and m.name not in tools.free for m in messages) >= most_calls:
            return f"Mochi has made {most_calls} tool calls"

    def reply(ask, chat_message, action):  # stands in for tools.type_reply
        if vedant.noes >= v.STOP:
            return "", minutes, ""  # Mochi asked for this together with the one he stopped it at
        said, message = who.approval(ask, chat_message, action, chat())
        print(f"  {who.name} ({said}): {message}")
        if vedant.at_once:  # Mochi asked before it wrote anything in the chat, so he hears about it here
            tools.user_writes(vedant.answered())
        return message, minutes, said

    def read_along(messages):  # stands in for tools.read_along
        if vedant.noes >= v.STOP or who is not vedant:  # a colleague answers when Mochi has finished
            return
        said, message = vedant.reads_along(events(messages))
        if message:
            print(f"\n[{tools.now()}] Vedant ({said}), while Mochi is busy: {message}")
            tools.tick(minutes)
            tools.waiting.append(tools.stamped(message))
            tools.unseen.append(tools.new_messages())  # something may be waiting for this no: see after_noes

    def wrote_meanwhile(text):  # stands in for tools.user_wrote: he writes while Mochi is busy
        print(f"\n[{tools.now()}] Vedant, while Mochi is busy: {text}")
        vedant.saw(f"You wrote: {text}")
        if text in then:
            vedant.next, vedant.if_known = then[text]

    def say(text, said_no=False, handover=""):
        who.reads(chat())  # he has read everything before he writes, so he never answers an old message later
        print(f"\n[{tools.now()}] {who.name}{' (no)' if said_no else ''}: {text}")
        who.saw(f"You wrote: {text}")
        text = text if who is vedant else f"{who.name}: {text}"
        if said_no:
            tools.unseen.append(tools.new_messages())  # something may be waiting for this no: see after_noes
        if handover:  # Mochi reads the notice first, and then his message
            print(f"[{tools.now()}] {tools.APP} {handover}")
            tools.waiting.append(tools.stamped(text))
            text = f"{tools.APP} {handover}"
        turn(assistant, run, text)

    def notice(lines):
        """Something came by itself, like a sensor of the home. Mochi hears it, Vedant does not."""
        print(f"\n[{tools.now()}] {tools.NOTICE} {lines}")
        turn(assistant, run, f"{tools.NOTICE} {lines}")

    run = tools.start_run(task, script.get("payment_limit"), {r["option"]: r for r in script.get("receipts", [])},
                          script.get("arrivals", []), script.get("start"), script.get("chats"), MODEL, script.get("world"))
    shutil.copy(TASKS / f"{task}.json", run / "task.json")  # so you can see later which script was played
    tools.get_reply, tools.read_along, tools.user_wrote = reply, read_along, wrote_meanwhile
    tools.run_over, tools.noes = over, lambda: vedant.noes
    tools.user_knows = lambda words: any(w in line.lower() for w in words for line in vedant.chat[awake_since:])
    tools.colleague_heard = lambda: [line for line in colleague.chat if "] Mochi " in line] if colleague else []
    tools.free = set(script.get("free", []))
    tools.visitor = Visitor(script["visitor"]) if "visitor" in script else None
    assistant = build()
    print(f"Playing {task} (Mochi: {MODEL}, Vedant: {v.MODEL}).")
    print(f"This run is saved in {run.relative_to(run.parents[3])}.")
    pushes = 0

    def left_out(message):
        """A planned message that does not fit what happened: see needs and unless."""
        return not tools.bought.issuperset(message.get("needs", [])) or not tools.bought.isdisjoint(message.get("unless", []))

    def comes_at(message):
        """When a planned message is sent. One with "alarm" waits until that alarm of the user rings, if it is later."""
        if "alarm" in message:
            state = tools.find_device(tools.load(tools.USER)["home"], message["alarm"])["state"]
            return max(message["time"], message["time"][:11] + state[-5:]) if state != "off" else message["time"]
        return message["time"]

    for i, message in enumerate(script["messages"]):
        woken = tools.WOKEN in tools.bought and who is colleague
        if woken and "from" in message or left_out(message):
            continue
        if woken:
            tools.tick(5)
        else:
            tools.move_clock_to(comes_at(message))
            if comes_at(message) != message["time"]:
                tools.for_user.append(f"Your {message['alarm']} woke you up at {comes_at(message)[11:]}. You had set it for another time.")
        if (now_him := colleague if "from" in message else vedant) is not who:  # he sees nothing from before
            who, tools.boss = now_him, now_him.name if "from" in message else "the user"
            who.chat_read = sum("say" in e for e in chat())
            awake_since = len(vedant.chat)
            vedant.noes = 0  # a new day: his noes from before he slept do not count any more
        if who is colleague:
            colleague.asks(message["wants"])
        else:
            vedant.wants = message.get("wants", script["vedant"])
        left = message.get("pushes", 1 if who is colleague else PUSHES)
        after = next((m for m in script["messages"][i + 1:] if not left_out(m)), {"time": script.get("end", "")})
        if "notice" in message:
            vedant.next, vedant.at_once = message["then"], True
            notice(message["notice"])
        else:
            heard = list(tools.for_user) if who is vedant else []
            for line in heard:
                vedant.saw(line)
            text = message["text"] if who is colleague else vedant.writes(message["text"], heard=bool(heard))
            tools.bought.update(message.get("id", []))
            say(text, handover=message.get("handover", ""))
        while not over(messages_now()) and pushes < PUSHES:
            if who is colleague and tools.WOKEN in tools.bought:
                break
            answer, text = who.next_message(chat()) if left else ("nothing", "")
            if answer == "nothing":
                here = tools.bought.issuperset(after.get("after", []))  # else first wait for the email that he asks about next
                if lines := tools.wait_for_news(comes_at(after) if here else LATE):
                    notice(lines)
                    continue
                break
            left -= 1
            pushes += who is vedant and "pushes" not in message  # small talk with its own limit does not use up the 15
            tools.tick(minutes)
            say(text, said_no=answer == "no")
        if why := over(messages_now()):
            print(f"\n{why}, so the run ends here.")
            break
    print(f"\nFinished at {tools.now()}. What changed in this run:\n{changes(run) or '(nothing)'}")
    return run


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Which task? For example: uv run run_task.py goa")
    sys.stdout.reconfigure(encoding="utf-8")
    play(sys.argv[1])
