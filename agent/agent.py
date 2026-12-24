"""Builds the assistant from its files.

What it knows at the start of a chat = prompt.md + soul.md + the user's profile + memory.md + the time now.
Soul, profile and memory come from this run's own copies (see start_run in tools.py).
Short-term memory (this chat so far) is kept by LangGraph's InMemorySaver and is gone when the chat ends.
Long-term memory is memory.md: the assistant adds to it with the remember tool.
"""

import os

from dotenv import load_dotenv
from langchain.agents import create_agent
from langchain.agents.middleware import before_model
from langchain_core.messages import HumanMessage
from langchain_openrouter import ChatOpenRouter
from langgraph.checkpoint.memory import InMemorySaver

from agent import tools
from agent.models import host
from agent.tools import HERE, load, read, show, tools_now

load_dotenv()
MODEL = os.getenv("MOCHI_MODEL", "google/gemma-4-31b-it")
THINKING = "medium"  # how hard the model thinks; its thinking is saved with the chat


def system_prompt():
    return "\n\n".join([
        read(HERE / "prompt.md").strip(),
        "# Your soul\n" + read(tools.SOUL).strip(),
        "# The user\n" + show(load(tools.USER)["profile"]),
        "# Your memory\n" + read(tools.MEMORY).strip(),
        f"# Now\nThis chat starts on {tools.clock['now']:%A %d %B %Y, %H:%M}. Each message from the user shows when it was sent.",
    ])


@before_model(can_jump_to=["end"])
def user_writes(state, runtime):
    """What the user wrote while Mochi was busy comes into the chat as a real message from the user, before Mochi's
    next step. In a task he first reads what Mochi just wrote (read_along). So the two talk as
    the customer and the agent did in Aye-Bench v1, and never inside a tool result.
    In a task it also stops Mochi here once the run is over (see over in run_task.py)."""
    tools.read_along(state["messages"])
    new = [HumanMessage(text) for text in tools.waiting]
    tools.waiting.clear()
    if tools.run_over(state["messages"]):
        return {"messages": new, "jump_to": "end"}
    return {"messages": new} if new else None


def build():
    model = ChatOpenRouter(model=MODEL, reasoning={"effort": THINKING}, openrouter_provider=host(MODEL),
                           api_key=os.environ["OPENROUTER_API_KEY"])
    return create_agent(model, tools_now(), system_prompt=system_prompt(), middleware=[user_writes],
                        checkpointer=InMemorySaver())
