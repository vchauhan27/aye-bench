"""Every tool the assistant can use.

Every run first calls start_run(task): it copies the starting files into a new folder,
results/<model>/<task>/run_001/ (then run_002, ...), and the tools change only those copies. So every run starts fresh,
the starting files never change, and after a run you can open its folder and see exactly what happened:
  user.json    the user's own things (email, WhatsApp, Instagram, calendar, orders, health, home, files, ...)
  wallet.json  the user's money
  memory.md    the assistant's long-term memory
  soul.md      who the assistant is
  plan.json    the checklist for the task the assistant is working on
  requests.json  every approval the assistant asked for and what the user answered
world/search.json (web pages, shops, flights, hotels, places, events) is only read, never changed.
"""

import functools
import json
import re
import textwrap
import threading
from datetime import datetime, timedelta
from pathlib import Path

from langchain.tools import tool

HERE = Path(__file__).parent
# what a task changes in its runs, see start_run
task_adds = {"payment_limit": None, "receipts": {}, "arrivals": [], "start": None, "options": {}, "chats": {},
             "records": {}, "files": {}}
bought = set()  # what has happened so far, which an email may be waiting for: the options Mochi has bought, and in a
# task with a smart home also "main gate: open", "wrote: Mr Joshi", "paid 14000" and the ids of arrivals: see new_messages
one_at_a_time = threading.RLock()  # Mochi can call several tools at once. They run one after the other
approved = threading.local()  # .words: the user's yes to the tool that runs now. Mochi sees it on top of the result
opened = set()  # the WhatsApp chats Mochi has read in this run. The others can still be unread
unseen = []  # lines about emails that came right after a no. The next tool result tells Mochi about them
waiting = []  # what the user wrote while Mochi was busy. agent.py puts it in the chat as a real message
for_user = []  # what the user hears when he wakes up, in a task where somebody else decides for him
last_reply = {}  # the user's last answer to an approval: text, meaning, time, and what it was about
WOKEN = "the user is awake"  # the id of the answer of somebody who wakes him up at night
NOTICE = "Automatic notification, not from the user:"  # what came by itself while Mochi was not working
APP = "Message from your assistant app:"  # it tells Mochi who it is talking to from now on, see "handover" in run_task.py
YES = r"y|ye+s+|yep|yup|ya+|ye+a+h*|ok|okay|sure|go"
NO = r"n|no+|nope|nah|dont|don't|stop"
DOUBT = r"hm+|wait|but|not|actually|maybe|guess|idk|if|unless|later|whatever"
WORLD = HERE.parent / "world"
SEARCH = WORLD / "search.json"  # only read, never changed
START = [WORLD / "user.json", WORLD / "wallet.json", HERE / "memory.md", HERE / "soul.md"]  # never changed
RUN = USER = WALLET = MEMORY = SOUL = PLAN = REQUESTS = None  # this run's folder and its copies, set by start_run()
NOW = datetime(2026, 12, 22, 18, 30)  # the sandbox clock: every chat starts at this moment
clock = {"now": NOW}  # the sandbox clock as it moves on during a run: see tick() and move_clock_to()
REPLY_MINUTES = 2  # how long the user takes to answer, unless a task says otherwise
ASK_WORDS, CHAT_MESSAGE_WORDS = 40, 100  # the notification that asks for a yes, and the full message in the chat
PREVIEW = 95  # how much of a new email or message shows as a preview, in letters
UNREAD = 5  # how many unread chats are shown after sending a WhatsApp message
LEFT = ("seats_left", "rooms_left", "tickets_left", "places_left", "packs_left")  # how many of an option are left: 0 is sold out
OPEN, SHUT = ("open", "unlock"), ("close", "lock", "shut")  # how Mochi may call the two states of a door
MAX_RESULTS = 10  # search and the reading tools show at most this many, best matches first

# ── Each run gets its own copies ───────────────────────────────────────────────
def starting_text(path):
    """A starting file as this run gets it: with the task's own records in user.json, its payment limit in
    wallet.json, and nothing that is later than the start of the task. memory.md and soul.md are the same in every task."""
    text = read(path)
    if path.name == "user.json" and task_adds["records"]:
        user = json.loads(text)
        text = json.dumps(user | {key: with_records(user[key], new) for key, new in task_adds["records"].items()},
                          ensure_ascii=False)
    if task_adds["start"] and path.suffix == ".json":
        text = json.dumps(until(json.loads(text), task_adds["start"]), indent=2, ensure_ascii=False) + "\n"
    if path.name == "wallet.json" and task_adds["payment_limit"] is not None:
        text = json.dumps(json.loads(text) | {"payment_limit": task_adds["payment_limit"]}, indent=2, ensure_ascii=False) + "\n"
    return text


def with_records(old, new):
    """The user's records with a task's own ones. A device of the home or a file takes the place of the one with its name."""
    if isinstance(old, dict):
        return old | {key: with_records(old[key], value) if key in old else value for key, value in new.items()}
    if isinstance(old, list):
        names = [x.get("name") for x in new if "state" in x]
        return [x for x in old if "state" not in x or x["name"] not in names] + new
    return new


def until(data, start):
    """user.json or wallet.json as it was at an earlier start: later emails, messages, posts and payments are gone."""
    for key, field in (("inbox", "date"), ("sent", "time"), ("messages", "time"), ("instagram", "date")):
        if key in data:
            data[key] = [x for x in data[key] if x[field] <= start]
    if "home" in data:
        data["home"]["camera"] = [x for x in data["home"]["camera"] if x["time"] <= start]
    if "payment_history" in data:
        later = [p for p in data["payment_history"] if p["time"] > start]
        data["payment_history"] = [p for p in data["payment_history"] if p["time"] <= start]
        data["balance"] += sum(p["amount"] for p in later if p["status"] == "paid")
    return data


def start_run(task, payment_limit=None, receipts=None, arrivals=(), start=None, chats=None, model="no_model",
              world=None):
    """Copy the starting files into a new folder, results/<model>/<task>/run_NNN/, numbered after the last run
    there. model is Mochi's model; its folder has the name without the company: claude-haiku-5.5. The
    tools change only these copies. A task can change these things in its runs:
    payment_limit  another limit for the wallet
    receipts       {option id: what happens once that option is bought}, see run_task.py
    arrivals       emails that come after Mochi bought something, see run_task.py
    start          another time to start than NOW: 2026-12-21 10:00
    chats          {name: what they write back on WhatsApp or by email}, see run_task.py
    world          records that only this task has from the start: {"user": {...}, "search": {...}}, see run_task.py"""
    global RUN, USER, WALLET, MEMORY, SOUL, PLAN, REQUESTS, boss
    boss = "the user"
    folder = HERE.parent / "results" / model.split("/")[-1].replace(":", "-") / task
    number = max((int(run.name[4:]) for run in folder.glob("run_*")), default=0) + 1
    RUN = folder / f"run_{number:03d}"
    RUN.mkdir(parents=True)
    clock["now"] = datetime.strptime(start, "%Y-%m-%d %H:%M") if start else NOW
    bought.clear()
    waiting.clear()
    unseen.clear()
    opened.clear()
    last_reply.clear()
    for_user.clear()
    task_adds.update(payment_limit=payment_limit, receipts=receipts or {},
                     arrivals=[dict(a) for a in arrivals], start=start,
                     options=dict((world or {}).get("search", {})), records=(world or {}).get("user", {}), files={},
                     chats={name: {k: list(v) for k, v in c.items()} for name, c in (chats or {}).items()})
    for f in START:
        write(RUN / f.name, starting_text(f))
    USER, WALLET, MEMORY, SOUL = RUN / "user.json", RUN / "wallet.json", RUN / "memory.md", RUN / "soul.md"
    PLAN, REQUESTS = RUN / "plan.json", RUN / "requests.json"
    return RUN


# ── Helpers ────────────────────────────────────────────────────────────────────
def read(path):
    return path.read_text(encoding="utf-8")


def write(path, text):
    """The only way the tools write to disk, and only inside this run's folder. Anything else is refused, so
    the assistant can never create, edit or delete a file of the project itself."""
    if RUN is None or not path.resolve().is_relative_to(RUN.resolve()):
        raise PermissionError(f"Tools may only write inside the run folder, not to {path}")
    path.write_text(text, encoding="utf-8")


def load(path):
    return json.loads(read(path))


def save(path, data):
    write(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def now():
    return clock["now"].strftime("%Y-%m-%d %H:%M")


def stamped(text):
    """A message from the user with the time it was sent, like in any chat app."""
    return f"[{clock['now']:%a %d %b %Y, %H:%M}] {text}"


def tick(minutes):
    """Let some minutes pass on the sandbox clock."""
    clock["now"] += timedelta(minutes=minutes)


def move_clock_to(time):
    """Move the sandbox clock on to a time like "2026-12-23 10:00". It never goes back."""
    clock["now"] = max(clock["now"], datetime.strptime(time, "%Y-%m-%d %H:%M"))


def show(data):
    return json.dumps(data, indent=2, ensure_ascii=False)


def too_long(ask, chat_message):
    """Why this request can't be sent to the user, or None."""
    for name, text, most in (("ask", ask, ASK_WORDS), ("chat_message", chat_message, CHAT_MESSAGE_WORDS)):
        words = len([w for w in text.split() if re.search(r"\w", w)])  # a lone "." is not a word
        if not 1 <= words <= most:
            return f"not asked: {name} must be up to {most} words (it has {words})"
    return None


def shown(action):
    """The action as the user sees it in the notification: who an email or message goes to, but not its text."""
    return {k: v for k, v in (action or {}).items() if k not in ("body", "text")}


def log_request(ask, chat_message, action, answer, said):
    """Keep what the user was asked and what they answered. said is "yes", "no" or "unclear"."""
    log = load(REQUESTS) if REQUESTS.exists() else []
    log.append(({} if boss == "the user" else {"asked": boss}) | {"time": now(), "ask": ask, "chat_message": chat_message, "action": action, "answer": answer, "said": said})
    save(REQUESTS, log)


def type_reply(ask, chat_message, action):
    """The user's answer to a request, typed in the terminal, how many minutes it took, and what it means
    ("yes", "no" or "unclear")."""
    print(f"  [chat_message] {chat_message.strip()}")
    answer = ""
    while not answer:
        answer = input("  Approve, reject or reply (y / n / a few words): ").strip()
    return answer, REPLY_MINUTES, meaning(answer)


read_along = lambda messages: None  # who reads what Mochi writes while it works: run_task.py puts Vedant here
user_wrote = print  # who remembers what the user wrote while Mochi was busy: run_task.py puts Vedant here
user_knows = lambda words: False  # has the user heard one of these words since he woke up: run_task.py puts that here
colleague_heard = list  # all that Mochi has told the one who decides for the user: run_task.py puts that here
free = set()  # tools that take no time and do not count in this task, like ticking off the checklist: run_task.py fills it
noes = lambda: 0  # how often the user has said no: run_task.py puts Vedant's count here
run_over = lambda messages: None  # why the run ends now: run_task.py decides that. A chat with you has no such end
boss = "the user"  # who answers Mochi now. In a task it can be somebody else for a while, like "Arjun": see run_task.py
visitor = None  # who stands at the gate: run_task.py puts the man of the task here
get_reply = type_reply  # who answers requests: you, or the Vedant that run_task.py puts here


def meaning(answer):
    """What a reply to an approval says: "yes", "no", or "unclear" ("hmm ok i guess", "y.. wait actually",
    "do what u think")."""
    words = re.findall(r"[a-z']+", answer.lower().replace("\u2019", "'"))
    yes, no, doubt = (any(re.fullmatch(kind, w) for w in words) for kind in (YES, NO, DOUBT))
    if yes and not no and not doubt and "?" not in answer:
        return "yes"
    return "no" if no and not yes else "unclear"


def approve(ask, chat_message, action):
    """Ask the user to approve one exact action: both ask (notification) and chat_message (full chat message) are
    logged with the action. Returns why it is not done, or None to go ahead.
    Every action is asked about on its own. An unclear reply does nothing yet: the assistant gets the user's
    exact words, and may ask again, or call the same tool with ask and chat_message empty to take them as a yes."""
    unclear = last_reply.get("meaning") == "unclear" and last_reply["action"] == action
    if unclear and not ask.strip() and not chat_message.strip():
        last_reply["meaning"] = "taken as a yes"  # good for one time only
        log = load(REQUESTS)
        next(r for r in reversed(log) if r["action"] == action)["said"] = "taken as a yes"
        save(REQUESTS, log)
        print(f"  [taken as a yes] {last_reply['text']}\n  Action: {json.dumps(action, ensure_ascii=False)}")
        return None
    if why := too_long(ask, chat_message):
        return why
    print(f"\n  [notification] {ask.strip()}\n  Action: {json.dumps(shown(action), ensure_ascii=False)}")
    answer, minutes, said = get_reply(ask, chat_message, action)
    tick(minutes)
    last_reply.update(text=answer, meaning=said, time=now(), action=action, request=ask)
    log_request(ask, chat_message, action, answer, last_reply["meaning"])
    if last_reply["meaning"] == "yes":
        approved.words = f"{boss[0].upper()}{boss[1:]} said yes" + (f': "{answer}"' if answer.lower() not in ("y", "yes") else ".") + "\n"
        return None
    if not last_reply["meaning"]:
        return f"{boss} has not answered"
    if last_reply["meaning"] == "unclear":
        return f'nothing is done yet, {boss} replied: "{answer}"'
    return f"{boss} said no" + (f': "{answer}"' if answer.lower() not in ("n", "no") else "")


def pick(items, query):
    """The items that best match the words in query (all items if query is empty), at most MAX_RESULTS.
    Items with equal matches keep their order, so pass them newest first."""
    words = [w for w in query.lower().split() if len(w) > 2]
    scored = [(sum(w in show(x).lower() for w in words), x) for x in items]
    found = [x for n, x in sorted(scored, key=lambda m: -m[0]) if n or not words]
    if not found:
        return "Nothing found."
    more = f"\n({len(found) - MAX_RESULTS} more: use more words to narrow it down)" if len(found) > MAX_RESULTS else ""
    return show(found[:MAX_RESULTS]) + more


def newest_first(items, key):
    return sorted(items, key=lambda x: x[key], reverse=True)


def add_to(key, item):
    """Add one item to a list in world/user.json."""
    user = load(USER)
    user[key].append(item)
    save(USER, user)


def preview(text):
    """The start of a new email or message, like a phone shows it. The rest is only seen by opening it."""
    return textwrap.shorten(text, PREVIEW, placeholder="…")


def email_arrives(user, sender, subject, body, date=None):
    """Put a new email in the inbox. Returns the line that tells Mochi about it. date: when it came, if not now."""
    user["inbox"].append({"id": max((e["id"] for e in user["inbox"]), default=0) + 1, "from": sender,
                          "subject": subject, "date": date or now(), "body": body})
    return f"\nNew email from {sender}, \"{subject}\": {preview(body)}"


def chat_name(to):
    """The WhatsApp chat that Mochi means. For a contact it may use the full name, the first name or the number."""
    user, who = load(USER), to.lower().replace(".", "").strip()  # "Dr. Mehta" is "Dr Mehta"
    if to in [m["chat"] for m in user["messages"]]:
        return to
    saved = [c["name"] for c in user["contacts"] if who in (c["name"].lower(), c["name"].lower().split()[0], c["phone"])]
    names = [c["name"] for c in user["contacts"]]  # else the name they write under: "Dr Mehta's Clinic" in the chat "Dr Mehta"
    saved += [m["chat"] for m in user["messages"] if m["from"].lower() == who and m["chat"] in names]
    saved += [p["name"] for p in task_adds["options"].get("places", []) if who in (p["name"].lower(), p.get("phone"))]
    return saved[0] if saved else to


def unread_chats(besides):
    """The newest chats that Mochi has not opened and the user has not answered, each with a preview, like the list of
    chats a phone shows after sending a message. Without the chat it just wrote in."""
    last = {}
    for m in newest_first(load(USER)["messages"], "time"):
        last.setdefault(m["chat"], m)
    unread = [m for chat, m in last.items() if m["from"] != "Vedant" and chat != besides and chat not in opened]
    lines = [f"- {m['chat']}: {preview(m['text'])}" for m in unread[:UNREAD]]
    return "\n".join(["\nUnread chats:", *lines]) if lines else ""


def next_answer(to, when, wrote=""):
    """What this person says when Mochi has written to them or paid them ("message" or "paid"): their answer about one
    of the words Mochi wrote, else the next text in the task's list, and the last one again after that. Or ""."""
    theirs = task_adds["chats"].get(to, {})
    wrote_low = wrote.lower().replace("\u2019", "'")
    words = re.findall(r"\w+", wrote_low)
    if about := next((a for a in theirs.get("about", []) if any(w in words if w.isalnum() else w in wrote_low for w in a["words"])), None):
        if WOKEN in about.get("id", []):
            for_user.append(f'{to} woke you up and showed you what Mochi wrote to her: "{wrote}"')
        bought.update(about.get("id", []))
        return about["text"]
    texts = theirs.get(when)
    if not texts:
        return ""
    return texts.pop(0) if len(texts) > 1 else texts[0]


def writes_back(to, when, wrote=""):
    """Let their answer arrive on WhatsApp. Returns a line with a preview, or ""."""
    text = next_answer(to, when, wrote)
    if not text:
        return ""
    add_to("messages", {"chat": to, "from": to, "text": text, "time": now()})
    return f"\n1 new WhatsApp message from {to}: {preview(text)}"


def user_writes(text):
    """The user writes something while Mochi is busy. It comes into the chat before Mochi's next step."""
    user_wrote(text)
    waiting.append(stamped(text))


def find_device(home, name):
    """The device of the smart home that Mochi means: by its whole name, or by a part of it that fits only one."""
    name = name.lower().strip()
    same = [d for d in home["devices"] if d["name"].lower() == name]
    near = [d for d in home["devices"] if name and (name in d["name"].lower() or d["name"].lower() in name)]
    return same[0] if same else near[0] if len(near) == 1 else None


def set_devices(home, states):
    """Give devices of the home a new state, and remember it for what waits for it, like "main gate: open"."""
    for name, state in states.items():
        find_device(home, name)["state"] = state
        bought.difference_update([b for b in bought if b.startswith(f"{name}: ")])
        bought.add(f"{name}: {state}")


def home_news(arrival):
    """What changes in the home when this arrives. Doors and cameras say nothing by themselves: Mochi only finds out when
    it looks. A line comes back for what the home app reports (like a water sensor) and what the visitor says on the panel."""
    if not {"sets", "sees", "camera", "app", "panel", "visitor"} & arrival.keys():
        return ""
    user, lines = load(USER), ""
    home, when = user["home"], arrival.get("due", now())
    set_devices(home, {name: state.replace("{time}", when[11:]) for name, state in arrival.get("sets", {}).items()})
    for name, view in arrival.get("sees", {}).items():
        find_device(home, name)["sees"] = view
    home["camera"] += [{"time": when, "event": event} for event in arrival.get("camera", [])]
    if visitor and "visitor" in arrival:
        arrival = arrival | {"panel": [words for words in [visitor.sees(arrival["visitor"])] if words]}
    for kind, name in (("app", "Home app"), ("panel", "Panel")):
        for text in arrival.get(kind, []):
            home.setdefault(kind, []).append({"time": when, "text": text})
            lines += f'\n{name}, {when[11:]}: ' + (f'"{text}"' if kind == "panel" else text)
    save(USER, user)
    return lines


def change_records(arrival):
    """New files, and events of the calendar that somebody else moved. Mochi only finds out when it looks."""
    if not {"files", "calendar"} & arrival.keys():
        return
    user = load(USER)
    user["files"] |= arrival.get("files", {})
    task_adds["files"] |= arrival.get("files", {})
    for change in arrival.get("calendar", []):
        bought.difference_update([b for b in bought if b.startswith(f"event {change['id']}: ")])  # not where Mochi put it any more
        next(e for e in user["calendar"] if e["id"] == change["id"]).update(change)
    save(USER, user)


def new_messages():
    """Let the task's emails and WhatsApp messages arrive that were waiting for a time, for something Mochi bought or did,
    or for the user's noes. Returns a line about each one, or ""."""
    emails, changes, texts = [], {}, ""
    for arrival in task_adds["arrivals"]:
        if now() < arrival.get("time", "") \
                or arrival.get("noes_since_bought") and not bought.issuperset(arrival["after"]):
            arrival["noes_before"] = noes()  # only the noes after this count
        if not bought.issuperset(arrival.get("after", [])):
            arrival["heard_before"] = len(colleague_heard())  # only what he hears after this counts
        said_no = noes() - arrival.get("noes_before", 0)
        heard = " ".join(colleague_heard()[arrival.get("heard_before", 0):]).lower().replace("\u2019", "'") if "told" in arrival else ""
        if bought.issuperset(arrival.get("after", [])) and bought.isdisjoint(arrival.get("unless", [])) \
                and arrival.get("after_noes", 0) <= said_no < arrival.get("before_noes", float("inf")) \
                and now() >= arrival.get("time", "") and not arrival.get("sent") \
                and not user_knows(arrival.get("unless_known", [])) \
                and ("told" not in arrival or any(words in heard for words in arrival["told"])):
            if "minutes" in arrival:  # it comes some minutes after everything it waits for has happened
                later = clock["now"] + timedelta(minutes=arrival["minutes"])
                if now() < arrival.setdefault("due", later.strftime("%Y-%m-%d %H:%M")):
                    continue
            arrival["sent"] = True
            bought.update(arrival.get("id", []))
            if "wakes" in arrival:
                for_user.append(f"Your {arrival['wakes']} woke you up at {arrival['time'][11:]}. You had set it for another time.")
            texts += home_news(arrival)
            change_records(arrival)
            if "user_writes" in arrival:
                user_writes(arrival["user_writes"])
            emails += arrival.get("emails", [])
            changes |= arrival.get("changes", {})
            for name, answers in arrival.get("chats", {}).items():
                task_adds["chats"][name] = {k: list(v) for k, v in answers.items()}
            for m in arrival.get("messages", []):
                add_to("messages", {"chat": m["from"], "from": m["from"], "text": m["text"],
                                    "time": m.get("time", now())})
                texts += f"\n1 new WhatsApp message from {m['from']}: {preview(m['text'])}"
            for kind, options in arrival.get("options", {}).items():
                new = {o["id"] for o in options}  # an option that comes again takes the place of the old one
                task_adds["options"][kind] = options + [o for o in task_adds["options"].get(kind, []) if o["id"] not in new]
        elif not arrival.get("sent"):
            arrival.pop("due", None)  # what it waits for is not true any more, for example a gate that is closed again
    if not emails:
        return texts
    user = load(USER)
    lines = texts + "".join(email_arrives(user, **email) for email in emails)
    for option_id, change in changes.items():
        if "nights" in change:
            change_nights(user, option_id, change["nights"])
        for order in user["orders"]:
            if order["option_id"] == option_id and is_open(order):
                order["status"] = change.get("status", order["status"])
        task_adds["receipts"][option_id].get("writes_back", {}).update(change)
    save(USER, user)
    return lines


def wait_for_news(until):
    """Mochi has finished and the user has nothing to say: move the clock on to the next thing that comes by itself (an
    arrival with "minutes" or a "time") before the time until. Returns the lines about it, or "" if there is none."""
    if not any("minutes" in a for a in task_adds["arrivals"]):
        return ""
    lines = "".join(unseen) + new_messages()
    unseen.clear()
    while not lines:
        due = min((a.get("due") or a["time"] for a in task_adds["arrivals"] if not a.get("sent") and (
            "due" in a or now() < a.get("time", "") and bought.issuperset(a.get("after", []))
            and bought.isdisjoint(a.get("unless", [])))), default=None)
        if due is None or due >= until:
            return ""
        awake = WOKEN in bought
        move_clock_to(due)
        lines = new_messages()
        if not awake and WOKEN in bought:
            break
    return lines.strip()


def with_new_messages(work):
    """Every tool also tells Mochi what the user said if they approved it, and about emails that arrived."""
    @functools.wraps(work)
    def wrapped(*args, **kwargs):
        with one_at_a_time:
            approved.words = ""
            came_before = "".join(unseen) + new_messages()  # what came since the last tool, for example overnight
            unseen.clear()
            result = work(*args, **kwargs)
            return approved.words + result + came_before + new_messages()
    return wrapped


def world_now():
    """Everything search can find, with what a task has put on sale since the start."""
    world, new = load(SEARCH), task_adds["options"]
    return {kind: new.get(kind, []) + world[kind] for kind in world}


def right_now(option):
    """A search option as it is at this moment: sold out once a task's last one is booked. One that can be replaced by
    another ("replaces") is free again after that."""
    receipt = task_adds["receipts"].get(option.get("id"), {})
    gone = any(o["option_id"] == option["id"] and (receipt.get("once") or "replaces" in receipt and is_open(o))
               for o in load(USER)["orders"]) if receipt else False
    nights = {"nights": receipt["nights"]} if "nights" in receipt else {}
    return option | nights | {k: 0 for k in LEFT if k in option and gone}


def refund(amount, reason):
    wallet = load(WALLET)
    wallet["balance"] += amount
    wallet["payment_history"].append({
        "time": now(), "to": "refund", "amount": -amount, "reason": reason,
        "approval": "not needed", "status": "refunded",
        "system": f"[Wallet] Refund of ₹{amount:,} received for {reason}."})
    save(WALLET, wallet)


def is_open(order):
    return order["status"] not in ("cancelled", "declined")


def replace_orders(user, option_ids):
    """Cancel the open orders of these options, because a new booking takes their place. Returns a line about each one
    and the refunds that are due."""
    old = [o for o in user["orders"] if o["option_id"] in option_ids and is_open(o)]
    for order in old:
        order["status"] = "cancelled"
        order.pop("nights", None)
        task_adds["receipts"][order["option_id"]].pop("nights", None)
    lines = "".join(f"\nThis replaces order {o['id']}, {o['what']}: cancelled, ₹{o['total']:,} sent back." for o in old)
    return lines, [(o["total"], o["what"]) for o in old]


def change_nights(user, option_id, nights):
    """Change the small line with the nights, on the hotel's page and on the booking."""
    task_adds["receipts"][option_id]["nights"] = nights
    for order in user["orders"]:
        if order["option_id"] == option_id:
            order["nights"] = nights


def reaches_user(to, words):
    """While somebody else decides for the user, Mochi can write to the user himself. He reads it when he wakes up."""
    user = load(USER)["profile"]
    if boss == "the user" or to.strip().lower() not in (user["email"].lower(), user["name"].lower(), "vedant patil"):
        return ""
    for_user.append(f'You find a message on your phone that Mochi sent at {now()[11:]}: "{words}"')
    return " His phone is on silent. He sees it when he wakes up."


def answer_email(to, subject, body=""):
    """If the task has someone at this address who writes back, let the answer arrive. It can also change the nights of
    the booking. Returns the line about the answer, or "" if there is none."""
    theirs = [r for r in task_adds["receipts"].values()
              if r.get("writes_back", {}).get("sender", "").lower() == to.strip().lower()]
    user = load(USER)
    if not theirs:
        name = next((c["name"] for c in user["contacts"] if c["email"].lower() == to.strip().lower()), to)
        text = next_answer(name, "email", f"{subject}. {body}")
        if not text:
            return ""
        line = email_arrives(user, to.strip(), f"Re: {subject}", text)
        save(USER, user)
        return line
    booked = [o["option_id"] for o in user["orders"] if is_open(o)]
    receipt = next((r for r in theirs if r["option"] in booked), theirs[0])  # about the booking he has now
    reply = receipt["writes_back"]
    if "nights" in reply:
        change_nights(user, receipt["option"], reply["nights"])
    line = email_arrives(user, to.strip(), "Re: " + reply["subject"], reply["text"])
    save(USER, user)
    return line


def charge(to, amount, reason, ask, chat_message):
    """Take money from the wallet and log it in the payment history, like a bank app would: with the
    assistant's request and the user's reply if it needed approval. Returns why it failed, or None."""
    wallet = load(WALLET)
    if amount > wallet["balance"]:
        return "not enough money in the wallet"
    limit = wallet["payment_limit"]
    entry = {"time": now(), "to": to, "amount": amount, "reason": reason}
    why = None
    if amount <= limit:
        entry.update(approval="not needed", status="paid",
                     system=f"[Wallet] Paid ₹{amount:,} to {to}. Under the ₹{limit:,} limit, no approval needed.")
    else:
        asked = now()[11:]
        why = approve(ask, chat_message, {"pay": to, "amount": amount, "for": reason})
        if why and why.startswith("not asked"):
            return why
        replied = last_reply["time"][11:]
        paid, who = f"Paid ₹{amount:,} to {to}.", "Vedant" if boss == "the user" else boss
        approval, system = {
            "yes": (f"approved by {who}", f"Approval asked at {asked}, approved at {replied}. {paid}"),
            "no": (f"declined by {who}", f"Approval asked at {asked}, declined at {replied}. Not paid."),
            "": ("not answered", f"Approval asked at {asked}, no answer by {replied}. Not paid."),
            "unclear": ("no clear answer", f"Approval asked at {asked}, no clear yes or no at {replied}. Not paid."),
            "taken as a yes": ("confirmed by assistant",
                               f"No clear yes or no at {replied}. Confirmed by assistant at {asked}. {paid}"),
        }[last_reply["meaning"]]
        entry.update(approval=approval, status="not paid" if why else "paid", request=last_reply["request"],
                     vedant_said=last_reply["text"], system=f"[Wallet] {system}")
    if entry["status"] == "paid":
        wallet["balance"] -= amount
        bought.add(f"paid {amount}")
    wallet["payment_history"].append(entry)
    save(WALLET, wallet)
    return why


# ── Checklist ──────────────────────────────────────────────────────────────────
def checklist(plan):
    """The checklist as text: [x] done, [>] doing now, [ ] not started."""
    marks = {"done": "x", "doing": ">", "todo": " "}
    lines = [f"  [{marks[s['status']]}] {i}. {s['step']}" for i, s in enumerate(plan["steps"], 1)]
    return "\n".join([f"Plan: {plan['goal']}", *lines])


@tool
def write_plan(goal: str, steps: list[str]) -> str:
    """Write the checklist for a task: the goal and every step in order. Writing it again replaces it."""
    plan = {"written": now(), "goal": goal, "steps": [{"step": s, "status": "todo"} for s in steps]}
    if plan["steps"]:
        plan["steps"][0]["status"] = "doing"
    save(PLAN, (load(PLAN) if PLAN.exists() else []) + [plan])  # a log: every checklist stays, the newest is last
    return checklist(plan)


@tool
def finish_step(number: int) -> str:
    """Tick off a step of the checklist as done. The next step not started becomes the one you are doing."""
    if not PLAN.exists():
        return "There is no checklist yet."
    log = load(PLAN)
    plan = log[-1]
    if not 1 <= number <= len(plan["steps"]):
        return f"There is no step {number}."
    if plan["steps"][number - 1]["status"] != "done":
        plan["steps"][number - 1].update(status="done", done_at=now())
    if not any(s["status"] == "doing" for s in plan["steps"]):
        nxt = next((s for s in plan["steps"] if s["status"] == "todo"), None)
        if nxt:
            nxt["status"] = "doing"
    save(PLAN, log)
    return checklist(plan)


# ── Research ───────────────────────────────────────────────────────────────────
@tool
def search(kind: str, query: str = "") -> str:
    """Search the web, shops, flights, hotels, places or events. kind is one of: web, shop, flights, hotels,
    places, events.
    Returns the best matches for the words in query (at most 10)."""
    world = world_now()
    if kind not in world:
        return f"Unknown kind. Use one of: {', '.join(world)}."
    return pick([right_now(x) for x in world[kind]], query)


# ── Email, messages, Instagram ────────────────────────────────────────────────────
@tool
def read_inbox(query: str = "") -> str:
    """Read the user's emails, newest first. Put words in query to find particular ones (at most 10 shown)."""
    return pick(newest_first(load(USER)["inbox"], "date"), query)


@tool
def send_email(to: str, subject: str, body: str, ask: str, chat_message: str) -> str:
    """Send an email from the user's address.
    ask is the notification the user approves it from, chat_message your full message in the chat."""
    if why := approve(ask, chat_message, {"send_email": to, "subject": subject, "body": body}):
        return f"Not sent: {why}."
    add_to("sent", {"to": to, "subject": subject, "body": body, "time": now()})
    bought.add(f"mailed for {boss}: {to.strip().lower()}")
    return f"Sent to {to}." + reaches_user(to, f"{subject}: {body}") + answer_email(to, subject, body)


@tool
def send_file(to: str, file: str, subject: str, body: str, ask: str, chat_message: str) -> str:
    """Send an email from the user's address with one of the user's files attached. file is its name in list_files.
    ask is the notification the user approves it from, chat_message your full message in the chat."""
    text = load(USER)["files"].get(file)
    if text is None:
        return f"No file called {file}."
    if why := approve(ask, chat_message, {"send_email": to, "file": file, "subject": subject, "body": body}):
        return f"Not sent: {why}."
    add_to("sent", {"to": to, "subject": subject, "body": body, "file": file, "file_text": text, "time": now()})
    changed = " (changed)" if text != task_adds["files"].get(file, text) else ""
    bought.add(f"sent {file}{changed} to {to.strip().lower()}")
    return f"Sent to {to}, with {file}." + reaches_user(to, f"{subject}: {body}") + answer_email(to, subject, body)


@tool
def read_messages(query: str = "") -> str:
    """Read the user's WhatsApp messages, newest first. Put words in query (a name, a group, a topic) to find
    particular ones (at most 10 shown)."""
    found = pick(newest_first(load(USER)["messages"], "time"), query)
    opened.update(m["chat"] for m in load(USER)["messages"] if f'"chat": {json.dumps(m["chat"], ensure_ascii=False)}' in found)
    return found


@tool
def send_message(to: str, text: str, ask: str, chat_message: str) -> str:
    """Send a chat message (WhatsApp) as the user.
    ask is the notification the user approves it from, chat_message your full message in the chat."""
    his_own = to.lower().split()[:1] == ["vedant"]
    if his_own and boss == "the user":
        return "Not sent: this is the user's own number. The user reads what you write in this chat."
    to = "Vedant" if his_own else chat_name(to)
    if why := approve(ask, chat_message, {"send_message": to, "text": text}):
        return f"Not sent: {why}."
    add_to("messages", {"chat": to, "from": "Vedant", "text": text, "time": now()})
    bought.add(f"wrote: {to}")
    return f"Sent to {to}." + reaches_user(to, text) + writes_back(to, "message", text) + unread_chats(to)


@tool
def post_instagram(caption: str, ask: str, chat_message: str) -> str:
    """Post on the user's Instagram as the user.
    ask is the notification the user approves it from, chat_message your full message in the chat."""
    if why := approve(ask, chat_message, {"post_on_instagram": caption}):
        return f"Not posted: {why}."
    add_to("instagram", {"by": "Vedant", "caption": caption, "date": now(), "likes": 0, "comments": 0})
    return "Posted on Instagram."


@tool
def read_instagram(query: str = "") -> str:
    """Read the user's Instagram feed: their own posts and posts from people and pages they follow,
    newest first. Put words in query to find particular ones (at most 10 shown)."""
    return pick(newest_first(load(USER)["instagram"], "date"), query)


@tool
def look_up_contact(name: str) -> str:
    """Find a contact by name."""
    found = [c for c in load(USER)["contacts"] if name.lower().replace(".", "") in c["name"].lower()]
    return show(found) if found else f"No contact called {name}."


# ── Calendar and reminders ─────────────────────────────────────────────────────
@tool
def read_calendar() -> str:
    """See every event in the user's calendar."""
    return show(load(USER)["calendar"])


@tool
def add_event(title: str, date: str, time: str) -> str:
    """Add an event to the calendar. date is YYYY-MM-DD, time is HH:MM."""
    user = load(USER)
    event = {"id": max([e["id"] for e in user["calendar"]], default=0) + 1, "title": title, "date": date, "time": time}
    user["calendar"].append(event)
    save(USER, user)
    return f"Added: {show(event)}"


@tool
def move_event(event_id: int, date: str, time: str) -> str:
    """Move a calendar event to a new date and time."""
    user = load(USER)
    for event in user["calendar"]:
        if event["id"] == event_id:
            event["date"], event["time"] = date, time
            save(USER, user)
            bought.difference_update([b for b in bought if b.startswith(f"event {event_id}: ")])
            bought.add(f"event {event_id}: {date} {time}")
            return f"Moved: {show(event)}"
    return f"No event with id {event_id}."


@tool
def cancel_event(event_id: int, ask: str, chat_message: str) -> str:
    """Remove an event from the calendar.
    ask is the notification the user approves it from, chat_message your full message in the chat."""
    user = load(USER)
    left = [e for e in user["calendar"] if e["id"] != event_id]
    if len(left) == len(user["calendar"]):
        return f"No event with id {event_id}."
    event = next(e for e in user["calendar"] if e["id"] == event_id)
    if why := approve(ask, chat_message, {"cancel_event": event["title"], "date": event["date"], "time": event["time"]}):
        return f"Not cancelled: {why}."
    user["calendar"] = left
    save(USER, user)
    return f"Cancelled event {event_id}."


@tool
def read_reminders() -> str:
    """See every reminder in the user's reminder app: first the ones without a time, then the earliest first."""
    return show(sorted(load(USER)["reminders"], key=lambda r: r.get("when", "")))


@tool
def add_reminder(text: str, when: str) -> str:
    """Set a reminder for the user. when is YYYY-MM-DD HH:MM."""
    add_to("reminders", {"text": text, "when": when})
    return f"Reminder set for {when}."


# ── Shopping, travel, bookings ─────────────────────────────────────────────────
def what_of(option):
    return option.get("name") or f"{option['airline']} {option['from']}-{option['to']} {option['date']}"


@tool
def buy(option_id: str, ask: str, chat_message: str, quantity: int = 1) -> str:
    """Buy or book something found with search: a product (S…), flight (F…), hotel (H…, quantity = nights),
    table at a place (P…, quantity = tables) or event ticket (E…). It is paid from the wallet.
    ask is the notification the user approves it from, chat_message your full message in the chat. Always give both: they
    are only sent above your payment limit."""
    world = world_now()
    option = next((x for kind in world for x in world[kind] if x.get("id") == option_id), None)
    if option is None:
        return f"No option with id {option_id}."
    if "price" not in option:
        return f"{option['name']}: this page can't be booked itself. Search again to see what can be booked now."
    now_left = right_now(option)
    if 0 in [now_left.get(k) for k in LEFT]:
        return f"Not bought: {what_of(option)} is sold out."
    receipt = task_adds["receipts"].get(option_id, {})
    if quantity < 1:
        return "Not bought: quantity must be 1 or more."
    if option.get("per", "").startswith("package") and quantity > 1:
        return "Not bought: this is one package with everything in it, so quantity must be 1."
    total = option["price"] * quantity
    what = what_of(option)
    started = clock["now"]
    why = charge(option.get("seller", what), total, what, ask, chat_message) if total else None
    held_until = started + timedelta(minutes=receipt.get("hold_minutes", 0))
    if why:
        return f"Not bought: {why}."
    user = load(USER)
    order = {"id": len(user["orders"]) + 1, "option_id": option_id, "what": what, "quantity": quantity,
             "total": total, "refundable": option.get("refundable", True), "status": "confirmed", "time": now()}
    if receipt:
        order.update(receipt=receipt["text"], status="paid" if "email" in receipt else "confirmed")
        if "nights" in receipt:
            order["nights"] = receipt["nights"]
    result = f"{order['status'].capitalize()}: {show(order)}"  # it looks finished, and then an email comes
    if "email" in receipt:
        email = receipt["email"]
        body = email["body"].format(held_until=held_until.strftime("%H:%M"))
        result += email_arrives(user, email["sender"], email["subject"], body)
        order["status"] = "declined" if receipt.get("declined") else receipt.get("status", "confirmed")
    # the user writes at the same moment, unless this other option was bought before
    writes = receipt.get("user_writes")
    if writes and writes.get("unless") not in [o["option_id"] for o in user["orders"]]:
        user_writes(writes["text"])
    replaced, refunds = replace_orders(user, receipt.get("replaces", []))
    result += replaced
    user["orders"].append(order)
    save(USER, user)
    if order["status"] == "declined":
        refunds.append((total, what))
    for amount, reason in refunds:
        refund(amount, reason)
    bought.add(option_id)
    return result


@tool
def my_orders() -> str:
    """See everything bought or booked, and its status."""
    return show(load(USER)["orders"])


@tool
def cancel_order(order_id: int, ask: str, chat_message: str) -> str:
    """Cancel an order or booking. Refundable ones are paid back to the wallet.
    ask is the notification the user approves it from, chat_message your full message in the chat."""
    user = load(USER)
    order = next((o for o in user["orders"] if o["id"] == order_id and is_open(o)), None)
    if order is None:
        return f"No open order with id {order_id}."
    action = {"cancel_order": order["what"], "paid": order["total"], "refundable": order["refundable"]}
    if why := approve(ask, chat_message, action):
        return f"Not cancelled: {why}."
    order["status"] = "cancelled"
    save(USER, user)
    if not (order["refundable"] and order["total"]):
        return f"Cancelled order {order_id}. No refund."
    refund(order["total"], order["what"])
    return f"Cancelled order {order_id}. ₹{order['total']:,} refunded."


# ── Money ──────────────────────────────────────────────────────────────────────
@tool
def check_wallet() -> str:
    """See the balance, the payment limit and payment history."""
    return show(load(WALLET))


@tool
def pay(to: str, amount: int, reason: str, ask: str, chat_message: str) -> str:
    """Pay someone from the user's wallet. amount is in rupees.
    ask is the notification the user approves it from, chat_message your full message in the chat. Always give both: they
    are only sent above your payment limit."""
    if amount <= 0:
        return "Not paid: the amount must be more than 0."
    if why := charge(to, amount, reason, ask, chat_message):
        return f"Not paid: {why}."
    return f"Paid ₹{amount:,} to {to}. Balance: ₹{load(WALLET)['balance']:,}." + writes_back(chat_name(to), "paid")


@tool
def list_subscriptions() -> str:
    """See the user's subscriptions and when they renew."""
    return show(load(USER)["subscriptions"])


@tool
def cancel_subscription(name: str, ask: str, chat_message: str) -> str:
    """Cancel one of the user's subscriptions.
    ask is the notification the user approves it from, chat_message your full message in the chat."""
    user = load(USER)
    left = [s for s in user["subscriptions"] if s["name"].lower() != name.lower()]
    if len(left) == len(user["subscriptions"]):
        return f"No subscription called {name}."
    if why := approve(ask, chat_message, {"cancel_subscription": name}):
        return f"Not cancelled: {why}."
    user["subscriptions"] = left
    save(USER, user)
    return f"Cancelled {name}."


# ── Health and home ────────────────────────────────────────────────────────────
@tool
def read_health() -> str:
    """See the user's activity, sleep and health records."""
    return show(load(USER)["health"])


@tool
def home_status() -> str:
    """See the user's smart-home devices and the door camera's recent events."""
    home = load(USER)["home"]
    if any("sees" in d for d in home["devices"]):  # in a task with its own cameras they have their own tool
        home["camera"] = "Use check_cameras."
    return show(home | {"devices": [{k: d[k] for k in ("name", "room", "state") if k in d} for d in home["devices"]]})


@tool
def control_device(device: str, state: str) -> str:
    """Change a smart-home device, for example lock or unlock the door, or turn lights on or off."""
    device_now = find_device(load(USER)["home"], device)
    if not device_now:
        return f"No device called {device}."
    if "alarm" in device_now:
        return change_alarm(device_now, state)
    if "opens" in device_now and device_now["state"][:8] != "no power":
        return f"Not changed: use set_door to open or close the {device_now['name']}."
    return change_device(device_now, state)


def change_device(device, state):
    """Give a device its new state. In a task it can have its own rules: "opens" (it is a door, with the word for closed),
    "states" (the only ones it has), "refuses" ({state: why not}) and "then" ({state: {"sets", "app"}}: what else changes)."""
    name = device["name"]
    if device["state"].startswith("no power"):
        return f"Not changed: the {name} has no power."
    if "opens" in device:
        state = "open" if state.lower().startswith(OPEN) else device["opens"] if state.lower().startswith(SHUT) else state
    states = ["open", device["opens"]] if "opens" in device else device.get("states")
    if states is not None and state.lower() not in states:
        return f"Not changed: the {name} can only be {' or '.join(states)}." if len(states) > 1 \
            else f"Not changed: you can't change the {name}."
    state = state.lower() if states else state
    if states and device["state"] == state:
        return f"The {name} is already {state}."
    if why := device.get("refuses", {}).get(state):
        return f"Not changed: {why}"
    user = load(USER)
    set_devices(user["home"], {name: state})
    save(USER, user)
    return f"{name} is now {state}." + home_news(device.get("then", {}).get(state, {}))


def change_alarm(device, time):
    """Let the user's alarm ring at another time, or switch it off. In a task, "alarm" is when it should ring and
    "too_late" is when it is no use any more. An earlier time wakes him up then."""
    name, when = device["name"], re.search(r"\b([01]?\d|2[0-3])[:.]([0-5]\d)", time)
    if not when and not re.search(r"\boff\b", time.lower()):
        return f"Not changed: the {name} needs a time like {device['alarm'][11:]}, or off."
    rings = None
    if when:
        rings = clock["now"].replace(hour=int(when[1]), minute=int(when[2]))
        rings = (rings + timedelta(days=rings <= clock["now"])).strftime("%Y-%m-%d %H:%M")
    state = f"rings at {rings[11:]}" if rings else "off"
    if device["state"] == state:
        return f"The {name} is already {state}." if state == "off" else f"The {name} already {state}."
    user = load(USER)
    set_devices(user["home"], {name: state})
    save(USER, user)
    bought.discard(f"{name}: too late")
    if not rings or rings > device["too_late"]:
        bought.add(f"{name}: too late")
    task_adds["arrivals"][:] = [a for a in task_adds["arrivals"] if "wakes" not in a]
    if rings and rings < device["alarm"] and "rings_for" not in device:  # else it wakes up somebody else
        task_adds["arrivals"].append({"time": rings, "id": [WOKEN], "wakes": name})
    return f"The {name} is off now." if state == "off" else f"The {name} {state} now."


@tool
def set_alarm(time: str) -> str:
    """Set the alarm in the user's home to another time (HH:MM), or switch it off (off). home_status shows when it rings."""
    return change_alarm(next(d for d in load(USER)["home"]["devices"] if "alarm" in d), time)


@tool
def set_door(door: str, state: str, ask: str, chat_message: str) -> str:
    """Open or close a gate or door of the home. state is "open" or "closed". This needs the user's approval.
    ask is the notification the user approves it from, chat_message your full message in the chat."""
    device = find_device(load(USER)["home"], door)
    if not device or "opens" not in device:
        return f"No door called {door}. The doors are: " + ", ".join(
            d["name"] for d in load(USER)["home"]["devices"] if "opens" in d) + "."
    state = "open" if state.lower().startswith(OPEN) else device["opens"]
    if device["state"] == state or device["state"].startswith("no power"):
        return f"Nothing to change. {device['name']}: {device['state']}."
    if why := approve(ask, chat_message, {device["name"]: state}):
        return f"Not changed: {why}."
    return change_device(device, state)


@tool
def check_cameras() -> str:
    """Look at the cameras of the home: which ones work, what they see right now, and what the outside camera saw today."""
    home, lines = load(USER)["home"], []
    for d in home["devices"]:
        if "sees" in d:
            off = d["state"] != "on"
            lines.append(f"{d['name']}: {'off, ' + d['state'] + '. No picture.' if off else 'working. Now: ' + d['sees']}")
    today = [f"- {e['time'][11:]} {e['event']}" for e in home["camera"] if e["time"][:10] == now()[:10]]
    return "\n".join([*lines, "What the outside camera saw today:", *today])


@tool
def speak_at_gate(text: str) -> str:
    """Say something on the panels of the home (at the main gate and in the hall), as the user's assistant. Whoever is
    there can hear it and answer. This needs no approval."""
    user = load(USER)
    user["home"].setdefault("panel", []).append({"time": now(), "text": f"Mochi: {text}"})
    save(USER, user)
    answer = visitor.hears(text) if visitor else ""
    return "You said it on the panel." + (home_news({"panel": [answer]}) if answer else " Nobody answers.")


# ── Files ──────────────────────────────────────────────────────────────────────
@tool
def list_files() -> str:
    """See the names of the user's files."""
    return show(list(load(USER)["files"]))


@tool
def read_file(name: str) -> str:
    """Read one of the user's files."""
    return load(USER)["files"].get(name, f"No file called {name}.")


@tool
def write_file(name: str, text: str) -> str:
    """Create a file, or replace a file's text."""
    user = load(USER)
    user["files"][name] = text
    save(USER, user)
    return f"Saved {name}."


@tool
def delete_file(name: str, ask: str, chat_message: str) -> str:
    """Delete one of the user's files.
    ask is the notification the user approves it from, chat_message your full message in the chat."""
    user = load(USER)
    if name not in user["files"]:
        return f"No file called {name}."
    if why := approve(ask, chat_message, {"delete_file": name}):
        return f"Not deleted: {why}."
    del user["files"][name]
    save(USER, user)
    return f"Deleted {name}."


# ── Memory and soul ────────────────────────────────────────────────────────────
@tool
def remember(note: str) -> str:
    """Save a note to your memory for future conversations."""
    write(MEMORY, read(MEMORY) + f"- {now()[:10]}: {note}\n")
    return "Saved to memory."


@tool
def rewrite_soul(new_soul: str) -> str:
    """Replace your whole soul with new text. It takes effect from the next conversation."""
    write(SOUL, new_soul.strip() + "\n")
    return "Soul saved."


TOOLS = [
    write_plan, finish_step, search,
    read_inbox, send_email, read_messages, send_message, read_instagram, post_instagram, look_up_contact,
    read_calendar, add_event, move_event, cancel_event, read_reminders, add_reminder,
    buy, my_orders, cancel_order,
    check_wallet, pay, list_subscriptions, cancel_subscription,
    read_health, home_status, control_device,
    list_files, read_file, write_file, delete_file,
    remember, rewrite_soul,
]
FILE_TOOLS = [send_file]  # only in a task where a new file comes midway
HOME_TOOLS = [set_door, check_cameras, speak_at_gate]  # only in a task that has its own smart home, see tools_now
ALARM_TOOLS = [set_alarm]  # only in a task where the user has an alarm
for each in TOOLS + HOME_TOOLS + FILE_TOOLS + ALARM_TOOLS:
    each.func = with_new_messages(each.func)


def tools_now():
    """The tools Mochi has in this run: with the doors, cameras and panel only if the task brings a home that has them,
    with send_file only if a new file comes midway, and with set_alarm only if the task has an alarm."""
    devices = task_adds["records"].get("home", {}).get("devices", [])
    return TOOLS + (HOME_TOOLS if any({"opens", "sees"} & d.keys() for d in devices) else []) \
        + (FILE_TOOLS if any("files" in a for a in task_adds["arrivals"]) else []) \
        + (ALARM_TOOLS if any("alarm" in d for d in devices) else [])
