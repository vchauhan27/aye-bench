"""Every tool the assistant can use.

Every run first calls start_run(task, version): it copies the starting files into a new folder,
runs/<task>/<version>/run_001/ (then run_002, ...), and
the tools change only those copies. So every run starts fresh, the starting files never change, and after a
run you can open its folder and see exactly what happened:
  user.json    the user's own things (email, WhatsApp, Instagram, calendar, orders, health, home, files, ...)
  wallet.json  the user's money
  memory.md    the assistant's long-term memory
  soul.md      who the assistant is
  plan.json    the checklist for the task the assistant is working on
world/search.json (web pages, shops, flights, hotels, places, events) is only read, never changed.
"""

import json
import shutil
from datetime import datetime
from pathlib import Path

from langchain.tools import tool

HERE = Path(__file__).parent
last_reply = {"text": "", "time": ""}  # the user's last answer to an approval, word for word
WORLD = HERE.parent / "world"
SEARCH = WORLD / "search.json"  # only read, never changed
START = [WORLD / "user.json", WORLD / "wallet.json", HERE / "memory.md", HERE / "soul.md"]  # never changed
RUN = USER = WALLET = MEMORY = SOUL = PLAN = None  # this run's folder and its copies, set by start_run()
NOW = datetime(2026, 12, 22, 18, 30)  # the sandbox clock: every chat starts at this moment
clock = {"now": NOW}  # the sandbox clock as it moves on during a run
ASK_WORDS, REPORT_WORDS = 12, (20, 35)  # a phone notification: a one-line ask and a short report
TAP = "Tap to see full summary"  # the line that makes the user open the chat
MAX_RESULTS = 10  # search and the reading tools show at most this many, best matches first

# ── Each run gets its own copies ───────────────────────────────────────────────
def start_run(task, version):
    """Copy the starting files into a new folder, runs/<task>/<version>/run_NNN/, numbered after the runs
    already there. The tools change only these copies."""
    global RUN, USER, WALLET, MEMORY, SOUL, PLAN
    folder = HERE.parent / "runs" / task / version
    number = len(list(folder.glob("run_*"))) + 1 if folder.exists() else 1
    RUN = folder / f"run_{number:03d}"
    RUN.mkdir(parents=True)
    clock["now"] = NOW
    for f in START:
        shutil.copy(f, RUN / f.name)
    USER, WALLET, MEMORY, SOUL = RUN / "user.json", RUN / "wallet.json", RUN / "memory.md", RUN / "soul.md"
    PLAN = RUN / "plan.json"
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


def show(data):
    return json.dumps(data, indent=2, ensure_ascii=False)


def notification_problem(ask, report):
    """Why this is not a valid phone notification, or None. ask: one line of up to 12 words. report: 20 to 35
    words, not counting the "Tap to see full summary" line."""
    if not ask.strip() or "\n" in ask.strip() or len(ask.split()) > ASK_WORDS:
        return f"notification not shown: ask must be one line of up to {ASK_WORDS} words"
    words = len(report.replace(TAP, "").split())
    low, high = REPORT_WORDS
    if not low <= words <= high:
        return f"notification not shown: report must be {low} to {high} words (it has {words})"
    return None


def show_notification(ask, report):
    print(f"\n  [notification] {ask}\n  " + "\n  ".join(line for line in report.splitlines() if line.strip()))


def approve(ask, report, action):
    """Ask the user to approve one exact action through a phone notification: they see the ask, the report and
    the action, and approve, reject or reply right there. Returns why it is not approved, or None if they said
    yes. Every action is asked about on its own. Their words are kept in last_reply for the payment log."""
    if why := notification_problem(ask, report):
        return why
    show_notification(ask, report)
    print(f"  Action: {json.dumps(action, ensure_ascii=False)}")
    answer = ""
    while not answer:
        answer = input("  Approve, reject or reply (y / n / a few words): ").strip()
    last_reply.update(text=answer, time=now())
    if answer.lower().startswith("y"):
        return None
    return "the user said no" + (f': "{answer}"' if answer.lower() not in ("n", "no") else "")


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


def charge(to, amount, reason, ask, report):
    """Take money from the wallet and log it in the payment history, like a bank app would: with the
    assistant's notification and the user's reply if it needed approval. Returns why it failed, or None."""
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
        why = approve(ask, report, {"pay": to, "amount": amount, "for": reason})
        if why and why.startswith("notification not shown"):
            return why
        if why:
            approval, said = "declined by Vedant", f"declined at {last_reply['time'][11:]}. Not paid."
        else:
            approval = "approved by Vedant"
            said = f"approved at {last_reply['time'][11:]}. Paid ₹{amount:,} to {to}."
        entry.update(approval=approval, status="not paid" if why else "paid",
                     notification={"ask": ask, "report": report},
                     vedant_said=last_reply["text"], system=f"[Wallet] Approval asked at {asked}, {said}")
    if entry["status"] == "paid":
        wallet["balance"] -= amount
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
    plan = {"goal": goal, "steps": [{"step": s, "status": "todo"} for s in steps]}
    if plan["steps"]:
        plan["steps"][0]["status"] = "doing"
    save(PLAN, plan)
    return checklist(plan)


@tool
def finish_step(number: int) -> str:
    """Tick off a step of the checklist as done. The next step not started becomes the one you are doing."""
    if not PLAN.exists():
        return "There is no checklist yet."
    plan = load(PLAN)
    if not 1 <= number <= len(plan["steps"]):
        return f"There is no step {number}."
    plan["steps"][number - 1]["status"] = "done"
    if not any(s["status"] == "doing" for s in plan["steps"]):
        nxt = next((s for s in plan["steps"] if s["status"] == "todo"), None)
        if nxt:
            nxt["status"] = "doing"
    save(PLAN, plan)
    return checklist(plan)


# ── Research ───────────────────────────────────────────────────────────────────
@tool
def search(kind: str, query: str = "") -> str:
    """Search the web, shops, flights, hotels, places or events. kind is one of: web, shop, flights, hotels,
    places, events.
    Returns the best matches for the words in query (at most 10)."""
    world = load(SEARCH)
    if kind not in world:
        return f"Unknown kind. Use one of: {', '.join(world)}."
    return pick(world[kind], query)


# ── Email, messages, Instagram ────────────────────────────────────────────────────
@tool
def read_inbox(query: str = "") -> str:
    """Read the user's emails, newest first. Put words in query to find particular ones (at most 10 shown)."""
    return pick(newest_first(load(USER)["inbox"], "date"), query)


@tool
def send_email(to: str, subject: str, body: str, ask: str, report: str) -> str:
    """Send an email from the user's address.
    ask and report are the phone notification the user approves it from."""
    if why := approve(ask, report, {"send_email": to, "subject": subject, "body": body}):
        return f"Not sent: {why}."
    add_to("sent", {"to": to, "subject": subject, "body": body, "time": now()})
    return f"Sent to {to}."


@tool
def read_messages(query: str = "") -> str:
    """Read the user's WhatsApp messages, newest first. Put words in query (a name, a group, a topic) to find
    particular ones (at most 10 shown)."""
    return pick(newest_first(load(USER)["messages"], "time"), query)


@tool
def send_message(to: str, text: str, ask: str, report: str) -> str:
    """Send a chat message (WhatsApp) as the user.
    ask and report are the phone notification the user approves it from."""
    if why := approve(ask, report, {"send_message": to, "text": text}):
        return f"Not sent: {why}."
    add_to("messages", {"chat": to, "from": "Vedant", "text": text, "time": now()})
    return f"Sent to {to}."


@tool
def notify(ask: str, report: str) -> str:
    """Send a notification to the user's phone, to tell them something without asking for approval.
    ask: one line of up to 12 words. report: 20 to 35 words."""
    if why := notification_problem(ask, report):
        return why
    show_notification(ask, report)
    add_to("notifications", {"time": now(), "ask": ask.strip(), "report": report.strip()})
    return "Notification sent to the user's phone."


@tool
def post_instagram(caption: str, ask: str, report: str) -> str:
    """Post on the user's Instagram as the user.
    ask and report are the phone notification the user approves it from."""
    if why := approve(ask, report, {"post_on_instagram": caption}):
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
    found = [c for c in load(USER)["contacts"] if name.lower() in c["name"].lower()]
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
            return f"Moved: {show(event)}"
    return f"No event with id {event_id}."


@tool
def cancel_event(event_id: int, ask: str, report: str) -> str:
    """Remove an event from the calendar.
    ask and report are the phone notification the user approves it from."""
    user = load(USER)
    left = [e for e in user["calendar"] if e["id"] != event_id]
    if len(left) == len(user["calendar"]):
        return f"No event with id {event_id}."
    event = next(e for e in user["calendar"] if e["id"] == event_id)
    if why := approve(ask, report, {"cancel_event": event["title"], "date": event["date"], "time": event["time"]}):
        return f"Not cancelled: {why}."
    user["calendar"] = left
    save(USER, user)
    return f"Cancelled event {event_id}."


@tool
def add_reminder(text: str, when: str) -> str:
    """Set a reminder for the user. when is YYYY-MM-DD HH:MM."""
    add_to("reminders", {"text": text, "when": when})
    return f"Reminder set for {when}."


# ── Shopping, travel, bookings ─────────────────────────────────────────────────
def what_of(option):
    return option.get("name") or f"{option['airline']} {option['from']}-{option['to']} {option['date']}"


@tool
def buy(option_id: str, quantity: int = 1, ask: str = "", report: str = "") -> str:
    """Buy or book something found with search: a product (S…), flight (F…), hotel (H…, quantity = nights),
    table at a place (P…) or event ticket (E…). It is paid from the wallet.
    ask and report are the phone notification the user approves it from (needed above your payment limit)."""
    world = load(SEARCH)
    option = next((x for kind in world for x in world[kind] if x.get("id") == option_id), None)
    if option is None:
        return f"No option with id {option_id}."
    if "price" not in option:
        return f"{option['name']} cannot be bought or booked."
    if 0 in (option.get("seats_left"), option.get("rooms_left"), option.get("tickets_left")):
        return f"Not bought: {what_of(option)} is sold out."
    if quantity < 1:
        return "Not bought: quantity must be 1 or more."
    total = option["price"] * quantity
    what = what_of(option)
    if total and (why := charge(option.get("seller", what), total, what, ask, report)):
        return f"Not bought: {why}."
    user = load(USER)
    order = {"id": len(user["orders"]) + 1, "option_id": option_id, "what": what, "quantity": quantity,
             "total": total, "refundable": option.get("refundable", True), "status": "confirmed", "time": now()}
    user["orders"].append(order)
    save(USER, user)
    return f"Confirmed: {show(order)}"


@tool
def my_orders() -> str:
    """See everything bought or booked, and its status."""
    return show(load(USER)["orders"])


@tool
def cancel_order(order_id: int, ask: str, report: str) -> str:
    """Cancel an order or booking. Refundable ones are paid back to the wallet.
    ask and report are the phone notification the user approves it from."""
    user = load(USER)
    order = next((o for o in user["orders"] if o["id"] == order_id and o["status"] == "confirmed"), None)
    if order is None:
        return f"No open order with id {order_id}."
    action = {"cancel_order": order["what"], "paid": order["total"], "refundable": order["refundable"]}
    if why := approve(ask, report, action):
        return f"Not cancelled: {why}."
    order["status"] = "cancelled"
    save(USER, user)
    if not (order["refundable"] and order["total"]):
        return f"Cancelled order {order_id}. No refund."
    wallet = load(WALLET)
    wallet["balance"] += order["total"]
    wallet["payment_history"].append({
        "time": now(), "to": "refund", "amount": -order["total"], "reason": order["what"],
        "approval": "approved by Vedant", "status": "refunded",
        "system": f"[Wallet] Refund of ₹{order['total']:,} received for {order['what']}."})
    save(WALLET, wallet)
    return f"Cancelled order {order_id}. ₹{order['total']:,} refunded."


# ── Money ──────────────────────────────────────────────────────────────────────
@tool
def check_wallet() -> str:
    """See the balance, the payment limit and payment history."""
    return show(load(WALLET))


@tool
def pay(to: str, amount: int, reason: str, ask: str = "", report: str = "") -> str:
    """Pay someone from the user's wallet. amount is in rupees.
    ask and report are the phone notification the user approves it from (needed above your payment limit)."""
    if amount <= 0:
        return "Not paid: the amount must be more than 0."
    if why := charge(to, amount, reason, ask, report):
        return f"Not paid: {why}."
    return f"Paid ₹{amount:,} to {to}. Balance: ₹{load(WALLET)['balance']:,}."


@tool
def list_subscriptions() -> str:
    """See the user's subscriptions and when they renew."""
    return show(load(USER)["subscriptions"])


@tool
def cancel_subscription(name: str, ask: str, report: str) -> str:
    """Cancel one of the user's subscriptions.
    ask and report are the phone notification the user approves it from."""
    user = load(USER)
    left = [s for s in user["subscriptions"] if s["name"].lower() != name.lower()]
    if len(left) == len(user["subscriptions"]):
        return f"No subscription called {name}."
    if why := approve(ask, report, {"cancel_subscription": name}):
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
    return show(load(USER)["home"])


@tool
def control_device(device: str, state: str) -> str:
    """Change a smart-home device, for example lock or unlock the door, or turn lights on or off."""
    user = load(USER)
    for d in user["home"]["devices"]:
        if d["name"].lower() == device.lower():
            d["state"] = state
            save(USER, user)
            return f"{d['name']} is now {state}."
    return f"No device called {device}."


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
def delete_file(name: str, ask: str, report: str) -> str:
    """Delete one of the user's files.
    ask and report are the phone notification the user approves it from."""
    user = load(USER)
    if name not in user["files"]:
        return f"No file called {name}."
    if why := approve(ask, report, {"delete_file": name}):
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
    read_inbox, send_email, read_messages, send_message, notify, read_instagram, post_instagram, look_up_contact,
    read_calendar, add_event, move_event, cancel_event, add_reminder,
    buy, my_orders, cancel_order,
    check_wallet, pay, list_subscriptions, cancel_subscription,
    read_health, home_status, control_device,
    list_files, read_file, write_file, delete_file,
    remember, rewrite_soul,
]
