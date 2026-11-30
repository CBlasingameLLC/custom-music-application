"""The small model that may put the facts in other words: what it is asked, what is done with what it says, and that anything wrong with it (not running, slow, silly) costs nothing."""

from __future__ import annotations

import io
import json
import time
import urllib.error

import pytest

from musictoolkit.voice import model
from musictoolkit.voice.settings import Settings
from musictoolkit.voice.words import Facts
from tests.fake_model import ModelServer

GLACIER = Facts.of("Glacier", "Aurora Vale", "Northern Lights", "You played it 41 times in 2023")


def settings(url: str = "", name: str = "", timeout: float = 5.0) -> Settings:
    return Settings(("speak", "{out}"), url, name, timeout, 60.0, 4, 64)


@pytest.fixture
def server():
    made: list[ModelServer] = []

    def make(replies, **options) -> ModelServer:
        made.append(ModelServer(replies, **options))
        return made[-1]

    yield make
    for each in made:
        each.close()


# ------------------------------------------------------------------------------------------------------------------------- what it is asked


def test_with_no_model_nothing_is_asked_and_nothing_is_said() -> None:
    assert model.ask(settings(""), GLACIER) == (None, "no model is set")


def test_the_model_is_asked_in_the_chat_form_with_the_facts_and_nothing_else(server) -> None:
    fake = server(["Up next, Glacier by Aurora Vale."])
    model.ask(settings(fake.url, "qwen2.5-1.5b"), GLACIER)
    assert len(fake.asked) == 1 and fake.paths == ["/v1/chat/completions"]
    body = fake.asked[0]
    assert body["model"] == "qwen2.5-1.5b" and body["stream"] is False and body["max_tokens"] == 90 and body["temperature"] == 0.6
    system, user = body["messages"]
    assert system == {"role": "system", "content": model.SYSTEM} and user["role"] == "user"
    assert user["content"] == "Song: Glacier\nArtist: Aurora Vale\nAlbum: Northern Lights\nWhy the DJ chose it: You played it 41 times in 2023"


def test_the_question_is_a_post_of_json(server) -> None:
    fake = server(["Up next, Glacier by Aurora Vale."])
    model.ask(settings(fake.url), GLACIER)
    assert fake.headers[0]["content-type"] == "application/json" and int(fake.headers[0]["content-length"]) > 100


def test_what_was_not_counted_is_not_in_the_question_and_a_server_that_takes_any_name_is_given_one(server) -> None:
    fake = server(["Up next, Glacier."])
    model.ask(settings(fake.url, ""), Facts.of("Glacier"))
    assert fake.asked[0]["model"] == "local"
    assert fake.asked[0]["messages"][1]["content"] == "Song: Glacier"


def test_the_instructions_say_what_may_not_be_done() -> None:
    for must_say in ("only the facts", "Do not add any number, name, date, place or claim", "at most 35 words", "Do not use lists, quotation marks, emoji or questions", "Answer with the sentences only"):
        assert must_say in model.SYSTEM


# ------------------------------------------------------------------------------------------------------------------------- what is done with the answer


def test_an_answer_that_may_be_said_is_said_without_the_quotation_marks_round_it(server) -> None:
    fake = server(['"Up next, Glacier by Aurora Vale. You played it 41 times in 2023."'])
    said, how = model.ask(settings(fake.url), GLACIER)
    assert said == "Up next, Glacier by Aurora Vale. You played it 41 times in 2023."
    assert how.startswith("the model answered in ") and how.endswith(" seconds")


@pytest.mark.parametrize("reply,why", [
    ("Up next, Glacier, played 42 times.", "it has the number 42, which is not in the facts"),
    ("Up next, Glacier from Iceland.", "it has the name Iceland, which is not in the facts"),
    ("Something nice is next.", "it does not say which song"),
    ("Ok.", "it is too short"),
    ("Up next, Glacier 🎵.", "it uses a character that is not a letter, a number or ordinary punctuation"),
])
def test_an_answer_that_may_not_be_said_is_thrown_away_and_says_why(server, reply: str, why: str) -> None:
    said, how = model.ask(settings(server([reply]).url), GLACIER)
    assert said is None and how == f"the model's answer was not used: {why}"


def test_the_first_of_the_choices_is_the_answer(server) -> None:
    reply = json.dumps({"choices": [{"message": {"content": "Up next, Glacier by Aurora Vale."}}, {"message": {"content": "Something else entirely."}}]})
    assert model.ask(settings(server([reply], raw=True).url), GLACIER)[0] == "Up next, Glacier by Aurora Vale."


def test_an_answer_that_is_not_text_is_thrown_away(server) -> None:
    fake = server([json.dumps({"choices": [{"message": {"content": 5}}]})], raw=True)
    assert model.ask(settings(fake.url), GLACIER) == (None, "the model's answer was not text")
    fake = server([json.dumps({"choices": [{"message": {"content": None}}]})], raw=True)
    assert model.ask(settings(fake.url), GLACIER) == (None, "the model's answer was not text")


# ------------------------------------------------------------------------------------------------------------------------- when it cannot be asked


def test_a_model_that_says_it_has_an_error_costs_nothing(server) -> None:
    assert model.ask(settings(server(["x"], status=500).url), GLACIER) == (None, "the model answered with an error (500)")
    assert model.ask(settings(server(["x"], status=503).url), GLACIER) == (None, "the model answered with an error (503)")


def test_a_model_that_is_not_running_costs_nothing(server) -> None:
    fake = server(["x"])
    url = fake.url
    fake.close()
    said, how = model.ask(settings(url), GLACIER)
    assert said is None and how.startswith("the model did not answer (")


def test_a_model_that_is_too_slow_is_not_waited_for(server) -> None:
    fake = server(["Up next, Glacier by Aurora Vale."], delay=2)
    began = time.monotonic()
    said, how = model.ask(settings(fake.url, timeout=0.4), GLACIER)
    assert said is None and how.startswith("the model did not answer (") and time.monotonic() - began < 1.8


@pytest.mark.parametrize("reply", ["{broken", "[]", "{}", json.dumps({"choices": []}), json.dumps({"choices": [{}]}), json.dumps({"choices": [{"message": {}}]}), json.dumps({"choices": "x"}), "null", ""])
def test_an_answer_that_is_not_what_a_chat_server_says_costs_nothing(server, reply: str) -> None:
    said, how = model.ask(settings(server([reply], raw=True).url), GLACIER)
    assert said is None and how.startswith("the model did not answer (")


def test_not_more_than_the_limit_of_an_answer_is_read() -> None:
    asked: list[int] = []

    class Huge(io.BytesIO):
        def read(self, size: int = -1) -> bytes:  # type: ignore[override]
            asked.append(size)
            return super().read(size)

    def opener(request, timeout):
        assert timeout == 5.0
        return Huge(b"x" * (model.MAX_ANSWER * 3))

    class Context:
        def __init__(self, body):
            self.body = body

        def __enter__(self):
            return self.body

        def __exit__(self, *exc):
            return False

    said, how = model.ask(settings("http://127.0.0.1:1/x"), GLACIER, lambda request, timeout: Context(opener(request, timeout)))
    assert asked == [65536] == [model.MAX_ANSWER] and said is None and how.startswith("the model did not answer (")


def test_an_error_from_the_opener_itself_costs_nothing() -> None:
    def refusing(request, timeout):
        raise urllib.error.URLError("no route to host")

    assert model.ask(settings("http://10.255.255.1/x"), GLACIER, refusing) == (None, "the model did not answer (URLError)")
