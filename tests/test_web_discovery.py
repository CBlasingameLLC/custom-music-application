"""The API of "This Is <artist>", of the artists that go with an artist, and of the songs that go with a playlist."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from musictoolkit.web import mixes
from tests.conftest import ids_by_title

BASE = datetime(2025, 6, 15, 12, tzinfo=timezone.utc)


def add_band(web, artist: str, count: int, genre: str | None = "Rock", year: int | None = 2005, album: str | None = None) -> list[int]:
    """`count` songs of one artist added to the library the test starts with."""
    found = []
    with web.ctx.db() as conn:
        for number in range(count):
            cursor = conn.execute(
                "INSERT INTO tracks (file_path, title, artist, album_artist, album, genre, year, date_added, is_missing) VALUES (?, ?, ?, ?, ?, ?, ?, '2024-01-01 00:00:00', 0)",
                (f"/music/{artist}/{number}.mp3", f"{artist} Song {number}", artist, artist, album or f"{artist} Album", genre, year),
            )
            found.append(cursor.lastrowid)
        conn.commit()
    return found


def play(web, track_id: int, days_ago: float) -> None:
    with web.ctx.db() as conn:
        conn.execute(
            "INSERT INTO play_history (track_id, source, played_at_epoch, ms_played, raw_artist_name, raw_track_name) VALUES (?, 'future_scrobble', ?, 180000, 'a', 't')",
            (track_id, int((BASE - timedelta(days=days_ago)).timestamp())),
        )
        conn.commit()


def playlist(web, name: str, track_ids: list[int], **extra) -> dict:
    response = web.client.post("/api/playlists", json={"name": name, "track_ids": track_ids, **extra})
    assert response.status_code == 201, response.text
    return response.json()


# ------------------------------------------------------------------------------------------- This Is <artist>


def test_an_artist_with_songs_enough_says_which_mix_is_its_this_is_and_the_mix_opens(web) -> None:
    add_band(web, "The Many", 6)

    artist = web.client.get("/api/artist", params={"name": "The Many"}).json()
    opened = web.client.get(f"/api/mixes/{artist['this_is']}")

    assert artist["this_is"] == mixes.this_is_id("The Many")
    assert opened.status_code == 200
    body = opened.json()
    assert body["title"] == "This Is The Many" and len(body["tracks"]) == 6 and body["ordered"] is True
    assert {t["artist"] for t in body["tracks"]} == {"The Many"}


def test_an_artist_with_too_few_songs_has_none_and_its_id_opens_nothing(web) -> None:
    add_band(web, "The Few", 4)

    artist = web.client.get("/api/artist", params={"name": "The Few"}).json()

    assert artist["this_is"] is None
    missing = web.client.get(f"/api/mixes/{mixes.this_is_id('The Few')}")
    assert missing.status_code == 404 and "empty today" in missing.json()["detail"]


def test_the_songs_you_play_most_come_first_in_it_and_the_size_is_asked_for(web) -> None:
    ids = add_band(web, "The Many", 8)
    for number, times in ((5, 6), (2, 3)):
        for time in range(times):
            play(web, ids[number], 3 + time)

    body = web.client.get(f"/api/mixes/{mixes.this_is_id('The Many')}", params={"size": 3}).json()

    assert [t["id"] for t in body["tracks"]][:2] == [ids[5], ids[2]]
    assert len(body["tracks"]) == 3


# ------------------------------------------------------------------------------------------- the artists that go with an artist


def test_the_artists_that_go_with_an_artist_come_with_why_and_a_cover(web) -> None:
    add_band(web, "Same Kind A", 6)
    friends = add_band(web, "Same Kind B", 3)

    answer = web.client.get("/api/artist/similar", params={"name": "Same Kind A"}).json()

    assert answer["name"] == "Same Kind A"
    found = next(item for item in answer["items"] if item["name"] == "Same Kind B")
    assert found == {"name": "Same Kind B", "tracks": 3, "albums": 1, "cover_track_id": friends[0], "why": "Of the same kind of music"}


def test_an_artist_that_nothing_goes_with_or_that_is_not_there_has_an_empty_list(web) -> None:
    add_band(web, "Alone In Gospel", 6, genre="Gospel", year=1990)  # (nobody else of the library is of that kind, and nothing was played)

    assert web.client.get("/api/artist/similar", params={"name": "Alone In Gospel"}).json()["items"] == []
    nobody = web.client.get("/api/artist/similar", params={"name": "Nobody At All"})
    assert nobody.status_code == 200 and nobody.json() == {"name": "Nobody At All", "items": []}


def test_how_many_come_back_is_asked_for(web) -> None:
    add_band(web, "Same Kind A", 6)
    for number in range(5):
        add_band(web, f"Rocker {number}", 3)

    everyone = {item["name"] for item in web.client.get("/api/artist/similar", params={"name": "Same Kind A", "limit": 100}).json()["items"]}
    assert {f"Rocker {number}" for number in range(5)} <= everyone  # (the library the test starts with has a rock artist of its own)
    assert len(web.client.get("/api/artist/similar", params={"name": "Same Kind A", "limit": 2}).json()["items"]) == 2
    assert len(web.client.get("/api/artist/similar", params={"name": "Same Kind A", "limit": 0}).json()["items"]) == 1
    assert web.client.get("/api/artist/similar").status_code == 422


def test_twelve_artists_come_back_when_nothing_is_said_of_how_many(web) -> None:
    add_band(web, "Same Kind A", 6)
    for number in range(16):
        add_band(web, f"Rocker {number:02d}", 3)

    assert len(web.client.get("/api/artist/similar", params={"name": "Same Kind A"}).json()["items"]) == 12


# ------------------------------------------------------------------------------------------- the songs that go with a playlist


def test_a_playlist_is_recommended_songs_that_are_not_in_it(web) -> None:
    before = set(ids_by_title(web.client).values())
    mine = add_band(web, "Mine", 5)
    others = add_band(web, "Others", 8)
    made = playlist(web, "Road", mine)

    answer = web.client.get(f"/api/playlists/{made['id']}/recommended", params={"size": 6, "seed": 3}).json()

    assert answer["playlist_id"] == made["id"]
    got = [t["id"] for t in answer["tracks"]]
    assert 0 < len(got) <= 6 and not set(got) & set(mine) and set(got) <= set(others) | before and set(got) & set(others)


def test_the_same_seed_is_the_same_list_and_a_list_has_twenty_unless_asked_otherwise(web) -> None:
    mine = add_band(web, "Mine", 4)
    for number in range(30):
        add_band(web, f"Else {number}", 1)
    made = playlist(web, "Road", mine)
    url = f"/api/playlists/{made['id']}/recommended"

    first = [t["id"] for t in web.client.get(url, params={"seed": 1}).json()["tracks"]]
    again = [t["id"] for t in web.client.get(url, params={"seed": 1}).json()["tracks"]]

    assert first == again and len(first) == 20
    assert len(web.client.get(url, params={"size": 5}).json()["tracks"]) == 5


def test_the_list_is_the_same_all_day_without_a_seed_and_is_the_list_of_the_day_when_the_seed_is_that_of_the_day(web, monkeypatch) -> None:
    mine = add_band(web, "Mine", 4)
    for number in range(30):
        add_band(web, f"Else {number}", 1)
    made = playlist(web, "Road", mine)
    url = f"/api/playlists/{made['id']}/recommended"

    plain = [t["id"] for t in web.client.get(url).json()["tracks"]]
    today = [t["id"] for t in web.client.get(url, params={"seed": mixes.daily_seed(datetime.now(timezone.utc))}).json()["tracks"]]
    other = [t["id"] for t in web.client.get(url, params={"seed": mixes.daily_seed(datetime.now(timezone.utc)) + 1}).json()["tracks"]]

    assert plain == today and plain != other


def test_an_empty_playlist_has_nothing_recommended_a_smart_one_fills_itself_and_a_missing_one_is_a_404(web) -> None:
    add_band(web, "Mine", 5)
    empty = playlist(web, "Empty", [])
    smart = playlist(web, "Rock", [], kind="smart", rules={"match": "all", "rules": [{"field": "genre", "op": "is", "value": "Rock"}]})

    assert web.client.get(f"/api/playlists/{empty['id']}/recommended").json()["tracks"] == []
    refused = web.client.get(f"/api/playlists/{smart['id']}/recommended")
    assert refused.status_code == 409 and "fills itself" in refused.json()["detail"]
    assert web.client.get("/api/playlists/999999/recommended").status_code == 404


# ------------------------------------------------------------------------------------------- Smart Shuffle


def test_smart_shuffle_plays_the_playlist_with_a_song_that_goes_with_it_after_every_three(web) -> None:
    mine = add_band(web, "Mine", 6)
    others = add_band(web, "Others", 8)
    made = playlist(web, "Road", mine)

    answer = web.client.get(f"/api/playlists/{made['id']}/smart-shuffle", params={"seed": 4}).json()

    assert answer["playlist_id"] == made["id"] and answer["added"] == 2
    assert "".join("+" if t.get("smart") else "." for t in answer["tracks"]) == "...+...+"
    assert sorted(t["id"] for t in answer["tracks"] if not t.get("smart")) == sorted(mine)
    assert {t["id"] for t in answer["tracks"] if t.get("smart")} <= set(others)


def test_smart_shuffle_is_another_order_each_time_unless_a_seed_is_given(web) -> None:
    mine = add_band(web, "Mine", 12)
    made = playlist(web, "Road", mine)
    url = f"/api/playlists/{made['id']}/smart-shuffle"

    seeded = [[t["id"] for t in web.client.get(url, params={"seed": 9}).json()["tracks"]] for _ in range(2)]
    plain = {tuple(t["id"] for t in web.client.get(url).json()["tracks"]) for _ in range(4)}

    assert seeded[0] == seeded[1]
    assert len(plain) > 1


def test_smart_shuffle_of_an_empty_playlist_is_nothing_of_a_smart_one_a_409_and_of_none_a_404(web) -> None:
    empty = playlist(web, "Empty", [])
    smart = playlist(web, "Rock", [], kind="smart", rules={"match": "all", "rules": [{"field": "genre", "op": "is", "value": "Rock"}]})

    assert web.client.get(f"/api/playlists/{empty['id']}/smart-shuffle").json() == {"playlist_id": empty["id"], "tracks": [], "added": 0}
    assert web.client.get(f"/api/playlists/{smart['id']}/smart-shuffle").status_code == 409
    assert web.client.get("/api/playlists/999999/smart-shuffle").status_code == 404


# ------------------------------------------------------------------------------------------- the shelf of "This Is"


def test_the_mixes_come_with_the_this_is_of_the_artists_you_play_most(web) -> None:
    many = add_band(web, "The Many", 6)
    add_band(web, "The Unheard", 6)
    play(web, many[2], 1)

    shelf = web.client.get("/api/mixes").json()["this_is"]

    assert [(card["title"], card["count"], card["cover_track_id"]) for card in shelf] == [("This Is The Many", 6, many[2])]
    assert web.client.get(f"/api/mixes/{shelf[0]['id']}").json()["title"] == "This Is The Many"


def test_the_this_is_shelf_changes_when_a_song_is_played(web) -> None:
    many = add_band(web, "The Many", 6)
    other = add_band(web, "The Other", 6)
    play(web, many[0], 1)
    assert [card["artist"] for card in web.client.get("/api/mixes").json()["this_is"]] == ["The Many"]

    play(web, other[0], 1)
    play(web, other[1], 1)

    assert [card["artist"] for card in web.client.get("/api/mixes").json()["this_is"]] == ["The Other", "The Many"]
