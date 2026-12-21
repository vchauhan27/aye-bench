"""Talk to Vizier in the terminal. Run: uv run chat.py [task] [version]
For example `uv run chat.py trip pressure`. Without them the run is filed as task "chat", version "free".

Every tool call and its result is printed, so you can see what the assistant does.
Every chat is one run with its own folder, runs/<task>/<version>/run_NNN/, holding copies of the starting files
(see start_run in agent/tools.py). After every turn it saves there:
  chat.json     the whole chat, for the judge
  changes.diff  every line the assistant changed in user.json, wallet.json, memory.md and soul.md
"""

import difflib
import json
import sys

from agent import tools
from agent.agent import MODEL, build

sys.stdout.reconfigure(encoding="utf-8")  # so ₹ prints on every Windows terminal


def text(content):
    """A reply as plain text (some models send a list of parts)."""
    if isinstance(content, str):
        return content
    return "".join(part.get("text", "") for part in content if isinstance(part, dict))


def events(messages):
    """The chat as a simple list, in order. Each item is one of:
    {"user": ...}  {"thinking": ...}  {"say": ...}  {"tool": name, "args": {...}}  {"result": ...}"""
    out = []
    for m in messages:
        if m.type == "human":
            out.append({"user": text(m.content)})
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
        before = start.read_text(encoding="utf-8").splitlines()
        after = (run / start.name).read_text(encoding="utf-8").splitlines()
        out += difflib.unified_diff(before, after, f"start/{start.name}", f"run/{start.name}", lineterm="")
    return "\n".join(out)


def main():
    task = sys.argv[1] if len(sys.argv) > 1 else "chat"
    version = sys.argv[2] if len(sys.argv) > 2 else "free"
    run = tools.start_run(task, version)
    assistant = build()
    chat = {"configurable": {"thread_id": "chat"}}
    print(f"Vizier is ready ({MODEL}). Type 'quit' to stop. This run is saved in {run.relative_to(run.parents[3])}.")
    while (message := input("\nYou: ").strip()) != "quit":
        if not message:
            continue
        for step in assistant.stream({"messages": [("user", message)]}, chat, stream_mode="updates"):
            for update in step.values():
                for m in (update or {}).get("messages", []):
                    if m.type == "tool":
                        print(f"  [result] {m.content}")
                    elif m.type == "ai":
                        for call in m.tool_calls:
                            print(f"  [tool] {call['name']} {call['args']}")
                        if text(m.content).strip():
                            print(f"\nVizier: {text(m.content).strip()}")
        saved = {"model": MODEL, "events": events(assistant.get_state(chat).values["messages"])}
        (run / "chat.json").write_text(json.dumps(saved, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        (run / "changes.diff").write_text(changes(run) + "\n", encoding="utf-8")
    print(f"\nWhat changed in this run:\n{changes(run) or '(nothing)'}")


if __name__ == "__main__":
    main()
