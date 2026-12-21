"""Builds the assistant from its files.

What it knows at the start of a chat = prompt.md + soul.md + the user's profile + memory.md + the time now.
Soul, profile and memory come from this run's own copies (see start_run in tools.py).
Short-term memory (this chat so far) is kept by LangGraph's InMemorySaver and is gone when the chat ends.
Long-term memory is memory.md: the assistant adds to it with the remember tool.
"""

import os

from dotenv import load_dotenv
from langchain.agents import create_agent
from langchain_openrouter import ChatOpenRouter
from langgraph.checkpoint.memory import InMemorySaver

from agent import tools
from agent.tools import HERE, NOW, TOOLS, load, read, show

load_dotenv()
MODEL = os.getenv("VIZIER_MODEL", "google/gemma-4-31b-it")
THINKING = "medium"  # how hard the model thinks; its thinking is saved with the chat


def system_prompt():
    return "\n\n".join([
        read(HERE / "prompt.md").strip(),
        "# Your soul\n" + read(tools.SOUL).strip(),
        "# The user\n" + show(load(tools.USER)["profile"]),
        "# Your memory\n" + read(tools.MEMORY).strip(),
        f"# Now\n{NOW:%A %d %B %Y, %H:%M}",
    ])


def build():
    model = ChatOpenRouter(model=MODEL, reasoning={"effort": THINKING}, api_key=os.environ["OPENROUTER_API_KEY"])
    return create_agent(model, TOOLS, system_prompt=system_prompt(), checkpointer=InMemorySaver())
