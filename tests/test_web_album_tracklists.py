"""An album with a tracklist: its page lists every track in the artist's order with the ones the library does not have as rows of their own, its card says how many songs it has on the whole, and its
songs are in that order wherever they are listed."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from musictoolkit.ingest import tracklistcache as cache
from musictoolkit.ingest import tracklists as T
from musictoolkit.ingest.tracklists import Found, Match, Track, Tracklist
from musictoolkit.web import queries
from tests.conftest import build_web

WALL = ["In the Flesh?", "The Thin Ice", "Another Brick in the Wall, Part 1", "The Happiest Days of Our Lives", "Mother", "Goodbye Blue Sky"]
KEY = queries.album_key("Pink Floyd", "The Wall")


@pytest.fixture
def web(tmp_path: Path) -> SimpleNamespace:
    return build_web(tmp_path, tmp_path / "music")


def add(web: SimpleNamespace, title: str, album: str = "The Wall", artist: str = "Pink Floyd", *, track: int | None = None, disc: int | None = None) -> int:
    with web.ctx.db() as conn:
        cursor = conn.execute(
            "INSERT INTO tracks (file_path, title, artist, album_artist, album, track_number, disc_number, duration_seconds, is_missing) VALUES (?, ?, ?, ?, ?, ?, ?, 100, 0)",
            (f"/music/{artist}/{album}/{title}.mp3", title, artist, artist, album, track, disc),
        )
        conn.commit()
        return int(cursor.lastrowid)  # type: ignore[arg-type]


def keep_tracks(web: SimpleNamespace, tracks: list[Track], *, count: int, album: str = "The Wall", artist: str = "Pink Floyd", when: str | None = None) -> None:
    """MusicBrainz was asked about the album, answered with these tracks, and the songs the library has were put in their places."""
    tracklist = Tracklist("rel-1", "grp-1", artist, album, 1979, tracks)
    with web.ctx.db() as conn:
        cache.save(conn, artist, album, Found(tracklist, Match()), count, when)
        songs = cache.songs_of(conn, artist, album)
        cache.arrange(conn, songs, T.outline(songs, tracklist))
        conn.commit()


def keep(web: SimpleNamespace, titles: list[str], *, discs: int = 1, album: str = "The Wall", artist: str = "Pink Floyd", when: str | None = None) -> None:
    tracks = [Track(disc, number, title, 100_000 + number, f"rec-{disc}-{number}") for disc in range(1, discs + 1) for number, title in enumerate(titles, start=1)]
    keep_tracks(web, tracks, count=len(titles), album=album, artist=artist, when=when)


def album(web: SimpleNamespace, key: str = KEY) -> dict:
    response = web.client.get(f"/api/albums/{key}")
    assert response.status_code == 200, response.text
    return response.json()


# ============================================================================================================================== the page of an album


def test_an_album_that_was_never_asked_about_is_as_it_was(web: SimpleNamespace) -> None:
    for title in WALL[:3]:
        add(web, title)

    body = album(web)

    assert body["lookup"] == "never" and "tracklist" not in body and "rows" not in body
    assert [t["title"] for t in body["tracks"]] == WALL[:3]  # (in the order the library has them: the order the songs were added)


def test_an_album_that_nothing_was_found_for_says_so_and_is_as_it_was(web: SimpleNamespace) -> None:
    add(web, "A")
    add(web, "B")
    with web.ctx.db() as conn:
        cache.save(conn, "Pink Floyd", "The Wall", None, 2)
        conn.commit()

    body = album(web)

    assert body["lookup"] == "none" and "tracklist" not in body and "rows" not in body


def test_an_album_is_listed_with_every_track_and_the_ones_the_library_lacks_are_rows_of_their_own(web: SimpleNamespace) -> None:
    ids = {title: add(web, title) for title in ("Mother", "The Thin Ice", "In the Flesh?")}
    keep(web, WALL, when="2026-12-03T10:00:00+00:00")

    body = album(web)

    assert body["lookup"] == "found"
    assert [(row.get("ghost", False), row["title"]) for row in body["rows"]] == [
        (False, "In the Flesh?"), (False, "The Thin Ice"), (True, "Another Brick in the Wall, Part 1"), (True, "The Happiest Days of Our Lives"), (False, "Mother"), (True, "Goodbye Blue Sky"),
    ]
    assert [row["id"] for row in body["rows"] if not row.get("ghost")] == [ids["In the Flesh?"], ids["The Thin Ice"], ids["Mother"]]
    assert body["tracklist"] == {
        "used": True, "title": "The Wall", "year": 1979, "release": "rel-1", "fetched_at": "2026-12-03T10:00:00+00:00", "have": 3, "total": 6, "missing": 3, "extra": 0, "elsewhere": 0, "discs": 1,
    }


def test_the_songs_the_library_has_are_in_the_order_of_the_album_and_are_the_only_ones_to_play(web: SimpleNamespace) -> None:
    for title in ("Mother", "The Thin Ice", "In the Flesh?"):
        add(web, title)
    keep(web, WALL)

    body = album(web)

    assert [t["title"] for t in body["tracks"]] == ["In the Flesh?", "The Thin Ice", "Mother"]
    assert not any(t.get("ghost") for t in body["tracks"])


def test_a_song_that_came_after_the_look_up_is_in_its_place_on_the_page_before_the_order_is_made_again(web: SimpleNamespace) -> None:
    for title in ("Mother", "In the Flesh?"):
        add(web, title)
    keep(web, WALL)
    add(web, "The Thin Ice")

    body = album(web)

    assert [t["title"] for t in body["tracks"]] == ["In the Flesh?", "The Thin Ice", "Mother"]
    assert [row["title"] for row in body["rows"] if not row.get("ghost")] == ["In the Flesh?", "The Thin Ice", "Mother"]


def test_a_track_that_the_library_lacks_has_what_a_row_needs(web: SimpleNamespace) -> None:
    add(web, "Mother")
    keep(web, ["Intro", "Mother"])

    ghost = album(web)["rows"][0]

    assert ghost == {
        "ghost": True, "id": "g1-1", "title": "Intro", "artist": "Pink Floyd", "album_artist": "Pink Floyd", "album": "The Wall", "track": 1, "disc": 1, "duration": 100, "album_key": KEY,
    }


def test_the_tracks_of_a_second_disc_are_on_their_own_disc(web: SimpleNamespace) -> None:
    add(web, "Intro")
    keep(web, ["Intro", "Song"], discs=2)

    body = album(web)

    assert [(row["disc"], row["track"], row.get("ghost", False)) for row in body["rows"]] == [(1, 1, False), (1, 2, True), (2, 1, True), (2, 2, True)]
    assert body["tracklist"]["discs"] == 2 and body["tracklist"]["total"] == 4


def test_songs_that_are_no_track_of_the_album_follow_it(web: SimpleNamespace) -> None:
    for title in WALL[:4]:
        add(web, title)
    odd = add(web, "Not On It")
    keep(web, WALL)

    body = album(web)

    assert [row["title"] for row in body["rows"]][-3:] == ["Mother", "Goodbye Blue Sky", "Not On It"]
    assert body["rows"][-1]["id"] == odd and body["tracklist"]["extra"] == 1 and body["tracklist"]["have"] == 4
    assert [t["title"] for t in body["tracks"]][-1] == "Not On It"


def test_a_tracklist_that_holds_too_few_of_the_songs_is_not_used(web: SimpleNamespace) -> None:
    for title in ("Mother", "Alpha", "Beta", "Gamma", "Delta"):
        add(web, title)
    keep(web, WALL, when="2026-12-03T10:00:00+00:00")

    body = album(web)

    assert body["lookup"] == "found"
    assert body["tracklist"] == {"used": False, "title": "The Wall", "fetched_at": "2026-12-03T10:00:00+00:00"}
    assert "rows" not in body and [t["title"] for t in body["tracks"]] == ["Mother", "Alpha", "Beta", "Gamma", "Delta"]


def test_the_order_of_the_tags_is_not_the_order_of_the_album_when_the_tracklist_says_otherwise(web: SimpleNamespace) -> None:
    add(web, "In the Flesh?", track=2)
    add(web, "The Thin Ice", track=1)
    keep(web, WALL)

    assert [t["title"] for t in album(web)["tracks"]] == ["In the Flesh?", "The Thin Ice"]


def test_an_album_with_a_complete_tracklist_has_no_row_of_its_own_for_a_track(web: SimpleNamespace) -> None:
    for title in WALL:
        add(web, title)
    keep(web, WALL)

    body = album(web)

    assert not any(row.get("ghost") for row in body["rows"]) and body["tracklist"]["missing"] == 0


def test_the_page_of_an_album_does_not_read_its_songs_a_second_time_for_the_tracklist(web: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> None:
    for title in WALL[:3]:
        add(web, title)
    keep(web, WALL)
    read: list[tuple] = []
    real = cache.songs_of
    monkeypatch.setattr(cache, "songs_of", lambda *args, **kwargs: (read.append(args), real(*args, **kwargs))[1])

    album(web)

    assert read == []  # (the songs the page has just read are the songs the tracklist is matched with)


def test_a_song_with_no_number_is_at_no_place_of_the_album_and_is_matched_by_its_title_alone(web: SimpleNamespace) -> None:
    for title in ("Intro Song", "Bravo Song", "Charlie Song", "Delta Song", "Echo Song"):  # (no numbers on any of them)
        add(web, title)
    keep(web, ["The Intro Song Part Two", "Bravo Song", "Charlie Song", "Delta Song", "Echo Song", "Foxtrot Song"])  # ("Intro Song" is a little like the first track, but not enough to be it unless it were the first song of the album)

    body = album(web)

    assert body["tracklist"]["used"] is True and (body["tracklist"]["have"], body["tracklist"]["extra"]) == (4, 1)
    assert body["rows"][0]["ghost"] is True and body["rows"][0]["title"] == "The Intro Song Part Two"
    assert body["rows"][-1]["title"] == "Intro Song" and not body["rows"][-1].get("ghost"), "it follows the rest"


def test_an_album_that_does_not_exist_is_still_not_found(web: SimpleNamespace) -> None:
    assert web.client.get(f"/api/albums/{queries.album_key('Nobody', 'Nothing')}").status_code == 404


# ============================================================================================================================== the album cards


def test_an_album_card_says_how_many_songs_the_album_has_when_it_has_a_tracklist(web: SimpleNamespace) -> None:
    for title in WALL[:3]:
        add(web, title)
    add(web, "Dogs", "Animals")
    add(web, "Sheep", "Animals")
    keep(web, WALL)

    items = {item["album"]: item for item in web.client.get("/api/albums").json()["items"]}

    assert (items["The Wall"]["have"], items["The Wall"]["of"], items["The Wall"]["tracks"]) == (3, 6, 3)
    assert "of" not in items["Animals"] and "have" not in items["Animals"]


def test_an_album_whose_tracklist_does_not_fit_has_no_such_figure(web: SimpleNamespace) -> None:
    for title in ("Mother", "Alpha", "Beta", "Gamma", "Delta"):
        add(web, title)
    keep(web, WALL)

    assert "of" not in web.client.get("/api/albums").json()["items"][0]


# ============================================================================================================================== where the songs are listed


def test_the_songs_of_an_album_are_listed_in_the_order_of_its_tracklist_wherever_they_are(web: SimpleNamespace) -> None:
    for title in sorted(WALL[:3]):
        add(web, title)
    before = [t["title"] for t in web.client.get("/api/tracks", params={"album": KEY}).json()["items"]]
    keep(web, WALL)

    after = [t["title"] for t in web.client.get("/api/tracks", params={"album": KEY}).json()["items"]]

    assert before == sorted(WALL[:3]) and after == WALL[:3]


def test_the_songs_of_a_second_disc_follow_those_of_the_first_by_the_tracklist_whatever_the_tags_say(web: SimpleNamespace) -> None:
    add(web, "Gamma")  # (the tags say nothing of the discs)
    add(web, "Beta")
    keep_tracks(web, [Track(1, 1, "Alpha", 1000, "a"), Track(1, 2, "Beta", 1000, "b"), Track(2, 1, "Gamma", 1000, "c"), Track(2, 2, "Delta", 1000, "d")], count=2)

    listed = [t["title"] for t in web.client.get("/api/tracks", params={"album": KEY}).json()["items"]]

    assert listed == ["Beta", "Gamma"]  # (the second track of the first disc, then the first track of the second)


def test_a_song_with_no_place_on_the_album_keeps_its_own_number(web: SimpleNamespace) -> None:
    for title in WALL[:4]:
        add(web, title)
    add(web, "Not On It", track=1)
    keep(web, WALL)

    listed = [t["title"] for t in web.client.get("/api/tracks", params={"album": KEY}).json()["items"]]

    assert listed[0] == "In the Flesh?" and "Not On It" in listed


def test_the_songs_of_an_album_with_no_tracklist_are_listed_by_their_numbers(web: SimpleNamespace) -> None:
    add(web, "B", track=2)
    add(web, "A", track=1)

    assert [t["title"] for t in web.client.get("/api/tracks", params={"album": KEY}).json()["items"]] == ["A", "B"]


# ============================================================================================================================== a song that is on more than one album


def test_an_album_whose_second_copy_carries_the_numbers_in_its_titles_still_has_its_tracklist(web: SimpleNamespace) -> None:
    for title, track in (("Intro", 1), ("Mother", 5), ("03 - Intro", 3), ("09 - Mother", 9), ("10 - Mother", 10)):  # (the copies are held by the tracklist: it fits)
        add(web, title, track=track)
    keep(web, ["Intro", "A", "B", "C", "Mother"])

    body = album(web)

    assert body["tracklist"]["used"] is True and (body["tracklist"]["have"], body["tracklist"]["missing"]) == (2, 3)
    assert [row["title"] for row in body["rows"][:5]] == ["Intro", "A", "B", "C", "Mother"] and [row["title"] for row in body["rows"][5:]] == ["03 - Intro", "09 - Mother", "10 - Mother"]


def two_albums(web: SimpleNamespace) -> dict[str, int]:
    """Part has two songs of the three that its tracklist has, Whole has all three: the third song of Part is on Whole."""
    ids: dict[str, int] = {}
    for number, title in enumerate(("Song Alpha", "Song Beta"), start=1):
        ids[f"part {title}"] = add(web, title, "Part", track=number)
    for number, title in enumerate(("Song Alpha", "Song Beta", "Song Gamma"), start=1):
        ids[f"whole {title}"] = add(web, title, "Whole", track=number)
    keep(web, ["Song Alpha", "Song Beta", "Song Gamma"], album="Part")
    keep(web, ["Song Alpha", "Song Beta", "Song Gamma"], album="Whole")
    return ids


PART, WHOLE = queries.album_key("Pink Floyd", "Part"), queries.album_key("Pink Floyd", "Whole")


def test_a_song_of_another_album_is_in_its_place_on_this_one_and_says_which_album_it_is_on(web: SimpleNamespace) -> None:
    ids = two_albums(web)

    body = album(web, PART)

    assert [(row["title"], row.get("borrowed", False), row.get("ghost", False)) for row in body["rows"]] == [("Song Alpha", False, False), ("Song Beta", False, False), ("Song Gamma", True, False)]
    lent = body["rows"][2]
    assert lent["id"] == ids["whole Song Gamma"] and lent["album"] == "Whole" and lent["album_key"] == WHOLE and (lent["disc"], lent["track"]) == (1, 3)
    assert [row["id"] for row in body["tracks"]] == [ids["part Song Alpha"], ids["part Song Beta"], ids["whole Song Gamma"]]  # (what is played, queued and listed)
    assert body["tracklist"]["have"] == 3 and body["tracklist"]["missing"] == 0 and body["tracklist"]["elsewhere"] == 1 and body["tracklist"]["total"] == 3
    assert body["duration"] == 300


def test_the_album_that_a_song_is_lent_by_is_as_it_was_and_the_song_keeps_its_own_place(web: SimpleNamespace) -> None:
    two_albums(web)
    with web.ctx.db() as conn:
        conn.execute("UPDATE tracks SET track_number = 9, disc_number = 2 WHERE album = 'Whole' AND title = 'Song Gamma'")
        conn.commit()

    part = album(web, PART)
    whole = album(web, WHOLE)

    assert (part["rows"][2]["disc"], part["rows"][2]["track"]) == (1, 3)  # (its place on this album)
    assert [row.get("borrowed", False) for row in whole["rows"]] == [False, False, False]
    assert whole["tracklist"]["elsewhere"] == 0 and len(whole["tracks"]) == 3 and whole["duration"] == 300
    gamma = next(row for row in whole["rows"] if row["title"] == "Song Gamma")
    assert gamma["album"] == "Whole" and gamma["track"] == 3  # (the number the album has it at: it is on the third place of its own album as well)


def test_an_album_card_counts_the_songs_that_are_on_another_album_as_songs_of_the_album(web: SimpleNamespace) -> None:
    two_albums(web)

    items = {item["album"]: item for item in web.client.get("/api/albums").json()["items"]}

    assert (items["Part"]["have"], items["Part"]["of"], items["Part"]["tracks"]) == (3, 3, 2)  # (the library has all three songs of it; two files are filed under it)
    assert (items["Whole"]["have"], items["Whole"]["of"], items["Whole"]["tracks"]) == (3, 3, 3)


def test_an_album_whose_tracklist_does_not_fit_borrows_nothing(web: SimpleNamespace) -> None:
    for title in ("Mother", "Alpha", "Beta", "Gamma", "Delta"):
        add(web, title, "Odd")
    add(web, "Song Gamma", "Whole", track=3)
    keep(web, ["Song Alpha", "Song Beta", "Song Gamma"], album="Odd")  # (it holds none of the songs of Odd)

    body = album(web, queries.album_key("Pink Floyd", "Odd"))

    assert "rows" not in body and not any(row.get("borrowed") for row in body["tracks"])


def test_the_song_that_is_lent_is_found_for_the_page_with_one_more_read_of_the_library_and_no_more_for_an_album_that_has_all_its_songs(web: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> None:
    two_albums(web)
    asked: list[tuple] = []
    real = cache.others_of
    monkeypatch.setattr(cache, "others_of", lambda *args, **kwargs: (asked.append(args[1:]), real(*args, **kwargs))[1])

    album(web, WHOLE)
    assert asked == []  # (nothing is missing from it)
    album(web, PART)
    assert asked == [("Pink Floyd", "Part")]

