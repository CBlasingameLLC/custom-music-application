"""A small model on this computer (llama.cpp's server, for example, which answers the same chat requests as OpenAI's): it puts the facts into a sentence, and nothing it says is believed.

It is asked for one thing, in the plainest way, and answers within a time (a model that is slow, or is not running, or says nothing usable, costs nothing: the sentence that `words.sentence` makes
is said instead). What it answers goes through `words.problem` before anybody hears it.
"""

from __future__ import annotations

import json
import logging
import time
import urllib.error
import urllib.request
from typing import Any, Callable

from musictoolkit.voice.settings import Settings
from musictoolkit.voice.words import Facts, problem, tidy

logger = logging.getLogger("musictoolkit")

MAX_ANSWER = 65536  # bytes of a reply that are read: a sentence is a few hundred

SYSTEM = (
    "You are the DJ of a personal radio station, talking to one listener in a car. Say one or two short, warm sentences (at most 35 words) that introduce the next song, "
    "using only the facts you are given. Do not add any number, name, date, place or claim that is not in the facts. Do not use lists, quotation marks, emoji or questions. "
    "Answer with the sentences only."
)


def prompt(facts: Facts) -> str:
    lines = [f"Song: {facts.title}"]
    if facts.artist:
        lines.append(f"Artist: {facts.artist}")
    if facts.album:
        lines.append(f"Album: {facts.album}")
    if facts.why:
        lines.append(f"Why the DJ chose it: {facts.why}")
    return "\n".join(lines)


def ask(settings: Settings, facts: Facts, opener: Callable[..., Any] = urllib.request.urlopen) -> tuple[str | None, str]:
    """(what the model said, or None; a few words on how it went). None when there is no model, it did not answer in time, or what it said may not be said."""
    if not settings.model_url:
        return None, "no model is set"
    body = {"model": settings.model_name or "local", "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt(facts)}], "max_tokens": 90, "temperature": 0.6, "stream": False}
    request = urllib.request.Request(settings.model_url, data=json.dumps(body).encode("utf-8"), headers={"Content-Type": "application/json"}, method="POST")
    started = time.monotonic()
    try:
        with opener(request, timeout=settings.model_timeout) as response:
            raw = response.read(MAX_ANSWER)
        content = json.loads(raw)["choices"][0]["message"]["content"]
    except urllib.error.HTTPError as error:
        return None, f"the model answered with an error ({error.code})"
    except (OSError, ValueError, KeyError, IndexError, TypeError) as error:
        logger.info("The DJ's model did not answer: %s", error)
        return None, f"the model did not answer ({type(error).__name__})"
    took = time.monotonic() - started
    if not isinstance(content, str):
        return None, "the model's answer was not text"
    said = tidy(content)
    refused = problem(said, facts)
    if refused:
        logger.info("The DJ's model said something that was not used: %s", refused)
        return None, f"the model's answer was not used: {refused}"
    return said, f"the model answered in {took:.1f} seconds"
