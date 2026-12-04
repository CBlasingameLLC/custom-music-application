"""What the scanner keeps of the names a file has (ingest/names.py): them tidy, a song with guests filed under the artist before them, and the way tags are read said once in the library."""

from __future__ import annotations

from pathlib import Path

import mutagen
import pytest

from musictoolkit.db.connection import connect
from musictoolkit.ingest import scanner, tagedit
from musictoolkit.web.queries import ALBUM_ARTIST_SQL
from tests.conftest import build_web, make_track, scan


@pytest.fixture
def conn(tmp_path: Path):
    connection = connect(tmp_path / "library.db")
    yield connection
    connection.close()


def one(conn, title: str) -> dict:
    return dict(conn.execute("SELECT * FROM tracks WHERE title = ?", (title,)).fetchone())


def artists_of_the_library(conn) -> list[str]:
    return [row["name"] for row in conn.execute(f"SELECT {ALBUM_ARTIST_SQL} AS name FROM tracks t WHERE t.is_missing = 0 GROUP BY name ORDER BY name")]


# ============================================================================================================================== tidy


def test_the_names_of_a_file_are_kept_tidy(tmp_path: Path, conn) -> None:
    music = tmp_path / "music"
    make_track(music, "a.mp3", title=" One\u200b ", artist="Metallica\u200b", albumartist="Metallica\u00a0", album="Ride the Lightning\ufeff", genre="Metal\u3000")
    scanner.scan_library(conn, music)

    row = one(conn, "One")

    assert (row["title"], row["artist"], row["album_artist"], row["album"], row["genre"]) == ("One", "Metallica", "Metallica", "Ride the Lightning", "Metal")


def test_a_tag_with_nothing_that_can_be_seen_in_it_is_no_tag(tmp_path: Path, conn) -> None:
    music = tmp_path / "music"
    make_track(music, "a.mp3", title="One", artist="Metallica", albumartist="\ufeff", album="\u200b", genre=" ")
    scanner.scan_library(conn, music)

    row = one(conn, "One")

    assert (row["album_artist"], row["album"], row["genre"]) == (None, None, None)  # (not "": a name that is nothing is a name that is not there)


def test_an_artist_written_with_something_after_it_is_one_artist_with_the_rest(tmp_path: Path, conn) -> None:
    music = tmp_path / "music"
    make_track(music, "a.mp3", title="Fade to Black", artist="Metallica", album="Ride the Lightning", tracknumber=1)
    make_track(music, "b.mp3", title="Creeping Death", artist="Metallica\u200b", album="Ride the Lightning", tracknumber=2)
    make_track(music, "c.mp3", title="For Whom the Bell Tolls", artist="Metallica ", album="Ride the Lightning", tracknumber=3)
    make_track(music, "d.mp3", title="Ride the Lightning", artist="Metallica\u00a0", album="Ride the Lightning", tracknumber=4)
    scanner.scan_library(conn, music)

    assert artists_of_the_library(conn) == ["Metallica"]


def test_the_file_is_not_written_by_a_scan(tmp_path: Path, conn) -> None:
    music = tmp_path / "music"
    path = make_track(music, "a.mp3", title="One", artist="Metallica\u200b", album="...And Justice for All")
    before = path.read_bytes()
    scanner.scan_library(conn, music)

    assert path.read_bytes() == before
    assert mutagen.File(path, easy=True).tags["artist"][0] == "Metallica\u200b"


# ============================================================================================================================== guests


def test_a_song_with_guests_is_filed_under_the_artist_before_them(tmp_path: Path, conn) -> None:
    music = tmp_path / "music"
    path = make_track(music, "a.mp3", title="Gold Digger", artist="Kanye West feat. Jamie Foxx", album="Late Registration")
    make_track(music, "b.mp3", title="Touch the Sky", artist="Kanye West", album="Late Registration")
    scanner.scan_library(conn, music)

    row = one(conn, "Gold Digger")

    assert (row["artist"], row["album_artist"]) == ("Kanye West feat. Jamie Foxx", "Kanye West")  # (the song keeps who is on it; the album is Kanye West's)
    assert artists_of_the_library(conn) == ["Kanye West"]
    assert "albumartist" not in mutagen.File(path, easy=True).tags  # (and the file is not written to for it)


def test_an_album_artist_with_guests_is_the_artist_before_them(tmp_path: Path, conn) -> None:
    music = tmp_path / "music"
    make_track(music, "a.mp3", title="One", artist="Kanye West", albumartist="Kanye West feat. Jamie Foxx", album="Late Registration")
    scanner.scan_library(conn, music)

    assert one(conn, "One")["album_artist"] == "Kanye West"


@pytest.mark.parametrize("credit", ["Kanye West (feat. Jamie Foxx)", "Kanye West ft. Jamie Foxx", "Kanye West [featuring Jamie Foxx]", "Kanye West (with Jamie Foxx)", "Kanye West; Jamie Foxx"])
def test_every_way_of_naming_a_guest_is_the_same(tmp_path: Path, conn, credit: str) -> None:
    music = tmp_path / "music"
    make_track(music, "a.mp3", title="One", artist=credit, album="Late Registration")
    scanner.scan_library(conn, music)

    assert one(conn, "One")["album_artist"] == "Kanye West"


def test_the_album_artist_a_file_names_is_its_own_choice(tmp_path: Path, conn) -> None:
    music = tmp_path / "music"
    make_track(music, "a.mp3", title="One", artist="Rihanna feat. Kanye West", albumartist="Various Artists", album="Now 54")
    scanner.scan_library(conn, music)

    assert one(conn, "One")["album_artist"] == "Various Artists"


@pytest.mark.parametrize("credit", ["Denzel Curry/Kenny Beats", "Denzel Curry / Kenny Beats", "Denzel Curry/2 Chainz/Mike Dimes", "Denzel Curry/Kenny Beats/"])
def test_the_artists_of_a_song_that_are_joined_with_a_slash_are_the_first_and_its_guests(tmp_path: Path, conn, credit: str) -> None:
    music = tmp_path / "music"
    path = make_track(music, "a.mp3", title="One", artist=credit, album="King of the Mischievous South Vol. 2")
    make_track(music, "b.mp3", title="Two", artist="Denzel Curry", album="Ultimate")
    scanner.scan_library(conn, music)

    row = one(conn, "One")

    assert (row["artist"], row["album_artist"]) == (" ".join(credit.split()), "Denzel Curry")  # (the song keeps who is on it; the album is Denzel Curry's)
    assert artists_of_the_library(conn) == ["Denzel Curry"]  # (not a second artist for every collaboration)
    assert "albumartist" not in mutagen.File(path, easy=True).tags  # (and the file is not written to for it)


def test_an_album_artist_with_a_slash_is_the_artist_before_it(tmp_path: Path, conn) -> None:
    music = tmp_path / "music"
    make_track(music, "a.mp3", title="One", artist="Kenny Beats", albumartist="Denzel Curry/Kenny Beats", album="Unlocked")
    scanner.scan_library(conn, music)

    assert one(conn, "One")["album_artist"] == "Denzel Curry"


def test_an_artist_whose_name_has_a_slash_is_one_artist_and_a_song_with_guests_after_it_is_filed_under_it(tmp_path: Path, conn) -> None:
    music = tmp_path / "music"
    make_track(music, "a.mp3", title="Thunderstruck", artist="AC/DC", album="The Razors Edge")
    make_track(music, "b.mp3", title="Who Made Who", artist="AC/DC/Brian Johnson", album="Who Made Who")
    make_track(music, "c.mp3", title="Plus", artist="+/-", album="Let's Build a Fire")
    scanner.scan_library(conn, music)

    assert (one(conn, "Thunderstruck")["album_artist"], one(conn, "Plus")["album_artist"]) == (None, None)
    assert one(conn, "Who Made Who")["album_artist"] == "AC/DC"
    assert artists_of_the_library(conn) == ["+/-", "AC/DC"]


@pytest.mark.parametrize("credit", ["Kanye West, Jamie Foxx", "Kanye West & Jamie Foxx", "Tyler, The Creator", "Sleeping With Sirens", "Kanye West"])
def test_nothing_is_made_up_for_a_credit_with_no_guest_marker(tmp_path: Path, conn, credit: str) -> None:
    music = tmp_path / "music"
    make_track(music, "a.mp3", title="One", artist=credit, album="Somewhere")
    scanner.scan_library(conn, music)

    assert one(conn, "One")["album_artist"] is None


# ============================================================================================================================== read again


def test_a_scan_leaves_a_file_alone_that_is_what_it_was_and_reads_it_again_when_it_is_asked_to(tmp_path: Path, conn) -> None:
    music = tmp_path / "music"
    make_track(music, "a.mp3", title="One", artist="Metallica", album="Kill 'Em All")
    scanner.scan_library(conn, music)
    conn.execute("UPDATE tracks SET artist = 'Stale', year = 1970")
    conn.commit()

    plain = scanner.scan_library(conn, music)
    assert (plain.unchanged, plain.updated) == (1, 0) and one(conn, "One")["artist"] == "Stale"

    again = scanner.scan_library(conn, music, reread=True)

    assert (again.unchanged, again.updated, again.added) == (0, 1, 0)
    assert one(conn, "One")["artist"] == "Metallica" and one(conn, "One")["year"] is None


def test_a_reread_does_not_bring_back_a_song_that_is_gone_nor_lose_one_that_is_missing(tmp_path: Path, conn) -> None:
    music = tmp_path / "music"
    gone = make_track(music, "a.mp3", title="Gone", artist="A", album="X")
    make_track(music, "b.mp3", title="Here", artist="A", album="X")
    scanner.scan_library(conn, music)
    gone.unlink()

    result = scanner.scan_library(conn, music, reread=True)

    assert result.missing == 1 and one(conn, "Gone")["is_missing"] == 1 and one(conn, "Here")["is_missing"] == 0


# ============================================================================================================================== the library says how it was read


def rules(web) -> str | None:
    with web.ctx.db() as conn:
        row = conn.execute("SELECT value FROM kv WHERE key = ?", (scanner.TAGS_RULES_KEY,)).fetchone()
    return row["value"] if row else None


def stale_row(web, artist: str = "Stale") -> None:
    with web.ctx.db() as conn:
        conn.execute("UPDATE tracks SET artist = ?", (artist,))
        conn.commit()


def artist_now(web) -> str:
    with web.ctx.db() as conn:
        return conn.execute("SELECT artist FROM tracks").fetchone()["artist"]


def scan_job(web, **query) -> object:
    response = web.client.post("/api/library/scan", params=query)
    assert response.status_code == 200, response.text
    return web.ctx.jobs.wait(response.json()["job"]["id"], timeout=60)


def test_the_first_scan_reads_every_file_again_and_says_the_library_was_read_that_way(tmp_path: Path) -> None:
    make_track(tmp_path / "music", "a.mp3", title="One", artist="Metallica", album="Kill 'Em All")
    web = build_web(tmp_path, tmp_path / "music")
    assert rules(web) is None

    first = scan_job(web)

    assert (first.title, first.status) == ("Reading the tags of every song again", "done")
    assert rules(web) == str(scanner.TAGS_RULES)

    stale_row(web)
    second = scan_job(web)  # (the library was read that way: a file that is what it was is left alone)

    assert second.title == "Scanning library" and artist_now(web) == "Stale"


@pytest.mark.parametrize("held", ["1", "2", "0", "4", "x"])  # (2 is how the tags were read before a "/" between artists was told: the library is read again)
def test_a_library_that_was_read_another_way_is_read_again_by_the_next_scan(tmp_path: Path, held: str) -> None:
    make_track(tmp_path / "music", "a.mp3", title="One", artist="Metallica", album="Kill 'Em All")
    web = build_web(tmp_path, tmp_path / "music")
    scan_job(web)
    stale_row(web)
    with web.ctx.db() as conn:
        conn.execute("UPDATE kv SET value = ? WHERE key = ?", (held, scanner.TAGS_RULES_KEY))  # (the rules of the first versions, or of a newer one: read the way these are, it is read again)
        conn.commit()

    job = scan_job(web)

    assert job.title == "Reading the tags of every song again" and artist_now(web) == "Metallica" and rules(web) == str(scanner.TAGS_RULES)


def test_a_library_that_was_read_before_a_slash_told_of_guests_is_filed_again_by_the_next_scan(tmp_path: Path) -> None:
    make_track(tmp_path / "music", "a.mp3", title="One", artist="Denzel Curry/Kenny Beats", album="Unlocked")
    web = build_web(tmp_path, tmp_path / "music")
    scan_job(web)
    with web.ctx.db() as conn:
        conn.execute("UPDATE tracks SET album_artist = NULL")  # (as the first versions kept it: an artist of its own, for every set of artists)
        conn.execute("UPDATE kv SET value = '2' WHERE key = ?", (scanner.TAGS_RULES_KEY,))
        conn.commit()

    job = scan_job(web)

    with web.ctx.db() as conn:
        row = conn.execute("SELECT artist, album_artist FROM tracks").fetchone()
    assert job.title == "Reading the tags of every song again" and (row["artist"], row["album_artist"]) == ("Denzel Curry/Kenny Beats", "Denzel Curry")


def test_only_a_scan_of_every_folder_of_the_library_can_say_it_was_all_read(tmp_path: Path) -> None:
    make_track(tmp_path / "one", "a.mp3", title="One", artist="Metallica", album="Kill 'Em All")
    make_track(tmp_path / "two", "b.mp3", title="Two", artist="Metallica", album="Kill 'Em All")
    web = build_web(tmp_path, tmp_path / "one")
    web.config.library.roots = [str(tmp_path / "one"), str(tmp_path / "two")]

    from musictoolkit.web.routers.manage import submit_scan  # noqa: PLC0415

    part = web.ctx.jobs.wait(submit_scan(web.ctx, [str(tmp_path / "two")]).id, timeout=60)
    assert part.status == "done" and rules(web) is None

    whole = web.ctx.jobs.wait(submit_scan(web.ctx, [str(tmp_path / "one"), str(tmp_path / "two")]).id, timeout=60)
    assert whole.status == "done" and rules(web) == str(scanner.TAGS_RULES)


def test_a_folder_that_was_not_there_does_not_count_as_read(tmp_path: Path) -> None:
    make_track(tmp_path / "one", "a.mp3", title="One", artist="Metallica", album="Kill 'Em All")
    web = build_web(tmp_path, tmp_path / "one")
    web.config.library.roots = [str(tmp_path / "one"), str(tmp_path / "unplugged")]

    from musictoolkit.web.routers.manage import submit_scan  # noqa: PLC0415

    job = web.ctx.jobs.wait(submit_scan(web.ctx, list(web.config.library.roots)).id, timeout=60)

    assert job.status == "done" and job.result["offline_roots"] == [str(tmp_path / "unplugged")] and rules(web) is None


def test_a_scan_with_a_title_of_its_own_keeps_it_when_it_reads_every_file_again(tmp_path: Path) -> None:
    make_track(tmp_path / "music", "a.mp3", title="One", artist="Metallica", album="Kill 'Em All")
    web = build_web(tmp_path, tmp_path / "music")

    from musictoolkit.web.routers.manage import submit_scan  # noqa: PLC0415

    job = web.ctx.jobs.wait(submit_scan(web.ctx, [str(tmp_path / "music")], title="Finding the new songs").id, timeout=60)

    assert job.title == "Finding the new songs" and job.status == "done"


def test_a_refresh_that_has_to_read_every_file_again_says_so_as_a_scan_does(tmp_path: Path) -> None:
    make_track(tmp_path / "music", "a.mp3", title="One", artist="Metallica", album="Kill 'Em All")
    web = build_web(tmp_path, tmp_path / "music")

    from musictoolkit.web.routers.manage import submit_scan  # noqa: PLC0415

    job = web.ctx.jobs.wait(submit_scan(web.ctx, [str(tmp_path / "music")], title="Refreshing library").id, timeout=60)

    assert job.title == "Reading the tags of every song again" and job.status == "done"


def test_a_scan_that_is_asked_to_read_again_does(tmp_path: Path) -> None:
    make_track(tmp_path / "music", "a.mp3", title="One", artist="Metallica", album="Kill 'Em All")
    web = build_web(tmp_path, tmp_path / "music")
    scan(web)
    stale_row(web)

    from musictoolkit.web.routers.manage import submit_scan  # noqa: PLC0415

    job = web.ctx.jobs.wait(submit_scan(web.ctx, [str(tmp_path / "music")], reread=True).id, timeout=60)

    assert job.title == "Reading the tags of every song again" and artist_now(web) == "Metallica"


# ============================================================================================================================== an edit that the file already has


def test_an_edit_that_the_file_already_has_brings_the_library_in_line_with_the_file(tmp_path: Path, conn) -> None:
    music = tmp_path / "music"
    make_track(music, "a.mp3", title="One", artist="Metallica", albumartist="Metallica", album="Kill 'Em All")
    scanner.scan_library(conn, music)
    track = one(conn, "One")
    conn.execute("UPDATE tracks SET album_artist = 'Metallica\u200b', tag_source = 'original' WHERE id = ?", (track["id"],))
    conn.commit()

    result = tagedit.edit_each(conn, [(track["id"], {"album_artist": "Metallica"})])

    assert (result.edited, result.unchanged, result.errors) == (0, 1, [])
    with connect(tmp_path / "library.db") as other:  # (what was brought in line is kept: another connection sees it)
        assert other.execute("SELECT album_artist FROM tracks WHERE id = ?", (track["id"],)).fetchone()["album_artist"] == "Metallica"
    row = one(conn, "One")
    assert row["album_artist"] == "Metallica" and row["tag_source"] == "original"  # (and where the tags came from is what it was)
    assert conn.execute("SELECT COUNT(*) AS n FROM tag_edits").fetchone()["n"] == 0  # (nothing was written, so there is nothing to undo)


def test_an_edit_that_changes_the_file_says_where_the_tags_came_from_as_before(tmp_path: Path, conn) -> None:
    music = tmp_path / "music"
    make_track(music, "a.mp3", title="One", artist="Metallica", album="Kill 'Em All")
    scanner.scan_library(conn, music)
    track = one(conn, "One")

    result = tagedit.edit_each(conn, [(track["id"], {"album": "Kill Em All"})])

    assert (result.edited, result.unchanged) == (1, 0)
    assert one(conn, "One")["tag_source"] == "manual" and one(conn, "One")["album"] == "Kill Em All"
