"""A Jam as it is kept: who may join, what a guest may ask for, how a skip is voted, and what each side is shown. The time is given by the test, so nothing waits."""

from __future__ import annotations

import threading

import pytest

from musictoolkit.jam import store
from musictoolkit.jam.store import JamError, JamStore


class Clock:
    def __init__(self) -> None:
        self.now = 1_800_000_000.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def jam(clock) -> JamStore:
    return JamStore(clock=clock)


def song(n: int) -> dict:
    return {"id": n, "title": f"Song {n}", "artist": f"Artist {n}", "album": f"Album {n}"}


def join(jam: JamStore, code: str, name: str = "") -> tuple[str, str]:
    """(guest id, token)"""
    _, guest, token = jam.join(code, name)
    return guest.id, token


def refused(status: int, reason: str = ""):
    """`with refused(409, "limit"):` the block must be refused like that."""
    class Check:
        def __enter__(self):
            return self

        def __exit__(self, kind, error, trace):
            assert kind is JamError, f"expected a refusal, got {kind}"
            assert error.status == status and (not reason or error.reason == reason), (error.status, error.reason, error.message)
            return True

    return Check()


# ------------------------------------------------------------------------------------------- the code and the Jam


def test_a_code_is_eight_letters_and_digits_that_cannot_be_mistaken_for_each_other(jam) -> None:
    codes = {JamStore().start()[0].code for _ in range(200)}
    assert len(codes) == 200 and all(len(c) == 8 and set(c) <= set(store.CODE_ALPHABET) for c in codes)
    assert not set(store.CODE_ALPHABET) & set("01IO"), "no 0 or O, no 1 or I"
    assert len(store.CODE_ALPHABET) == 32, "five bits a letter, forty bits a code"


def test_a_code_typed_with_spaces_dashes_and_small_letters_is_the_same_code() -> None:
    assert store.normalize_code(" abcd-efgh ") == "ABCDEFGH" and store.normalize_code("ab cd ef 23") == "ABCDEF23" and store.normalize_code(None) == ""  # type: ignore[arg-type]


def test_starting_twice_finds_the_running_jam_and_an_unknown_mode_is_refused(jam) -> None:
    first, was = jam.start("ask", "Road trip")
    again, was_again = jam.start("auto", "Another")
    assert was is False and was_again is True and again is first and first.name == "Road trip" and first.mode == "ask"
    jam.end()
    with refused(422):
        jam.start("loud")


def test_a_jam_lasts_twelve_hours_and_then_a_guest_is_told_it_ended(jam, clock) -> None:
    session, _ = jam.start()
    _, token = join(jam, session.code)
    clock.advance(12 * 3600 - 1)
    assert jam.active() is session and jam.view_for_guest(session.code, token)
    clock.advance(2)
    assert jam.active() is None
    with refused(410, "ended"):
        jam.view_for_guest(session.code, token)


def test_a_code_that_never_was_is_a_404_and_one_that_ended_is_a_410_for_ten_minutes(jam, clock) -> None:
    session, _ = jam.start()
    with refused(404, "unknown"):
        jam.join("AAAAAAAA", "x")
    jam.end()
    with refused(410, "ended"):
        jam.join(session.code, "late")
    clock.advance(store.ENDED_REMEMBERED + 1)
    with refused(404, "unknown"):
        jam.join(session.code, "later")


# ------------------------------------------------------------------------------------------- guests


def test_a_guest_gets_a_name_and_a_token_of_their_own_and_only_a_hash_of_the_token_is_kept(jam) -> None:
    session, _ = jam.start()
    _, a, token_a = jam.join(session.code, "  Mia  ")
    _, b, token_b = jam.join(session.code, "")
    assert (a.name, b.name) == ("Mia", "Guest 2") and token_a != token_b and len(token_a) >= 32
    assert token_a.encode() not in a.token_hash and token_a != a.token_hash
    assert jam.guest(session.code, token_a)[1] is a and jam.guest(session.code.lower(), token_b)[1] is b
    with refused(401, "unknown_guest"):
        jam.guest(session.code, "not a token")
    with refused(401, "unknown_guest"):
        jam.guest(session.code, "")


def test_a_name_is_made_safe_to_show_on_somebody_elses_screen() -> None:
    assert store.clean_name("<script>alert(1)</script>", "Guest 1") == "scriptalert(1)/script"
    assert store.clean_name("a\x00b\x1fc\n d", "Guest 1") == "abc d"
    assert store.clean_name("x" * 100, "Guest 1") == "x" * store.NAME_MAX
    assert store.clean_name("   ", "Guest 1") == "Guest 1" and store.clean_name(None, "Guest 7") == "Guest 7"
    assert store.clean_name('Tom & "Jerry"\'s', "g") == "Tom Jerrys"


def test_a_jam_holds_twelve_guests_and_a_guest_who_left_makes_room(clock) -> None:
    jam = JamStore(max_guests=3, clock=clock)
    session, _ = jam.start()
    guests = [join(jam, session.code) for _ in range(3)]
    with refused(409, "full"):
        jam.join(session.code, "one too many")
    jam.leave(session.code, guests[0][1])
    join(jam, session.code, "room now")
    with refused(403, "removed"):
        jam.guest(session.code, guests[0][1])


def test_a_guest_who_is_taken_out_is_told_so_and_loses_the_songs_that_had_not_started(jam) -> None:
    session, _ = jam.start()
    gid, token = join(jam, session.code, "Mia")
    first = jam.request(session.code, token, song(1))
    second = jam.request(session.code, token, song(2))
    jam.mark_queued([first.id])
    assert jam.remove_guest(gid) is True and jam.remove_guest(gid) is False and jam.remove_guest("nobody") is False
    assert (first.status, second.status) == ("queued", "declined"), "what was already in the car's queue stays; what was waiting for it does not"
    with refused(403, "removed"):
        jam.request(session.code, token, song(3))
    assert jam.view_for_host()["guests"] == []


# ------------------------------------------------------------------------------------------- asking for songs


def test_a_song_asked_for_is_approved_at_once_or_waits_for_the_host_by_the_mode(jam) -> None:
    auto, _ = jam.start("auto")
    _, token = join(jam, auto.code)
    assert jam.request(auto.code, token, song(1)).status == "approved"
    jam.end()
    ask, _ = jam.start("ask")
    _, token = join(jam, ask.code, "Mia")
    request = jam.request(ask.code, token, song(2))
    assert request.status == "pending"
    host = jam.view_for_host()
    assert host["pending"] == [{"id": request.id, "title": "Song 2", "artist": "Artist 2", "by": "Mia"}] and host["queue"] == []
    assert jam.decide(request.id, True) is True and jam.decide(request.id, True) is False, "decided once"
    assert jam.view_for_host()["queue"] == [{"request_id": request.id, "track_id": 2, "by": "Mia"}]


def test_a_guest_has_three_songs_waiting_at_most_and_a_played_or_declined_song_makes_room(jam) -> None:
    session, _ = jam.start("ask")
    _, token = join(jam, session.code)
    asked = [jam.request(session.code, token, song(n)) for n in (1, 2, 3)]
    with refused(409, "limit"):
        jam.request(session.code, token, song(4))
    jam.decide(asked[0].id, False)
    jam.request(session.code, token, song(4))
    with refused(409, "limit"):
        jam.request(session.code, token, song(5))
    jam.decide(asked[1].id, True)
    jam.mark_queued([asked[1].id])
    jam.set_now({"track_id": 2, "title": "Song 2", "artist": "A", "playing": True})
    jam.request(session.code, token, song(5))  # (the one that started is not waiting any more)


def test_the_limit_is_each_guests_own_and_follows_the_setting(clock) -> None:
    jam = JamStore(max_waiting=1, clock=clock)
    session, _ = jam.start()
    (_, a), (_, b) = join(jam, session.code), join(jam, session.code)
    jam.request(session.code, a, song(1))
    jam.request(session.code, b, song(2))
    with refused(409, "limit"):
        jam.request(session.code, a, song(3))


def test_a_song_that_is_waiting_or_playing_cannot_be_asked_for_again(jam) -> None:
    session, _ = jam.start()
    (_, a), (_, b) = join(jam, session.code), join(jam, session.code)
    jam.request(session.code, a, song(1))
    with refused(409, "duplicate"):
        jam.request(session.code, b, song(1))
    jam.set_now({"track_id": 7, "title": "Song 7", "artist": "A", "playing": True})
    with refused(409, "duplicate"):
        jam.request(session.code, b, song(7))
    jam.set_now({"track_id": 1, "title": "Song 1", "artist": "A", "playing": True})
    jam.set_now({"track_id": 8, "title": "Song 8", "artist": "A", "playing": True})
    jam.request(session.code, b, song(1))  # (it has been played: it may be asked for again)


def test_what_a_guest_asked_for_is_clipped_so_a_title_cannot_fill_a_screen(jam) -> None:
    session, _ = jam.start()
    _, token = join(jam, session.code)
    request = jam.request(session.code, token, {"id": 1, "title": "t" * 500, "artist": None, "album": 5})
    assert len(request.title) == store.TITLE_MAX and request.artist == "" and request.album == "5"


def test_the_host_page_takes_approved_songs_into_its_queue_once(jam) -> None:
    session, _ = jam.start()
    _, token = join(jam, session.code)
    one, two = jam.request(session.code, token, song(1)), jam.request(session.code, token, song(2))
    assert [q["request_id"] for q in jam.view_for_host()["queue"]] == [one.id, two.id], "in the order they were asked for"
    jam.mark_queued([one.id])
    assert [q["request_id"] for q in jam.view_for_host()["queue"]] == [two.id]
    jam.mark_queued([one.id, 999])  # (again, and one that does not exist: nothing happens)
    assert one.status == "queued"


def test_switching_to_adding_straight_away_approves_what_was_waiting(jam) -> None:
    session, _ = jam.start("ask")
    _, token = join(jam, session.code)
    request = jam.request(session.code, token, song(1))
    jam.set_mode("auto")
    assert request.status == "approved" and jam.view_for_host()["mode"] == "auto"
    jam.set_mode("ask")
    assert jam.request(session.code, token, song(2)).status == "pending"
    with refused(422):
        jam.set_mode("loud")


def test_a_song_that_starts_playing_is_playing_and_is_played_when_the_next_one_starts(jam) -> None:
    session, _ = jam.start()
    _, token = join(jam, session.code)
    request = jam.request(session.code, token, song(1))
    jam.mark_queued([request.id])
    jam.set_now({"track_id": 5, "title": "Other", "artist": "A", "playing": True})
    assert request.status == "queued"
    jam.set_now({"track_id": 1, "title": "Song 1", "artist": "A", "playing": True})
    assert request.status == "playing" and [m["status"] for m in jam.view_for_guest(session.code, token)["mine"]] == ["playing"]
    jam.set_now({"track_id": 1, "title": "Song 1", "artist": "A", "position": 30, "playing": True})
    assert request.status == "playing", "told again of the same song, it is still the one that is on"
    jam.set_now({"track_id": 6, "title": "Another", "artist": "A", "playing": True})
    assert request.status == "played" and [m["status"] for m in jam.view_for_guest(session.code, token)["mine"]] == ["played"]


def test_a_song_that_is_playing_is_not_waiting_and_can_be_asked_for_again_only_when_it_is_over(jam) -> None:
    session, _ = jam.start()
    _, token = join(jam, session.code)
    first = jam.request(session.code, token, song(1))
    jam.set_now({"track_id": 1, "title": "Song 1", "artist": "A", "playing": True})
    assert first.status == "playing" and jam.view_for_host()["waiting"] == 0
    with refused(409, "duplicate"):
        jam.request(session.code, token, song(1))
    jam.set_now({"track_id": 2, "title": "Song 2", "artist": "A", "playing": True})
    assert jam.request(session.code, token, song(1)).status == "approved"


# ------------------------------------------------------------------------------------------- skipping


def test_a_skip_needs_a_majority_of_the_guests_who_are_here(jam, clock) -> None:
    session, _ = jam.start()
    tokens = [join(jam, session.code)[1] for _ in range(4)]
    jam.set_now({"track_id": 1, "title": "S", "artist": "A", "playing": True})
    first = jam.vote_skip(session.code, tokens[0])
    assert (first["count"], first["needed"], first["mine"]) == (1, 3, True) and jam.view_for_host()["skip_due"] is None
    assert jam.vote_skip(session.code, tokens[0])["count"] == 1, "a guest's vote counts once"
    jam.vote_skip(session.code, tokens[1])
    assert jam.view_for_host()["skip_due"] is None
    jam.vote_skip(session.code, tokens[2])
    assert jam.view_for_host()["skip_due"] == 1


@pytest.mark.parametrize("here, needed", [(1, 1), (2, 2), (3, 2), (4, 3), (5, 3), (6, 4)])
def test_a_majority_is_more_than_half_of_those_here(clock, here, needed) -> None:
    jam = JamStore(clock=clock)
    session, _ = jam.start()
    tokens = [join(jam, session.code)[1] for _ in range(here)]
    jam.set_now({"track_id": 1, "title": "S", "artist": "A", "playing": True})
    assert jam.vote_skip(session.code, tokens[0])["needed"] == needed


def test_a_guest_who_has_gone_quiet_is_not_counted_among_those_who_are_here(jam, clock) -> None:
    session, _ = jam.start()
    tokens = [join(jam, session.code)[1] for _ in range(3)]
    jam.set_now({"track_id": 1, "title": "S", "artist": "A", "playing": True})
    clock.advance(store.PRESENT_SECONDS + 1)
    jam.guest(session.code, tokens[0])  # (two are away, one is here)
    assert jam.vote_skip(session.code, tokens[0])["needed"] == 1 and jam.view_for_host()["skip_due"] == 1


def test_votes_start_again_with_each_song_and_the_host_clears_a_skip_it_has_done(jam) -> None:
    session, _ = jam.start()
    _, token = join(jam, session.code)
    with refused(409, "nothing"):
        jam.vote_skip(session.code, token)
    jam.set_now({"track_id": 1, "title": "S", "artist": "A", "playing": True})
    jam.vote_skip(session.code, token)
    assert jam.view_for_host()["skip_due"] == 1
    jam.ack_skip(2)
    assert jam.view_for_host()["skip_due"] == 1, "a skip of another song does not clear it"
    jam.ack_skip(1)
    assert jam.view_for_host()["skip_due"] is None and jam.view_for_host()["votes"]["count"] == 0
    jam.set_now({"track_id": 2, "title": "S2", "artist": "A", "playing": True})
    assert jam.view_for_guest(session.code, token)["votes"] == {"count": 0, "needed": 1, "mine": False}


def test_a_song_that_changed_before_the_host_skipped_it_forgets_the_skip(jam) -> None:
    session, _ = jam.start()
    _, token = join(jam, session.code)
    jam.set_now({"track_id": 1, "title": "S", "artist": "A", "playing": True})
    jam.vote_skip(session.code, token)
    jam.set_now({"track_id": 2, "title": "S2", "artist": "A", "playing": True})  # (the host moved on by itself)
    assert jam.view_for_host()["skip_due"] is None


# ------------------------------------------------------------------------------------------- what each side is shown


def test_a_guest_is_shown_what_is_playing_where_it_has_got_to_and_what_is_next(jam, clock) -> None:
    session, _ = jam.start("ask")
    _, token = join(jam, session.code, "Mia")
    assert jam.view_for_guest(session.code, token)["now"] is None
    jam.set_now({"track_id": 1, "title": "Glacier", "artist": "Aurora", "album": "Lights", "duration": 200, "position": 50, "playing": True,
                 "upcoming": [{"title": f"Next {i}", "artist": "X", "by": "Mia" if i == 0 else ""} for i in range(9)]})
    clock.advance(10)
    seen = jam.view_for_guest(session.code, token)
    assert seen["now"] == {"title": "Glacier", "artist": "Aurora", "album": "Lights", "duration": 200, "position": 60, "playing": True}
    assert len(seen["upcoming"]) == 6 and seen["upcoming"][0] == {"title": "Next 0", "artist": "X", "by": "Mia"}
    assert seen["jam"] == "Jam" and seen["mode"] == "ask" and seen["you"] == {"name": "Mia"} and seen["host_here"] is True and seen["limit"] == 3


@pytest.mark.parametrize("said", [{"track_id": None, "title": ""}, {"track_id": None, "title": "An episode of a private show", "artist": "A show", "playing": True}])
def test_a_phone_that_is_playing_no_song_shows_the_guests_no_song_and_is_not_taken_for_gone_quiet(jam, said) -> None:
    session, _ = jam.start()
    _, token = join(jam, session.code)
    jam.set_now({"album": "", "duration": 0, "position": 0, "playing": False, "upcoming": [{"title": "Next", "artist": "X", "by": ""}], **said})
    seen = jam.view_for_guest(session.code, token)
    assert seen["now"] is None and "private" not in str(seen), "a title that is not a song's is not shown, however it was said"
    assert seen["host_here"] is True and seen["upcoming"] == [{"title": "Next", "artist": "X", "by": ""}], "the phone is there, and the songs after it are what they are"
    assert jam.view_for_host()["now_fresh"] is True
    with refused(409, "nothing"):
        jam.vote_skip(session.code, token)


def test_the_position_stops_at_the_end_and_does_not_move_while_it_is_paused(jam, clock) -> None:
    session, _ = jam.start()
    _, token = join(jam, session.code)
    jam.set_now({"track_id": 1, "title": "S", "artist": "A", "duration": 100, "position": 95, "playing": True})
    clock.advance(10)
    assert jam.view_for_guest(session.code, token)["now"]["position"] == 100
    jam.set_now({"track_id": 1, "title": "S", "artist": "A", "duration": 100, "position": 40, "playing": False})
    clock.advance(10)
    assert jam.view_for_guest(session.code, token)["now"]["position"] == 40


def test_when_the_hosts_phone_has_gone_quiet_the_guests_are_told_and_nothing_seems_to_play(jam, clock) -> None:
    session, _ = jam.start()
    _, token = join(jam, session.code)
    jam.set_now({"track_id": 1, "title": "S", "artist": "A", "duration": 100, "position": 10, "playing": True})
    clock.advance(store.STALE_SECONDS + 1)
    jam.guest(session.code, token)
    seen = jam.view_for_guest(session.code, token)
    assert seen["host_here"] is False and seen["now"]["playing"] is False and seen["now"]["position"] == 10
    assert jam.view_for_host()["now_fresh"] is False
    jam.set_now({"track_id": 1, "title": "S", "artist": "A", "duration": 100, "position": 40, "playing": True})
    assert jam.view_for_host()["now_fresh"] is True


def test_a_guest_sees_their_own_songs_and_what_was_turned_down_and_no_one_elses(jam) -> None:
    session, _ = jam.start("ask")
    (_, a), (_, b) = join(jam, session.code), join(jam, session.code)
    mine = jam.request(session.code, a, song(1))
    jam.request(session.code, b, song(2))
    jam.decide(mine.id, False)
    jam.request(session.code, a, song(3))
    seen = jam.view_for_guest(session.code, a)
    assert [m["title"] for m in seen["mine"]] == ["Song 3"] and [d["title"] for d in seen["declined"]] == ["Song 1"]
    assert "Song 2" not in str(seen), "another guest's songs are not shown, but the host's own list of what is next is"


def test_the_host_sees_who_is_here_and_what_each_has_waiting(jam, clock) -> None:
    session, _ = jam.start("ask", "Car")
    (a_id, a), (b_id, _) = join(jam, session.code, "Mia"), join(jam, session.code, "Sam")
    jam.request(session.code, a, song(1))
    clock.advance(store.PRESENT_SECONDS + 1)
    jam.guest(session.code, a)
    host = jam.view_for_host()
    assert host["name"] == "Car" and host["mode"] == "ask" and host["waiting"] == 1 and host["code"] == session.code
    assert host["guests"] == [{"id": a_id, "name": "Mia", "here": True, "waiting": 1}, {"id": b_id, "name": "Sam", "here": False, "waiting": 0}]
    jam.end()
    assert jam.view_for_host() is None


def test_nothing_can_be_said_to_a_jam_that_is_not_running(jam) -> None:
    with refused(404, "unknown"):
        jam.set_now({"track_id": 1})
    with refused(404, "unknown"):
        jam.set_mode("auto")
    assert jam.decide(1, True) is False and jam.remove_guest("x") is False
    jam.mark_queued([1])
    jam.ack_skip(1)


def test_guests_asking_at_the_same_moment_cannot_get_past_the_limit(jam) -> None:
    session, _ = jam.start()
    _, token = join(jam, session.code)
    outcomes: list[str] = []

    def ask(n: int) -> None:
        try:
            jam.request(session.code, token, song(n))
            outcomes.append("added")
        except JamError as error:
            outcomes.append(error.reason)

    threads = [threading.Thread(target=ask, args=(n,)) for n in range(1, 25)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert outcomes.count("added") == 3 and outcomes.count("limit") == 21


# ------------------------------------------------------------------------------------------- the numbers, as numbers (what each of them is, and where it stops)


def test_a_guests_name_is_cut_at_twenty_four_letters(jam) -> None:
    session, _ = jam.start()
    _, guest, _ = jam.join(session.code, "x" * 30)
    assert guest.name == "x" * 24
    assert store.clean_name("y" * 25 + " tail", "z") == "y" * 24 and store.clean_name("a" * 23 + " b" + "c" * 9, "z") == "a" * 23, "(cut at 24, the space that is left at the end is not kept)"


def test_a_guest_is_here_for_thirty_seconds_after_asking_and_not_a_second_longer(jam, clock) -> None:
    session, _ = jam.start()
    _, a, a_token = jam.join(session.code, "A")
    _, b, _ = jam.join(session.code, "B")
    clock.advance(20)
    jam.guest(session.code, a_token)  # (A asks again; B last asked 20 seconds ago)
    clock.advance(10)  # A: 10 seconds, B: 30 seconds
    assert {g.id for g in jam.present(session)} == {a.id, b.id}
    clock.advance(1)  # B: 31 seconds
    assert [g.id for g in jam.present(session)] == [a.id]


def test_the_hosts_phone_is_taken_for_quiet_after_twenty_five_seconds_and_not_before(jam, clock) -> None:
    session, _ = jam.start()
    _, token = join(jam, session.code)
    jam.set_now({"track_id": 1, "title": "S", "artist": "A", "playing": True})
    clock.advance(25)
    assert jam.view_for_host()["now_fresh"] is True and jam.view_for_guest(session.code, token)["host_here"] is True
    clock.advance(1)
    assert jam.view_for_host()["now_fresh"] is False and jam.view_for_guest(session.code, token)["host_here"] is False


def test_a_jam_ends_in_the_second_its_hours_are_up_and_is_then_remembered_as_ended(clock) -> None:
    jam = JamStore(hours=2, clock=clock)
    session, _ = jam.start()
    clock.advance(2 * 3600 - 1)
    assert jam.active() is session
    clock.advance(1)
    assert jam.active() is None
    with refused(410, "ended"):
        jam.join(session.code)
    clock.advance(store.ENDED_REMEMBERED - 1)
    with refused(410, "ended"):
        jam.join(session.code)
    clock.advance(1)
    with refused(404, "unknown"):
        jam.join(session.code)


def test_the_vote_of_a_guest_who_has_gone_quiet_is_not_counted(jam, clock) -> None:
    session, _ = jam.start()
    (_, a), (_, b), (_, c) = (join(jam, session.code) for _ in range(3))
    jam.set_now({"track_id": 1, "title": "S", "artist": "A", "playing": True})
    assert jam.vote_skip(session.code, a)["count"] == 1
    clock.advance(31)
    jam.guest(session.code, b)
    jam.guest(session.code, c)  # (A has not asked for 31 seconds: B and C are the guests who are here, and they need both)
    voted = jam.vote_skip(session.code, b)
    assert (voted["count"], voted["needed"]) == (1, 2) and jam.view_for_host()["skip_due"] is None
    assert jam.vote_skip(session.code, c)["count"] == 2 and jam.view_for_host()["skip_due"] == 1


def test_a_guest_who_leaves_takes_the_vote_back(jam) -> None:
    session, _ = jam.start()
    _, token = join(jam, session.code)
    jam.set_now({"track_id": 1, "title": "S", "artist": "A", "playing": True})
    jam.vote_skip(session.code, token)
    jam.leave(session.code, token)
    assert jam.view_for_host()["votes"] == {"count": 0, "needed": 1, "mine": False}


def test_a_new_song_starts_with_no_votes_for_a_skip(jam) -> None:
    session, _ = jam.start()
    tokens = [join(jam, session.code)[1] for _ in range(3)]
    jam.set_now({"track_id": 1, "title": "S", "artist": "A", "playing": True})
    jam.vote_skip(session.code, tokens[0])
    assert jam.view_for_host()["votes"]["count"] == 1
    jam.set_now({"track_id": 1, "title": "S", "artist": "A", "position": 30, "playing": True})
    assert jam.view_for_host()["votes"]["count"] == 1, "the same song, told again: the vote stands"
    jam.set_now({"track_id": 2, "title": "S2", "artist": "A", "playing": True})
    assert jam.view_for_host()["votes"]["count"] == 0
    assert jam.view_for_guest(session.code, tokens[0])["votes"]["mine"] is False


def test_an_acknowledged_skip_is_not_asked_for_again_with_the_same_votes(jam) -> None:
    session, _ = jam.start()
    _, token = join(jam, session.code)
    jam.set_now({"track_id": 1, "title": "S", "artist": "A", "playing": True})
    jam.vote_skip(session.code, token)
    assert jam.view_for_host()["skip_due"] == 1
    jam.ack_skip(1)
    assert jam.view_for_host()["skip_due"] is None and jam.view_for_host()["votes"]["count"] == 0
    jam.ack_skip(7)  # (a song that is not the one a skip was due for: nothing happens)


def test_only_a_song_that_was_approved_is_marked_as_in_the_queue(jam) -> None:
    session, _ = jam.start("ask")
    _, token = join(jam, session.code)
    waiting = jam.request(session.code, token, song(1))
    jam.mark_queued([waiting.id])
    assert waiting.status == "pending", "a song the host has not said yes to is not in anybody's queue"
    jam.decide(waiting.id, True)
    jam.mark_queued([waiting.id])
    assert waiting.status == "queued"


def test_a_guest_is_shown_the_last_eight_of_their_songs_and_the_last_three_turned_down(clock) -> None:
    jam = JamStore(max_waiting=20, clock=clock)
    session, _ = jam.start()
    _, token = join(jam, session.code)
    for n in range(1, 11):
        jam.request(session.code, token, song(n))
    assert [m["title"] for m in jam.view_for_guest(session.code, token)["mine"]] == [f"Song {n}" for n in range(3, 11)]
    asking, _ = JamStore(max_waiting=20, clock=clock).start("ask")
    other = JamStore(max_waiting=20, clock=clock)
    session2, _ = other.start("ask")
    _, token2 = join(other, session2.code)
    for n in range(1, 6):
        other.decide(other.request(session2.code, token2, song(n)).id, False)
    assert [d["title"] for d in other.view_for_guest(session2.code, token2)["declined"]] == ["Song 3", "Song 4", "Song 5"] and asking is not None
