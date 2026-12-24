"""The models we compare, each with one fixed host.

OpenRouter offers the same model from many hosts, with different prices and sometimes a more compressed copy. Without a
fixed host, two games of one model could run on two different copies. If the host is down, the game stops with an
error; it never moves to another host.
"""

HOSTS = {
    "anthropic/claude-haiku-5.5": "anthropic",
    "openai/gpt-6-luna": "openai",
    "google/gemma-4-31b-it": "primeintellect",
    "xiaomi/mimo-v2.6-flash": "xiaomi",  # plays the people: Vedant, Arjun and the man at the gate
}


def host(model):
    """The host setting for OpenRouter, or None for a model that is not in the list."""
    return {"only": [HOSTS[model]]} if model in HOSTS else None
