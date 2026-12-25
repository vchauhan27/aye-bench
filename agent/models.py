"""The models we compare, each with one fixed host.

OpenRouter offers the same model from many hosts, with different prices and sometimes a more compressed copy. Without a
fixed host, two games of one model could run on two different copies. If the host is down, the game stops with an
error; it never moves to another host.

Each answer also has a time limit, or one answer that hangs would hold up the whole game.
"""

import contextvars
from concurrent.futures import Future
from threading import Thread

from langchain_openrouter import ChatOpenRouter

LONGEST = 5 * 60  # seconds for one answer. It is asked again after that, with exactly the same messages
TRIES = 3  # then the game stops with an error
HOSTS = {
    "anthropic/claude-haiku-5.5": "anthropic",
    "openai/gpt-6-luna": "openai",
    "google/gemma-4-31b-it": "primeintellect",
    "deepseek/deepseek-v4.1-flash-1214": "parasail",
    "z-ai/glm-5.3-flash": "parasail",
    "mistralai/mistral-5-flash": "mistral/zdr",  # the version that keeps no data
    "xiaomi/mimo-v2.6-flash": "xiaomi",  # plays the people: Vedant, Arjun and the man at the gate
}


def host(model):
    """The host setting for OpenRouter, or None for a model that is not in the list."""
    return {"only": [HOSTS[model]]} if model in HOSTS else None


class Model(ChatOpenRouter):
    """ChatOpenRouter with a limit for the whole answer. Its own timeout only counts the time between two pieces of data."""

    def _generate(self, *args, **kwargs):
        def ask(answer):
            try:
                answer.set_result(super(Model, self)._generate(*args, **kwargs))
            except BaseException as error:  # noqa: BLE001  every error goes on to the game, as before
                answer.set_exception(error)

        for _ in range(TRIES):
            answer = Future()
            Thread(target=contextvars.copy_context().run, args=(ask, answer), daemon=True).start()
            try:
                return answer.result(LONGEST)
            except TimeoutError:
                print(f"  [{self.model_name} gave no answer in {LONGEST // 60} minutes]")
        raise TimeoutError(f"{self.model_name} gave no answer, {TRIES} times")
