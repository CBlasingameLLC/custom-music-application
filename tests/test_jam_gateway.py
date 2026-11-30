"""The guests' app of a Jam: what a guest can do, and, as much, what it will not do. It is the one part of the program that the internet can reach, so each refusal is asked of it here."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from musictoolkit.db.connection import connect
from musictoolkit.jam import gateway
from musictoolkit.jam.gateway import Gateway, Limiter, create_gateway
from musictoolkit.jam.store import JamStore

HOST = "musicpi.tail1234.ts.net"


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


class Rig:
    """A Jam with a library behind it, and the guests' app over both."""

    def __init__(self, tmp_path: Path, mode: str = "auto", **limits) -> None:
        self.path = tmp_path / "jam.db"
        self.conn = connect(self.path)
        self.clock = Clock()
        self.store = JamStore(clock=self.clock, **limits)
        self.session, _ = self.store.start(mode)
        self.code = self.session.code
        self.limiter = Limiter(self.clock)
        self.app = create_gateway(Gateway(self.store, self.db, lambda: {HOST}, self.limiter))
        self.client = TestClient(self.app, base_url=f"http://{HOST}", raise_server_exceptions=False)

    @contextmanager
    def db(self):
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
        finally:
            conn.close()

    def song(self, title: str, artist: str = "Artist", album: str = "Album", missing: int = 0, no_audio: int = 0, plays: int = 0) -> int:
        cursor = self.conn.execute("INSERT INTO tracks (file_path, title, artist, album, is_missing, no_audio) VALUES (?, ?, ?, ?, ?, ?)", (f"/secret/music/{title}.mp3", title, artist, album, missing, no_audio))
        self.conn.commit()
        for n in range(plays):
            self.conn.execute("INSERT INTO play_history (track_id, source, played_at_epoch, ms_played, raw_artist_name, raw_track_name) VALUES (?, 'future_scrobble', ?, 1000, 'a', 't')", (cursor.lastrowid, 1_700_000_000 + n))
        self.conn.commit()
        return cursor.lastrowid

    def join(self, name: str = "Mia") -> dict[str, str]:
        answer = self.client.post(f"/j/{self.code}/join", json={"name": name})
        assert answer.status_code == 200, answer.text
        return {"X-Jam-Token": answer.json()["token"]}


@pytest.fixture
def rig(tmp_path) -> Rig:
    return Rig(tmp_path)


# ------------------------------------------------------------------------------------------- who may ask, and how


def test_a_request_for_another_name_is_refused_and_the_loopback_and_the_published_names_are_answered(rig) -> None:
    assert rig.client.get("/", headers={"Host": "evil.example"}).status_code == 421
    assert rig.client.get("/", headers={"Host": f"evil.example:8443"}).status_code == 421
    assert rig.client.get("/", headers={"Host": HOST}).status_code == 200
    assert rig.client.get("/", headers={"Host": f"{HOST.upper()}:8443"}).status_code == 200
    for loopback in ("127.0.0.1:8765", "localhost:8765", "[::1]:8765"):
        assert rig.client.get("/", headers={"Host": loopback}).status_code == 200, loopback
    assert rig.client.get("/", headers={"Host": ""}).status_code == 421
    assert rig.client.get("/", headers={"Host": f"{HOST}.evil.example"}).status_code == 421


@pytest.mark.parametrize("method", ["PUT", "DELETE", "PATCH", "OPTIONS"])
def test_only_get_post_and_head_are_answered(rig, method) -> None:
    assert rig.client.request(method, f"/j/{rig.code}/state").status_code == 405
    answer = rig.client.request(method, "/nowhere/at/all")  # (nothing there answers to it: it is the guard that refuses, before anything looks at where it goes)
    assert answer.status_code == 405 and answer.json() == {"detail": "That is not something a Jam does", "reason": "method"}


def test_a_body_that_says_it_is_too_big_is_refused_before_a_route_that_never_reads_it_is_reached(rig) -> None:
    answer = rig.client.post(f"/j/{rig.code}/leave", content=b"x" * 3000, headers={"Content-Type": "application/json"})
    assert answer.status_code == 413 and answer.json()["reason"] == "too_big"
    assert rig.client.post(f"/j/{rig.code}/leave", content=b"x" * 2048, headers={"Content-Type": "application/json"}).status_code == 401, "two kilobytes is as big as it may be"


def test_the_interactive_documentation_of_the_framework_is_not_served(rig) -> None:
    for path in ("/docs", "/redoc", "/openapi.json", "/docs/oauth2-redirect"):
        assert rig.client.get(path).status_code == 404, path


@pytest.mark.parametrize("kind, allowed", [("state", 40), ("search", 30), ("add", 10), ("skip", 6), ("join", 20), ("leave", 6), ("page", 60)])
def test_each_kind_of_ask_is_limited_to_so_many_a_minute_and_the_next_one_is_told_to_wait(tmp_path, kind, allowed) -> None:
    rig = Rig(tmp_path)
    _, _, secret = rig.store.join(rig.code, "Mia")  # (a guest, made without asking: no ask has been counted yet)
    token = {"X-Jam-Token": secret}
    ask = {
        "state": lambda: rig.client.get(f"/j/{rig.code}/state", headers=token),
        "search": lambda: rig.client.get(f"/j/{rig.code}/search?q=ab", headers=token),
        "add": lambda: rig.client.post(f"/j/{rig.code}/add", json={"track_id": 1}, headers=token),
        "skip": lambda: rig.client.post(f"/j/{rig.code}/skip", headers=token),
        "join": lambda: rig.client.post(f"/j/{rig.code}/join", json={"name": "x"}),
        "leave": lambda: rig.client.post(f"/j/{rig.code}/leave", headers=token),
        "page": lambda: rig.client.get(f"/j/{rig.code}"),
    }[kind]
    assert 429 not in [ask().status_code for _ in range(allowed)], f"{allowed} a minute are allowed"
    refused = ask()
    assert refused.status_code == 429 and refused.json()["reason"] == "slow_down" and int(refused.headers["retry-after"]) >= 1


def test_all_the_guests_together_are_limited_to_six_hundred_asks_a_minute(rig) -> None:
    codes = [rig.client.get("/").status_code for _ in range(601)]
    assert codes[:600] == [200] * 600 and codes[600] == 429


def test_a_body_bigger_than_two_kilobytes_is_refused_whether_it_says_how_big_it_is_or_not(rig) -> None:
    headers = {"Content-Type": "application/json"}
    big = b'{"name": "' + b"x" * 3000 + b'"}'
    assert rig.client.post(f"/j/{rig.code}/join", content=big, headers=headers).status_code == 413

    def chunks():  # (no Content-Length: it arrives as it comes)
        for _ in range(40):
            yield b" " * 100

    assert rig.client.post(f"/j/{rig.code}/join", content=chunks(), headers=headers).status_code == 413
    assert rig.client.post(f"/j/{rig.code}/join", content=b'{"name": "ok"}', headers=headers).status_code == 200


def test_a_body_that_is_not_an_object_is_refused(rig) -> None:
    assert rig.client.post(f"/j/{rig.code}/join", content=b"[1, 2]").status_code == 422
    assert rig.client.post(f"/j/{rig.code}/join", content=b"not json").status_code == 422


def test_every_answer_says_it_may_not_be_kept_or_framed_or_guessed_at(rig) -> None:
    token = rig.join()
    answers = [rig.client.get("/"), rig.client.get(f"/j/{rig.code}"), rig.client.get(f"/j/{rig.code}/state", headers=token), rig.client.get("/jam-static/guest.js"),
               rig.client.get("/j/ZZZZZZZZ/state"), rig.client.get("/nowhere"), rig.client.put("/"), rig.client.get("/", headers={"Host": "evil.example"})]
    for answer in answers:
        assert answer.headers["cache-control"] in ("no-store", "no-cache"), answer.url
        assert answer.headers["x-content-type-options"] == "nosniff" and answer.headers["x-frame-options"] == "DENY" and answer.headers["referrer-policy"] == "no-referrer"
        assert "default-src 'none'" in answer.headers["content-security-policy"] and "frame-ancestors 'none'" in answer.headers["content-security-policy"]


def test_there_is_no_cookie_and_no_permission_for_another_site_to_ask(rig) -> None:
    token = rig.join()
    answer = rig.client.get(f"/j/{rig.code}/state", headers={**token, "Origin": "https://evil.example"})
    assert answer.status_code == 200 and "set-cookie" not in answer.headers and not any(h.startswith("access-control-") for h in answer.headers)
    preflight = rig.client.options(f"/j/{rig.code}/add", headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "x-jam-token"})
    assert preflight.status_code == 405 and not any(h.startswith("access-control-") for h in preflight.headers)


def test_the_token_is_taken_from_the_header_only(rig) -> None:
    token = rig.join()["X-Jam-Token"]
    assert rig.client.get(f"/j/{rig.code}/state?token={token}").status_code == 401
    assert rig.client.get(f"/j/{rig.code}/state", headers={"Authorization": f"Bearer {token}"}).status_code == 401
    assert rig.client.get(f"/j/{rig.code}/state", headers={"X-Jam-Token": token}).status_code == 200


def test_a_failure_inside_is_a_plain_500_that_says_nothing_of_what_failed(rig, monkeypatch) -> None:
    token = rig.join()

    def boom(*_):
        raise RuntimeError("secret detail: /home/someone/library.db")

    monkeypatch.setattr(rig.store, "view_for_guest", boom)
    answer = rig.client.get(f"/j/{rig.code}/state", headers=token)
    assert answer.status_code == 500 and "secret" not in answer.text and answer.json() == {"detail": "Something went wrong here", "reason": "failed"}


# ------------------------------------------------------------------------------------------- the page and what it is made of


def test_the_page_is_served_for_the_code_of_the_running_jam_and_for_nothing_that_cannot_be_one(rig) -> None:
    page = rig.client.get(f"/j/{rig.code}")
    assert page.status_code == 200 and "text/html" in page.headers["content-type"] and "/jam-static/guest.js" in page.text
    assert rig.client.get(f"/j/{rig.code.lower()}").status_code == 200, "typed in small letters"
    assert rig.client.get(f"/j/{rig.code[:4]}-{rig.code[4:]}").status_code == 200, "typed with a dash"
    for wrong in ("short", "ABCDEFGH1", "../../etc/passwd", "A" * 9, "IIIIIIII", "ABCDEFG0"):
        assert rig.client.get(f"/j/{wrong}").status_code == 404, wrong


def test_the_page_does_not_say_whether_a_jam_is_running_for_a_code_that_is_not_its_own(rig) -> None:
    page = rig.client.get("/j/AAAAAAAA")
    assert page.status_code == 200 or page.status_code == 404
    assert rig.code not in page.text


def test_only_the_three_files_of_the_page_are_served_and_nothing_can_climb_out_of_their_folder(rig) -> None:
    for name, kind in (("guest.js", "javascript"), ("guest.css", "css"), ("icon.svg", "svg")):
        answer = rig.client.get(f"/jam-static/{name}")
        assert answer.status_code == 200 and kind in answer.headers["content-type"], name
    for name in ("guest.html", "..%2Fguest.js", "%2e%2e/%2e%2e/app.py", "../app.py", "guest.js%00", "app.js", ""):
        assert rig.client.get(f"/jam-static/{name}").status_code in (404, 405), name
    assert rig.client.get("/static/js/main.js").status_code == 404 and rig.client.get("/api/library").status_code == 404, "none of the main app is here"


def test_the_page_makes_no_use_of_markup_from_the_server() -> None:
    script = (gateway.STATIC / "guest.js").read_text(encoding="utf-8")
    assert "innerHTML" not in script and "insertAdjacentHTML" not in script and "document.write" not in script and "eval(" not in script, "what a guest is called is shown as text"
    assert "textContent" in script


# ------------------------------------------------------------------------------------------- joining


def test_joining_gives_a_token_and_a_name_and_the_name_is_made_safe(rig) -> None:
    answer = rig.client.post(f"/j/{rig.code}/join", json={"name": "  <b>Mia</b>  "})
    body = answer.json()
    assert answer.status_code == 200 and body["name"] == "bMia/b" and len(body["token"]) >= 32 and body["jam"] == "Jam" and body["limit"] == 3
    assert rig.client.post(f"/j/{rig.code}/join", json={}).json()["name"] == "Guest 2"


def test_a_jam_that_is_full_ended_or_never_was_says_so(tmp_path) -> None:
    rig = Rig(tmp_path, max_guests=2)
    rig.join(), rig.join()
    full = rig.client.post(f"/j/{rig.code}/join", json={})
    assert full.status_code == 409 and full.json()["reason"] == "full"
    assert rig.client.post("/j/AAAAAAAA/join", json={}).json()["reason"] == "unknown"
    rig.store.end()
    gone = rig.client.post(f"/j/{rig.code}/join", json={})
    assert gone.status_code == 410 and gone.json() == {"detail": "This Jam has ended", "reason": "ended"}


def test_what_a_guest_needs_to_do_the_page_over_is_in_its_answers(rig) -> None:
    token = rig.join("Mia")
    rig.store.set_now({"track_id": 1, "title": "Glacier", "artist": "Aurora", "album": "Lights", "duration": 100, "position": 10, "playing": True, "upcoming": [{"title": "Next", "artist": "X", "by": ""}]})
    state = rig.client.get(f"/j/{rig.code}/state", headers=token).json()
    assert state["now"]["title"] == "Glacier" and state["you"] == {"name": "Mia"} and state["upcoming"][0]["title"] == "Next" and state["votes"]["needed"] == 1


def test_a_guest_who_was_taken_out_is_told_so_and_a_token_that_is_not_one_is_a_401(rig) -> None:
    token = rig.join()
    assert rig.client.get(f"/j/{rig.code}/state", headers={"X-Jam-Token": "nonsense"}).json()["reason"] == "unknown_guest"
    assert rig.client.get(f"/j/{rig.code}/state").status_code == 401
    guest_id = rig.store.view_for_host()["guests"][0]["id"]
    rig.store.remove_guest(guest_id)
    gone = rig.client.get(f"/j/{rig.code}/state", headers=token)
    assert gone.status_code == 403 and gone.json()["reason"] == "removed"


# ------------------------------------------------------------------------------------------- searching


def test_a_search_finds_songs_by_every_word_in_the_title_the_artist_or_the_album_and_shows_nothing_else(rig) -> None:
    token = rig.join()
    glacier = rig.song("Glacier", "Aurora Vale", "Northern Lights", plays=5)
    rig.song("Polar Night", "Aurora Vale", "Northern Lights")
    rig.song("Drift", "The Fernwoods", "Back Roads")
    found = rig.client.get(f"/j/{rig.code}/search", params={"q": "aurora"}, headers=token).json()["results"]
    assert [r["title"] for r in found] == ["Glacier", "Polar Night"], "the one that was played most first"
    assert set(found[0]) == {"id", "title", "artist", "album", "in_queue"} and found[0]["id"] == glacier, "no file name, no folder, no cover, no tags: titles and artists"
    assert "secret" not in str(found) and "/music/" not in str(found)
    assert [r["title"] for r in rig.client.get(f"/j/{rig.code}/search", params={"q": "lights aurora gla"}, headers=token).json()["results"]] == ["Glacier"]
    assert [r["title"] for r in rig.client.get(f"/j/{rig.code}/search", params={"q": "FERNWOODS"}, headers=token).json()["results"]] == ["Drift"]
    assert [r["title"] for r in rig.client.get(f"/j/{rig.code}/search", params={"q": "back roads"}, headers=token).json()["results"]] == ["Drift"]


def test_a_search_needs_two_letters_a_guest_and_gives_at_most_twenty(rig) -> None:
    token = rig.join()
    for n in range(30):
        rig.song(f"Song {n:02d}", "Band")
    assert rig.client.get(f"/j/{rig.code}/search", params={"q": "s"}, headers=token).json() == {"results": []}
    assert rig.client.get(f"/j/{rig.code}/search", params={"q": "  "}, headers=token).json() == {"results": []}
    assert len(rig.client.get(f"/j/{rig.code}/search", params={"q": "song"}, headers=token).json()["results"]) == 20
    assert rig.client.get(f"/j/{rig.code}/search", params={"q": "song"}).status_code == 401, "nothing is looked up for somebody who has not joined"


def test_the_wildcards_of_a_search_are_letters_and_not_wildcards(rig) -> None:
    token = rig.join()
    rig.song("100% Pure", "Band")
    rig.song("Snake_Eyes", "Band")
    rig.song("Anything", "Band")
    for query, expect in (("%%", []), ("__", []), ("n_t", []), ("0%", ["100% Pure"]), ("100%", ["100% Pure"]), ("e_e", ["Snake_Eyes"]), ("\\\\", []), ("'; DROP TABLE tracks; --", [])):
        got = rig.client.get(f"/j/{rig.code}/search", params={"q": query}, headers=token)
        assert got.status_code == 200 and [r["title"] for r in got.json()["results"]] == expect, query
    assert rig.conn.execute("SELECT COUNT(*) FROM tracks").fetchone()[0] == 3


def test_songs_that_are_missing_or_have_no_audio_are_not_found_and_what_is_queued_says_so(rig) -> None:
    token = rig.join()
    here = rig.song("Here", "Band")
    rig.song("Missing", "Band", missing=1)
    rig.song("Tags Only", "Band", no_audio=1)
    assert [r["title"] for r in rig.client.get(f"/j/{rig.code}/search", params={"q": "band"}, headers=token).json()["results"]] == ["Here"]
    rig.client.post(f"/j/{rig.code}/add", json={"track_id": here}, headers=token)
    assert rig.client.get(f"/j/{rig.code}/search", params={"q": "band"}, headers=token).json()["results"][0]["in_queue"] is True


# ------------------------------------------------------------------------------------------- adding, voting, leaving


def test_a_song_is_added_and_the_answer_says_whether_the_host_has_said_yes(tmp_path) -> None:
    auto, ask = Rig(tmp_path / "a"), Rig(tmp_path / "b", mode="ask")
    for rig, status in ((auto, "approved"), (ask, "pending")):
        track = rig.song("Glacier", "Aurora Vale")
        done = rig.client.post(f"/j/{rig.code}/add", json={"track_id": track}, headers=rig.join())
        assert done.status_code == 200 and done.json()["status"] == status


@pytest.mark.parametrize("body", [{}, {"track_id": "1"}, {"track_id": 1.5}, {"track_id": True}, {"track_id": None}, {"track_id": [1]}])
def test_an_add_that_names_no_song_is_a_422_and_a_song_that_is_not_there_is_a_404(rig, body) -> None:
    token = rig.join()
    assert rig.client.post(f"/j/{rig.code}/add", json=body, headers=token).status_code == 422
    assert rig.client.post(f"/j/{rig.code}/add", json={"track_id": 424242}, headers=token).json()["reason"] == "no_song"


def test_a_song_that_is_missing_or_only_tags_cannot_be_added_even_if_its_number_is_known(rig) -> None:
    token = rig.join()
    for flags in ({"missing": 1}, {"no_audio": 1}):
        track = rig.song(f"Odd {len(flags)}{list(flags)[0]}", **flags)
        assert rig.client.post(f"/j/{rig.code}/add", json={"track_id": track}, headers=token).json()["reason"] == "no_song"


def test_adding_needs_a_guest_and_a_song_cannot_be_added_twice_or_more_than_three_at_once(rig) -> None:
    songs = [rig.song(f"S{n}") for n in range(5)]
    assert rig.client.post(f"/j/{rig.code}/add", json={"track_id": songs[0]}).status_code == 401
    token = rig.join()
    assert rig.client.post(f"/j/{rig.code}/add", json={"track_id": songs[0]}, headers=token).status_code == 200
    assert rig.client.post(f"/j/{rig.code}/add", json={"track_id": songs[0]}, headers=token).json()["reason"] == "duplicate"
    for n in (1, 2):
        assert rig.client.post(f"/j/{rig.code}/add", json={"track_id": songs[n]}, headers=token).status_code == 200
    fourth = rig.client.post(f"/j/{rig.code}/add", json={"track_id": songs[3]}, headers=token)
    assert fourth.status_code == 409 and fourth.json()["reason"] == "limit" and "3 songs waiting" in fourth.json()["detail"]


def test_a_vote_to_skip_and_leaving_work_and_a_guest_who_left_is_out(rig) -> None:
    token = rig.join()
    assert rig.client.post(f"/j/{rig.code}/skip", headers=token).json()["reason"] == "nothing"
    rig.store.set_now({"track_id": 1, "title": "S", "artist": "A", "playing": True})
    assert rig.client.post(f"/j/{rig.code}/skip", headers=token).json() == {"count": 1, "needed": 1, "mine": True}
    assert rig.client.post(f"/j/{rig.code}/leave", headers=token).json() == {"left": True}
    assert rig.client.get(f"/j/{rig.code}/state", headers=token).status_code == 403


# ------------------------------------------------------------------------------------------- how often


def test_a_guest_may_ask_so_often_and_then_is_told_to_wait_and_how_long(rig) -> None:
    track = rig.song("Glacier")
    token = rig.join()
    answers = [rig.client.post(f"/j/{rig.code}/add", json={"track_id": track}, headers=token) for _ in range(12)]
    assert [a.status_code for a in answers].count(429) == 2, "ten adds a minute"
    limited = next(a for a in answers if a.status_code == 429)
    assert limited.json()["reason"] == "slow_down" and int(limited.headers["retry-after"]) >= 1
    rig.clock.now += 61
    assert rig.client.post(f"/j/{rig.code}/add", json={"track_id": track}, headers=token).status_code != 429, "a minute later it is allowed again"


def test_one_guest_being_limited_does_not_limit_another(rig) -> None:
    track = rig.song("Glacier")
    first, second = rig.join("A"), rig.join("B")
    for _ in range(15):
        rig.client.post(f"/j/{rig.code}/add", json={"track_id": track}, headers=first)
    assert rig.client.post(f"/j/{rig.code}/add", json={"track_id": track}, headers=first).status_code == 429
    assert rig.client.post(f"/j/{rig.code}/add", json={"track_id": track}, headers=second).status_code != 429


def test_the_page_polling_every_three_seconds_is_never_limited_but_a_hundred_polls_a_minute_are(rig) -> None:
    token = rig.join()
    for _ in range(20):
        rig.clock.now += 3
        assert rig.client.get(f"/j/{rig.code}/state", headers=token).status_code == 200
    codes = [rig.client.get(f"/j/{rig.code}/state", headers=token).status_code for _ in range(60)]
    assert 429 in codes


def test_codes_that_are_not_right_are_counted_for_everybody_so_guessing_is_hopeless(rig) -> None:
    token = rig.join()
    answers = [rig.client.get(f"/j/ZZZZ{n:04d}/state".replace("0", "2").replace("1", "3")) for n in range(40)]
    assert [a.status_code for a in answers][:30] == [404] * 30 and all(a.status_code == 429 for a in answers[31:])
    assert rig.client.get(f"/j/{rig.code}/state", headers=token).status_code == 200, "a guest with the right code is not held up by somebody else's guessing"
    rig.clock.now += 61
    assert rig.client.get("/j/ZZZZZZZZ/state").status_code == 404, "and after a minute the guessing may go on being counted"


def test_all_the_guests_together_have_a_ceiling_and_then_everything_waits(rig) -> None:
    token = rig.join()
    rig.limiter._buckets[("all", "everybody")] = (3.0, rig.clock.now)
    codes = [rig.client.get("/").status_code for _ in range(5)]
    assert codes[:3] == [200, 200, 200] and codes[3:] == [429, 429]
    rig.clock.now += 61
    assert rig.client.get(f"/j/{rig.code}/state", headers=token).status_code == 200


def test_the_limiter_fills_at_a_steady_rate() -> None:
    clock = Clock()
    limiter = Limiter(clock)
    assert [limiter.wait("k", "a", 6) for _ in range(6)] == [0.0] * 6
    assert limiter.wait("k", "a", 6) == pytest.approx(10.0), "six a minute is one every ten seconds"
    clock.now += 10
    assert limiter.wait("k", "a", 6) == 0.0 and limiter.wait("k", "a", 6) > 0
    assert limiter.wait("k", "b", 6) == 0.0, "each key has its own"


def test_a_search_uses_the_first_six_words_and_no_more(rig) -> None:
    token = rig.join()
    rig.song("alpha beta gamma delta epsilon zeta")
    found = rig.client.get(f"/j/{rig.code}/search", params={"q": "alpha beta gamma delta epsilon zeta nomatch"}, headers=token).json()["results"]
    assert [r["title"] for r in found] == ["alpha beta gamma delta epsilon zeta"]
    assert rig.client.get(f"/j/{rig.code}/search", params={"q": "alpha nomatch"}, headers=token).json()["results"] == []
