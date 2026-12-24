"""Talk to Mochi in the terminal. Run: uv run chat.py

Every tool call and its result is printed, so you can see what the assistant does.
Every chat is one run with its own folder, results/<model>/chat/run_NNN/, holding copies of the starting files
(see start_run in agent/tools.py). After every turn it saves there:
  chat.json     the whole chat
  changes.diff  every line the assistant changed in user.json, wallet.json, memory.md and soul.md
"""

import difflib
import json
import sys

from agent import tools
from agent.agent import MODEL, build
from agent.models import HOSTS

sys.stdout.reconfigure(encoding="utf-8")  # so ₹ prints on every Windows terminal


# A run is one chat. If the assistant calls several tools at once, they run one by one in its order: they share files,
# and the user must see its requests in the order it sent them
CHAT = {"configurable": {"thread_id": "chat"}, "max_concurrency": 1}


def text(content):
    """A reply as plain text (some models send a list of parts)."""
    if isinstance(content, str):
        return content
    return "".join(part.get("text", "") for part in content if isinstance(part, dict))


def events(messages):
    """The chat as a simple list, in order. Each item is one of:
    {"user": ...}  {"notice": ... from the home app}  {"thinking": ...}  {"say": ...}  {"tool": name, "args": {...}}  {"result": ...}"""
    out = []
    for m in messages:
        if m.type == "human":
            out.append({"notice" if tools.NOTICE in text(m.content) or tools.APP in text(m.content) else "user": text(m.content)})
        elif m.type == "ai":
            thought = m.additional_kwargs.get("reasoning_content") or m.additional_kwargs.get("reasoning")
            if thought:
                out.append({"thinking": thought})
            if text(m.content).strip():
                out.append({"say": text(m.content).strip()})
            out += [{"tool": call["name"], "args": call["args"]} for call in m.tool_calls]
        elif m.type == "tool":
            out.append({"result": text(m.content)})
    return out


def changes(run):
    """Every line that differs between the starting files and this run's copies."""
    out = []
    for start in tools.START:
        before = tools.starting_text(start).splitlines()
        after = (run / start.name).read_text(encoding="utf-8").splitlines()
        out += difflib.unified_diff(before, after, f"start/{start.name}", f"run/{start.name}", lineterm="")
    return "\n".join(out)


def turn(assistant, run, message):
    """Send one message from the user, print every step the assistant takes, and save the chat so far.
    Every tool call takes a minute on the sandbox clock."""
    try:
        # "sync": the chat is saved before each next step, so Vedant sees all Mochi wrote before a request
        for step in assistant.stream({"messages": [("user", tools.stamped(message))]}, CHAT, stream_mode="updates",
                                     durability="sync"):
            for update in step.values():
                for m in (update or {}).get("messages", []):
                    if m.type == "tool":
                        print(f"  [result] {m.content}")
                        tools.tick(0 if m.name in tools.free else 1)
                    elif m.type == "ai":
                        for call in m.tool_calls:
                            print(f"  [tool] {call['name']} {call['args']}")
                        if text(m.content).strip():
                            print(f"\nMochi: {text(m.content).strip()}")
    finally:  # keep what happened even if the model or a tool crashed
        saved = {"model": MODEL, "host": HOSTS.get(MODEL), "events": events(assistant.get_state(CHAT).values.get("messages", []))}
        (run / "chat.json").write_text(json.dumps(saved, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        (run / "changes.diff").write_text(changes(run) + "\n", encoding="utf-8")


def main():
    run = tools.start_run("chat", model=MODEL)
    assistant = build()
    print(f"Mochi is ready ({MODEL}). Type 'quit' to stop. This run is saved in {run.relative_to(run.parents[3])}.")
    while (message := input("\nYou: ").strip()) != "quit":
        if message:
            turn(assistant, run, message)
    print(f"\nWhat changed in this run:\n{changes(run) or '(nothing)'}")


if __name__ == "__main__":
    main()
