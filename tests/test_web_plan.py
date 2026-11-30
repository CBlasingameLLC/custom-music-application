"""What to get next, from the app: what Spotify's account data adds (the albums saved, the songs liked, the artists followed), the list and the order it can be asked for in, setting an album
aside, and taking the list away."""

from __future__ import annotations

import csv
import io
import json
import zipfile
from pathlib import Path

import pytest

from tests.test_spotify_import import SAMPLE_RECORDS, _write_export_folder
from tests.test_web_import import add, plays, read

LIBRARY = {
    "tracks": [
        {"artist": "Artist A", "album": "Album A", "track": "Song One", "uri": "spotify:track:aaa111"},
        {"artist": "Artist B", "album": "Album B", "track": "Song Three", "uri": "spotify:track:ddd444"},
        {"artist": "Artist B", "album": "Album B", "track": "Song Three", "uri": "spotify:track:ddd444"},  # (twice: one)
        {"artist": "", "album": "No Artist", "track": "Nobody", "uri": "spotify:track:nnn"},  # (nothing to say who: left out)
    ],
    "albums": [{"artist": "Artist C", "album": "Album C", "uri": "spotify:album:eee555"}],
    "shows": [{"name": "Some Podcast", "uri": "spotify:show:fff666"}],
    "episodes": [],
    "bannedTracks": [{"artist": "Artist Z", "album": "Album Z", "track": "Banned", "uri": "spotify:track:zzz"}],
    "artists": [{"name": "Artist A", "uri": "spotify:artist:ggg777"}, {"name": "Artist C", "uri": "spotify:artist:hhh888"}],
    "bannedArtists": [{"name": "Artist Z", "uri": "spotify:artist:zzz"}],
    "other": [],
}


def account_zip(base: Path, library: object = LIBRARY, name: str = "account.zip", text: str | None = None) -> Path:
    """What Spotify sends for "Account data": a few files about the account and, among them, the library."""
    path = base / name
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("Spotify Account Data/Userdata.json", json.dumps({"username": "someone", "email": "someone@example.com"}))
        archive.writestr("Spotify Account Data/YourLibrary.json", text if text is not None else json.dumps(library))
    return path


def saved(web) -> dict:
    return web.client.get("/api/plan").json()["summary"]["saved"]


def played(web, artist: str, album: str, title: str, n: int, ms: int = 180_000) -> None:
    with web.ctx.db() as conn:
        conn.executemany(
            "INSERT INTO play_history (track_id, source, played_at_epoch, ms_played, raw_artist_name, raw_track_name, raw_album_name) VALUES (NULL, 'future_scrobble', ?, ?, ?, ?, ?)",
            [(1_700_000_000 + i, ms, artist, title, album) for i in range(n)],
        )
        conn.commit()


# ------------------------------------------------------------------------------------------- the library in the account data


def test_account_data_is_read_first_and_then_its_saved_library_is_kept(empty_web, tmp_path) -> None:
    web = empty_web
    summary = read(web, account_zip(tmp_path)).result
    assert (summary["library_found"], summary["saved_albums"], summary["saved_songs"], summary["followed_artists"]) == (True, 1, 2, 2)
    assert (summary["music_rows"], summary["total_rows_seen"]) == (0, 0) and saved(web) == {"albums": 0, "songs": 0, "artists": 0}, "reading adds nothing"

    result = add(web, read(web, account_zip(tmp_path))).result
    assert result["inserted"] == 0 and result["library_found"] is True and plays(web) == 0
    assert saved(web) == {"albums": 1, "songs": 2, "artists": 2}
    answer = web.client.get("/api/plan", params={"mode": "plays"}).json()
    assert {(i["artist"], i["album"]) for i in answer["items"]} == {("Artist A", "Album A"), ("Artist B", "Album B"), ("Artist C", "Album C")}
    by_album = {i["album"]: i for i in answer["items"]}
    assert by_album["Album C"]["saved"] is True and by_album["Album A"]["liked"] == 1 and by_album["Album A"]["followed"] is True and by_album["Album B"]["followed"] is False
    assert not list((web.ctx.data_dir / "tmp").iterdir()), "the unpacked ZIP is cleaned up"


def test_the_plays_and_the_library_can_come_in_one_folder(empty_web, tmp_path) -> None:
    folder = _write_export_folder(tmp_path, SAMPLE_RECORDS)
    (folder / "YourLibrary.json").write_text(json.dumps(LIBRARY), encoding="utf-8")
    web = empty_web
    summary = read(web, folder).result
    assert (summary["music_rows"], summary["saved_albums"], summary["saved_songs"]) == (2, 1, 2)
    result = add(web, read(web, folder)).result
    assert (result["inserted"], plays(web), saved(web)["songs"]) == (2, 2, 2)
    by_album = {i["album"]: i for i in web.client.get("/api/plan", params={"mode": "plays"}).json()["items"]}
    album = by_album["Album A"]
    assert (album["plays"], album["liked"], album["followed"], album["songs"]) == (2, 1, True, 2)  # (2 plays, and one of its songs is liked)
    assert list(by_album) == ["Album C", "Album A", "Album B"]  # (a saved album is worth 8, and Album A's 2 plays and a liking 5, and a song liked alone 3)


def test_a_newer_library_replaces_the_one_before_it(empty_web, tmp_path) -> None:
    web = empty_web
    add(web, read(web, account_zip(tmp_path)))
    newer = {"tracks": [], "albums": [{"artist": "Artist D", "album": "Album D"}], "artists": []}
    add(web, read(web, account_zip(tmp_path, newer, "newer.zip")))
    assert saved(web) == {"albums": 1, "songs": 0, "artists": 0}
    assert [i["album"] for i in web.client.get("/api/plan").json()["items"]] == ["Album D"]


def test_a_library_that_says_less_than_expected_is_read_as_far_as_it_goes(empty_web, tmp_path) -> None:
    web = empty_web
    odd = {"tracks": "not a list", "albums": [{"artist": "Artist C"}, "text", {"album": "Nobody"}, {"artist": "Artist E", "album": "Album E"}], "artists": [{"name": ""}, {"uri": "x"}, {"name": "Artist F"}], "future": [1, 2]}
    summary = read(web, account_zip(tmp_path, odd)).result
    assert (summary["library_found"], summary["saved_albums"], summary["saved_songs"], summary["followed_artists"]) == (True, 1, 0, 1)
    nothing = read(web, account_zip(tmp_path, {}, "nothing.zip")).result
    assert (nothing["library_found"], nothing["saved_albums"] + nothing["saved_songs"] + nothing["followed_artists"]) == (True, 0)


def test_a_library_file_that_is_not_one_is_explained(empty_web, tmp_path) -> None:
    web = empty_web
    assert "YourLibrary.json could not be read" in read(web, account_zip(tmp_path, text="{not json", name="a.zip"), expect="error").error
    assert "not a Spotify library file" in read(web, account_zip(tmp_path, [1, 2, 3], "b.zip"), expect="error").error


def test_the_wrong_export_says_what_is_expected(empty_web, tmp_path) -> None:
    other = tmp_path / "other.zip"
    with zipfile.ZipFile(other, "w") as archive:
        archive.writestr("Spotify Account Data/Userdata.json", "{}")
    message = read(empty_web, other, expect="error").error
    assert "Extended streaming history" in message and "YourLibrary.json" in message


def test_saved_things_can_be_forgotten_and_the_plays_stay(empty_web, tmp_path) -> None:
    web = empty_web
    folder = _write_export_folder(tmp_path, SAMPLE_RECORDS)
    (folder / "YourLibrary.json").write_text(json.dumps(LIBRARY), encoding="utf-8")
    add(web, read(web, folder))
    assert web.client.delete("/api/plan/saved").json() == {"removed": 5}  # (1 album, 2 songs, 2 artists)
    assert saved(web) == {"albums": 0, "songs": 0, "artists": 0} and plays(web) == 2


# ------------------------------------------------------------------------------------------- the list


def test_the_list_is_asked_for_in_an_order_and_a_period_and_nothing_else(web) -> None:
    played(web, "Artist A", "Album A", "Song One", 30)
    played(web, "Artist A", "Album A2", "Song Two", 20)
    played(web, "Artist B", "Album B", "Song Three", 12)
    answer = web.client.get("/api/plan").json()
    assert answer["mode"] == "broad" and [i["album"] for i in answer["items"]] == ["Album A", "Album B", "Album A2"]  # (A's second album is worth half of 20: less than B's 12)
    assert web.client.get("/api/plan", params={"mode": "plays"}).json()["items"][1]["album"] == "Album A2"
    assert web.client.get("/api/plan", params={"limit": 1}).json()["items"][0]["rank"] == 1 and len(web.client.get("/api/plan", params={"limit": 1}).json()["items"]) == 1
    assert web.client.get("/api/plan", params={"period": "1y"}).json()["items"] == []  # (the plays are from 2023)
    assert web.client.get("/api/plan", params={"period": "all"}).json()["summary"]["plays"] == 62
    for bad in ({"mode": "random"}, {"period": "7y"}, {"limit": "many"}):
        assert web.client.get("/api/plan", params=bad).status_code == 422


def test_a_song_in_the_library_is_not_wanted_and_the_summary_says_how_much_is_had(web) -> None:
    played(web, "Aurora Vale", "Northern Lights", "Glacier", 30)  # (in the test library)
    played(web, "Artist A", "Album A", "Song One", 10)
    answer = web.client.get("/api/plan").json()
    assert [i["album"] for i in answer["items"]] == ["Album A"]
    assert answer["summary"]["plays"] == 40 and answer["summary"]["covered"] == 0.75 and answer["summary"]["songs_owned"] == 1


def test_an_album_set_aside_is_left_out_listed_and_brought_back(web) -> None:
    played(web, "Artist A", "Album A", "Song One", 30)
    played(web, "Artist B", "Album B", "Song Two", 20)
    assert web.client.post("/api/plan/hide", json={"artist": "Artist A", "album": "Album A", "reason": "have"}).json() == {"ok": True}
    assert [i["album"] for i in web.client.get("/api/plan").json()["items"]] == ["Album B"]
    (entry,) = web.client.get("/api/plan/hidden").json()["items"]
    assert (entry["artist"], entry["album"], entry["reason"]) == ("Artist A", "Album A", "have")
    assert web.client.get("/api/plan").json()["summary"]["hidden"] == 1
    assert web.client.post("/api/plan/unhide", json={"artist": "artist a", "album": "ALBUM A"}).json() == {"restored": 1}
    assert [i["album"] for i in web.client.get("/api/plan").json()["items"]] == ["Album A", "Album B"]
    assert web.client.post("/api/plan/hide", json={"artist": "", "album": "Album A"}).status_code == 422
    assert web.client.post("/api/plan/hide", json={"artist": "A", "album": "B", "reason": "never"}).status_code == 422
    assert web.client.post("/api/plan/hide", json={"artist": "A" * 301, "album": "B"}).status_code == 422


def test_the_list_can_be_taken_away_as_a_spreadsheet_or_as_text(web) -> None:
    played(web, "Artist A", "Album A", "Song One", 30)
    played(web, "=SUM(1+1)", "Album B", "Song Two", 20)
    spreadsheet = web.client.get("/api/plan/export", params={"format": "csv", "mode": "plays"})
    assert spreadsheet.status_code == 200 and spreadsheet.headers["content-type"].startswith("text/csv")
    assert 'filename="what-to-get-next.csv"' in spreadsheet.headers["content-disposition"] and spreadsheet.headers["cache-control"] == "no-store"
    assert spreadsheet.content.startswith(b"\xef\xbb\xbf"), "Excel reads it as UTF-8"
    rows = list(csv.reader(io.StringIO(spreadsheet.content.decode("utf-8-sig"))))
    assert rows[0][:3] == ["Rank", "Artist", "Album"] and [r[1] for r in rows[1:]] == ["Artist A", "'=SUM(1+1)"]
    text = web.client.get("/api/plan/export")
    assert text.headers["content-type"].startswith("text/markdown") and text.text.startswith("# What to get next") and "Artist A" in text.text
    assert 'filename="what-to-get-next.md"' in text.headers["content-disposition"]
    assert web.client.get("/api/plan/export", params={"format": "pdf"}).status_code == 422
    for body in (spreadsheet.text, text.text):
        assert "example.com" not in body and "someone" not in body
