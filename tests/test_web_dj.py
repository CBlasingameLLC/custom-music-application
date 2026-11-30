"""The Auto-DJ from the app: what it adds to the end of a queue, what it is told, and the skips it is sent."""

from __future__ import annotations

import time

import pytest

from tests.conftest import ids_by_title


def play(web, track_id: int, times: int = 1, ago: float = 3600) -> None:
    with web.ctx.db() as conn:
        for n in range(times):
            conn.execute(
                "INSERT INTO play_history (track_id, source, played_at_epoch, ms_played, raw_artist_name, raw_track_name) VALUES (?, 'future_scrobble', ?, 180000, 'a', 't')",
                (track_id, int(time.time() - ago - n * 600)),
            )
        conn.commit()


def test_the_dj_adds_songs_each_with_its_kind_and_its_reasons(web) -> None:
    ids = ids_by_title(web.client)
    play(web, ids["Glacier"], times=4)

    answer = web.client.post("/api/dj/next", json={"count": 5, "mix": 0.5}).json()

    assert 1 <= len(answer["tracks"]) <= 5 and answer["relaxed"] is not None
    for track in answer["tracks"]:
        assert track["id"] in set(ids.values())
        assert track["dj"]["kind"] in {"familiar", "rediscover", "new"}
        assert track["dj"]["why"] and track["dj"]["reasons"][0] == track["dj"]["why"]
        assert {"title", "artist", "album", "duration", "plays"} <= set(track), "the same song as every other list gives, so that the player can queue it"


def test_the_dj_does_not_offer_what_is_already_in_the_queue_and_carries_the_slider_and_the_seed(web) -> None:
    ids = ids_by_title(web.client)
    waiting = [ids["Glacier"], ids["Polar Night"]]

    answer = web.client.post("/api/dj/next", json={"count": 30, "recent": [ids["Drift"]], "queued": waiting, "mix": 0, "seed": 4}).json()

    offered = [t["id"] for t in answer["tracks"]]
    assert not set(offered) & set(waiting), "what is waiting is not added again"
    assert ids["Drift"] not in offered[:3], "and what was just played is not the next song"
    again = web.client.post("/api/dj/next", json={"count": 30, "recent": [ids["Drift"]], "queued": waiting, "mix": 0, "seed": 4}).json()
    assert [t["id"] for t in again["tracks"]] == offered, "the same ask, the same songs"


@pytest.mark.parametrize(
    "body",
    [
        {"count": 0},
        {"count": 31},
        {"mix": -0.1},
        {"mix": 1.1},
        {"kinds": ["loud"]},
        {"tz": 900},
        {"seed": -1},
        {"recent": list(range(201))},
        {"queued": list(range(501))},
        {"recent": ["a"]},
    ],
)
def test_an_ask_that_makes_no_sense_is_refused_with_a_422_and_nothing_is_searched(web, body) -> None:
    assert web.client.post("/api/dj/next", json=body).status_code == 422


def test_a_skip_is_written_down_once_and_only_when_it_was_short(web) -> None:
    ids = ids_by_title(web.client)
    song = ids["Glacier"]

    assert web.client.post("/api/dj/skip", json={"track_id": song, "ms_heard": 2500}).json() == {"noted": True}
    assert web.client.post("/api/dj/skip", json={"track_id": song, "ms_heard": 2500}).json() == {"noted": False}, "the same skip, sent twice"
    assert web.client.post("/api/dj/skip", json={"track_id": song, "ms_heard": 45_000}).json() == {"noted": False}, "a song heard for 45 seconds was given its chance"
    assert web.client.post("/api/dj/skip", json={"track_id": 999_999, "ms_heard": 1000}).json() == {"noted": False}
    assert web.client.post("/api/dj/skip", json={"track_id": song, "ms_heard": -5}).status_code == 422
    assert web.client.get("/api/dj/status").json()["skips"] == 1


def test_a_song_left_inside_ten_seconds_is_not_offered_again_at_once(web) -> None:
    ids = ids_by_title(web.client)
    web.client.post("/api/dj/skip", json={"track_id": ids["Glacier"], "ms_heard": 1500})

    offered = {t["id"] for t in web.client.post("/api/dj/next", json={"count": 30}).json()["tracks"]}

    assert ids["Glacier"] not in offered and offered, "the others are still offered"


def test_status_says_what_there_is_to_draw_on_and_forgetting_the_skips_clears_them(web) -> None:
    ids = ids_by_title(web.client)
    play(web, ids["Glacier"], times=3)
    web.client.post("/api/dj/skip", json={"track_id": ids["Drift"], "ms_heard": 1000})

    status = web.client.get("/api/dj/status").json()

    assert status["songs"] == len(ids) and status["kinds"]["familiar"] == 1 and status["kinds"]["new"] == len(ids) - 1
    assert status["skips"] == 1 and status["skips_30d"] == 1
    assert web.client.delete("/api/dj/skips").json() == {"removed": 1}
    assert web.client.get("/api/dj/status").json()["skips"] == 0


def test_there_is_nothing_to_play_in_an_empty_library_and_no_error(empty_web) -> None:
    answer = empty_web.client.post("/api/dj/next", json={"count": 5})
    assert answer.status_code == 200 and answer.json() == {"tracks": [], "relaxed": []}
    assert empty_web.client.get("/api/dj/status").json()["songs"] == 0
