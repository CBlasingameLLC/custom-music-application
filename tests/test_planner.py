"""What to get next: how names are compared, what counts as a play and as owned, the order the albums come in (each worked out after the ones before it), and what is handed over."""

from __future__ import annotations

import csv
import io
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from musictoolkit.db.connection import connect
from musictoolkit.recommend import planner

NOW = datetime(2026, 10, 10, 12, 0, tzinfo=timezone.utc)
RECENT = int((NOW - timedelta(days=30)).timestamp())
LONG_AGO = int(datetime(2020, 3, 1, tzinfo=timezone.utc).timestamp())


@pytest.fixture
def conn(tmp_path: Path):
    connection = connect(tmp_path / "library.db")
    yield connection
    connection.close()


_files = iter(range(1_000_000))


def own(conn, artist, album, title, album_artist=None) -> None:
    conn.execute(
        "INSERT INTO tracks (file_path, artist, album_artist, album, title, is_missing) VALUES (?, ?, ?, ?, ?, 0)", (f"/music/{next(_files)}.mp3", artist, album_artist, album, title)
    )
    conn.commit()


def play(conn, artist, album, title, n=1, ms=180_000, at=RECENT) -> None:
    """`n` plays of a song, each a second after the one before."""
    conn.executemany(
        "INSERT INTO play_history (track_id, source, played_at_epoch, ms_played, raw_artist_name, raw_track_name, raw_album_name) VALUES (NULL, 'future_scrobble', ?, ?, ?, ?, ?)",
        [(at + i, ms, artist, title, album) for i in range(n)],
    )
    conn.commit()


def save(conn, kind, artist="", album="", title="") -> None:
    conn.execute("INSERT INTO spotify_saved (kind, artist, album, title, saved_at) VALUES (?, ?, ?, ?, 'x')", (kind, artist, album, title))
    conn.commit()


def listed(answer) -> list[tuple[str, str]]:
    return [(item["artist"], item["album"]) for item in answer["items"]]


# ------------------------------------------------------------------------------------------- names


def test_names_are_compared_without_case_accents_punctuation_or_the_edition_they_came_in() -> None:
    assert planner.artist_key("Beyoncé") == planner.artist_key("BEYONCE") == "beyonce"
    assert planner.artist_key("The Beatles") == planner.artist_key("Beatles") == "beatles"
    assert planner.fold("Sigur Rós") == "sigurros" and planner.fold("Björk") == planner.fold("Bjork") == "bjork"
    assert planner.album_key("Abbey Road (Remastered 2009)") == planner.album_key("Abbey Road") == "abbeyroad"
    assert planner.album_key("Rumours [Super Deluxe]") == "rumours" and planner.album_key("Thriller - Special Edition") == "thriller"
    assert planner.title_key("Come Together - Remastered 2009") == planner.title_key("Come Together (2009 Remaster)") == "cometogether"
    assert planner.title_key("Uptown Funk (feat. Bruno Mars)") == "uptownfunk"


def test_names_that_only_look_alike_are_kept_apart() -> None:
    assert planner.album_key("Songs (for the Deaf)") != planner.album_key("Songs")
    assert planner.album_key("Live at Leeds") != planner.album_key("Leeds")
    assert planner.title_key("Song - Live") != planner.title_key("Song")
    assert planner.title_key("Dancing With Myself") == "dancingwithmyself"  # ("with" only counts inside brackets)
    assert planner.artist_key("Tyler, The Creator") == "tylerthecreator"


def test_an_edition_with_more_songs_is_an_album_of_its_own_and_a_remaster_is_not() -> None:
    assert planner.edition_key("Graduation (Deluxe Edition)") == planner.edition_key("Graduation [Deluxe]") == planner.edition_key("Graduation - Deluxe Version") == "graduationdeluxe"
    assert planner.edition_key("Graduation") == "graduation" != planner.edition_key("Graduation (Deluxe Edition)")
    assert planner.edition_key("Dirt (2022 Remaster)") == planner.edition_key("Dirt - Remastered 2011") == planner.edition_key("Dirt [Mono]") == "dirt"
    assert planner.edition_key("Hybrid Theory (20th Anniversary Edition)") == "hybridtheory20thanniversary" != planner.edition_key("Hybrid Theory (Deluxe Edition)")
    assert planner.edition_key("Rumours [Super Deluxe]") != planner.edition_key("Rumours [Deluxe]")  # (two editions with their own songs)
    assert planner.edition_key("(Deluxe Edition)") == "deluxe" and planner.edition_key("") == ""
    assert planner.album_key("Graduation (Deluxe Edition)") == planner.album_key("Graduation")  # (the key for what is owned and what the year of the album is: the songs are the album's)


def test_what_says_that_an_album_has_more_songs() -> None:
    for name in ("Graduation (Deluxe Edition)", "Donda [Deluxe]", "Wonder What's Next (Expanded Edition)", "Thriller - Special Edition", "Hybrid Theory (20th Anniversary Edition)", "X (Bonus Tracks)",
                 "X (Collector's Edition)", "X (Platinum Edition)", "X (Legacy Edition)"):
        assert planner.is_expansion(name), name
    for name in ("Dirt (2022 Remaster)", "Abbey Road", "Album (Explicit)", "Album (Standard Edition)", "Special", "Legacy", "Platinum Collection", "Bonus Beat", "Deluxe", "", None):
        assert not planner.is_expansion(name), name  # (a word of the title is not an edition)


def test_what_says_that_an_album_holds_other_recordings_of_songs() -> None:
    for name in ("Madvillainy Instrumentals", "Madvillainy 2: The Madlib Remix", "Black Gives Way To Blue - Piano Mix", "Dirt (Live)", "Dirt [Live at the Fillmore]", "Live at Leeds", "Live in Hyde Park",
                 "Live From Mars", "Live on Ten", "Live with Friends", "Songs (Acoustic)", "Acoustic Sessions", "MTV Unplugged", "Dirt - Demos", "Dirt (Karaoke Version)", "Dirt (The Remixes)", "Dirt - A Cappella",
                 "Dirt (Stripped)", "Dirt (Reimagined)", "Dirt (Remixed)", "Dirt (Acapella)", "Dirt [A Capella]", "Dirt (Outtakes)", "Dirt (Rarities)", "Dirt [Rehearsals]", "Dirt (Peel Sessions)", "Dirt (Extended Mixes)"):
        assert planner.is_alternate(name), name
    for name in ("Live Through This", "Alive", "Demon Days", "Mixtape", "The Wall", "Dirt (2022 Remaster)", "Dirt (Deluxe Edition)", "Sessions", "Mix", "Olive Tree", "Live", "Rarities", "", None):
        assert not planner.is_alternate(name), name  # (a word of the title is not an edition; only the part that says which edition it is counts for the ones that could be a title)


def test_the_year_that_comes_before_a_remaster_is_part_of_it() -> None:
    assert planner.title_key("Hand of Doom - 2012 - Remaster") == planner.title_key("Hand of Doom") == "handofdoom"
    assert planner.song_name("Planet Caravan - 2012 - Remaster") == "Planet Caravan"
    assert planner.song_name("Come Together - 1969 - Remastered 2009") == "Come Together"
    assert planner.album_key("Dirt - 2022 - Remaster") == planner.album_key("Dirt") == "dirt"
    assert planner.song_name("Lord of This World - 2014 Remaster") == "Lord of This World"  # (one dash, as it always was)
    assert planner.song_name("Jack the Stripper / Fairies Wear Boots - 2012 - Remaster") == "Jack the Stripper / Fairies Wear Boots"


def test_a_year_in_a_name_stays_when_no_remaster_follows_it() -> None:
    assert planner.song_name("Numb - 2003") == "Numb - 2003"
    assert planner.song_name("Song - 1999 - Live") == "Song - 1999 - Live"
    assert planner.song_name("Song - 20012 - Remaster") == "Song - 20012"  # (not a year: only the part that says remaster goes)
    assert planner.song_name("Song - 2012 - Mono Version") == "Song"


def test_a_name_made_only_of_symbols_is_still_a_name_and_the_letters_of_other_scripts_are_kept() -> None:
    assert [planner.album_key(name) for name in ("+", "=", "÷")] == ["+", "=", "÷"]  # (Ed Sheeran's albums: nothing is left of them once punctuation is taken out)
    assert planner.artist_key("!!!") == "!!!"
    assert planner.fold("宇多田ヒカル") == "宇多田ヒカル" and planner.fold("हिन्दी, गाना!") == "हिन्दीगाना"
    assert planner.title_key("(Remastered)") == "remastered"  # (a title that is only a bracket is not made empty by it)
    assert planner.edition_key("(Remastered)") == planner.album_key("(Remastered)") == "remastered"  # (an album whose name is only an edition is not made empty by it either)


# ------------------------------------------------------------------------------------------- what counts


def test_nothing_played_and_nothing_saved_is_an_empty_list(conn) -> None:
    answer = planner.plan(conn, now=NOW)
    assert answer["items"] == [] and answer["summary"]["plays"] == 0 and answer["summary"]["curve"] == [] and answer["summary"]["covered"] == 0.0


def test_a_period_with_no_plays_is_not_an_empty_history(conn) -> None:
    assert planner.plan(conn, now=NOW)["summary"]["history"] is False
    play(conn, "Alpha", "Old", "o", n=5, at=LONG_AGO)
    answer = planner.plan(conn, years=1, now=NOW)
    assert answer["items"] == [] and answer["summary"]["plays"] == 0 and answer["summary"]["history"] is True  # (the screen says "nothing in this period", not "import your history")


def test_a_song_that_was_skipped_is_not_played_but_one_whose_length_is_not_known_is(conn) -> None:
    play(conn, "Alpha", "One", "Skipped", n=10, ms=5_000)
    play(conn, "Alpha", "One", "Heard", n=4, ms=planner.MIN_LISTEN_MS)
    conn.execute(
        "INSERT INTO play_history (track_id, source, played_at_epoch, ms_played, raw_artist_name, raw_track_name, raw_album_name) VALUES (NULL, 'future_scrobble', ?, NULL, 'Alpha', 'Here', 'One')", (RECENT,)
    )
    conn.commit()
    answer = planner.plan(conn, now=NOW)
    assert answer["summary"]["plays"] == 5 and answer["summary"]["songs"] == 2  # ("Skipped" was never played)
    assert answer["items"][0]["plays"] == 5 and [m["title"] for m in answer["items"][0]["missing"]] == ["Heard", "Here"]


def test_plays_with_no_artist_or_no_song_are_set_aside_and_said_so(conn) -> None:
    play(conn, "Various Artists", "Hits", "A Song", n=4)
    play(conn, "Alpha", "One", "", n=2)
    play(conn, "Alpha", "One", "Real", n=5)
    answer = planner.plan(conn, now=NOW)
    assert answer["summary"]["unnamed"] == 6 and answer["summary"]["plays"] == 5
    assert listed(answer) == [("Alpha", "One")]


def test_a_play_made_here_counts_under_the_names_of_the_song_in_the_library(conn) -> None:
    own(conn, "Alpha", "One", "Here")
    track = conn.execute("SELECT id FROM tracks").fetchone()["id"]
    conn.executemany(
        "INSERT INTO play_history (track_id, source, played_at_epoch, ms_played, raw_artist_name, raw_track_name, raw_album_name) VALUES (?, 'future_scrobble', ?, NULL, NULL, NULL, NULL)",
        [(track, RECENT + i) for i in range(6)],
    )
    conn.commit()
    answer = planner.plan(conn, now=NOW)
    assert answer["summary"]["plays"] == 6 and answer["summary"]["songs_owned"] == 1 and answer["summary"]["covered"] == 1.0 and answer["items"] == []


# ------------------------------------------------------------------------------------------- what is owned


def test_a_song_is_owned_whichever_album_it_is_on_and_however_the_names_are_spelled(conn) -> None:
    play(conn, "The Beatles", "Abbey Road (Remastered 2009)", "Come Together - Remastered 2009", n=40)
    play(conn, "The Beatles", "Abbey Road (Remastered 2009)", "Something - Remastered 2009", n=30)
    own(conn, "Beatles", "Greatest Hits", "Come Together")  # (another album, the artist without "The")
    answer = planner.plan(conn, now=NOW)
    (item,) = answer["items"]
    assert (item["artist"], item["album"], item["songs"], item["owned"], item["gain"]) == ("The Beatles", "Abbey Road (Remastered 2009)", 2, 1, 30)
    assert [m["title"] for m in item["missing"]] == ["Something - Remastered 2009"]
    assert answer["summary"]["covered"] == round(40 / 70, 4)


def test_an_artist_filed_with_a_guest_is_the_artist_who_is_played_and_an_accent_is_no_difference(conn) -> None:
    play(conn, "Mark Ronson", "Uptown Special", "Uptown Funk", n=50)
    play(conn, "Björk", "Homogenic", "Jóga", n=20)
    own(conn, "Mark Ronson feat. Bruno Mars", "Uptown Special", "Uptown Funk (feat. Bruno Mars)")
    own(conn, "Bjork", "Homogenic", "Joga")
    assert planner.plan(conn, now=NOW)["items"] == []


def test_another_artists_song_of_the_same_name_is_not_the_one_in_the_library(conn) -> None:
    play(conn, "Alpha", "One", "Intro", n=20)
    own(conn, "Beta", "Two", "Intro")
    assert listed(planner.plan(conn, now=NOW)) == [("Alpha", "One")]


def test_songs_that_are_missing_files_are_not_owned(conn) -> None:
    play(conn, "Alpha", "One", "Song", n=20)
    own(conn, "Alpha", "One", "Song")
    conn.execute("UPDATE tracks SET is_missing = 1")
    conn.commit()
    assert listed(planner.plan(conn, now=NOW)) == [("Alpha", "One")]


# ------------------------------------------------------------------------------------------- the order


def fill(conn) -> None:
    play(conn, "Alpha", "One", "a1", n=50)
    play(conn, "Alpha", "One", "a2", n=30)
    play(conn, "Alpha", "One", "a3", n=20)
    play(conn, "Beta", "Two", "b1", n=40)
    play(conn, "Beta", "Two", "b2", n=40)
    play(conn, "Gamma", "Three", "g1", n=5)
    play(conn, "Delta", "Four", "d1", n=2)  # (too little to be worth a line)


def test_the_albums_come_in_the_order_of_what_they_bring_in_and_say_how_much_of_all_that_is_played(conn) -> None:
    fill(conn)
    answer = planner.plan(conn, mode="plays", now=NOW)
    assert [(i["rank"], i["album"], i["gain"]) for i in answer["items"]] == [(1, "One", 100), (2, "Two", 80), (3, "Three", 5)]
    assert answer["items"][0]["share"] == round(100 / 187, 4)
    assert answer["summary"]["plays"] == 187 and answer["summary"]["candidates"] == 3
    assert answer["summary"]["curve"] == [{"albums": 3, "coverage": round(185 / 187, 4)}]  # (the fourth album, 2 plays, is not in the list)
    assert answer["items"][0]["first_year"] == answer["items"][0]["last_year"] == 2026 and answer["items"][0]["hours"] == 5.0  # (100 plays of 3 minutes)


def test_an_album_is_worked_out_again_after_each_choice_because_a_song_is_on_more_than_one(conn) -> None:
    play(conn, "Xena", "Original", "S", n=150)
    play(conn, "Xena", "Compilation", "S", n=50)  # (the same song, 200 plays in all)
    play(conn, "Xena", "Original", "T", n=10)
    play(conn, "Xena", "Compilation", "U", n=30)
    answer = planner.plan(conn, mode="plays", now=NOW)
    assert [(i["album"], i["gain"]) for i in answer["items"]] == [("Compilation", 230), ("Original", 10)]  # (not 210 for the second: S comes in with the first)
    assert [m["title"] for m in answer["items"][1]["missing"]] == ["T"]
    assert answer["items"][1]["plays"] == 160  # (what was played of it, which is not what it brings in)


def test_a_song_that_is_owned_brings_nothing_in_and_an_album_with_the_rest_of_its_songs_still_does(conn) -> None:
    play(conn, "Xena", "Original", "S", n=150)
    play(conn, "Xena", "Compilation", "S", n=50)
    play(conn, "Xena", "Original", "T", n=10)
    play(conn, "Xena", "Compilation", "U", n=30)
    own(conn, "Xena", "Somewhere Else", "S")
    answer = planner.plan(conn, mode="plays", now=NOW)
    assert [(i["album"], i["gain"], i["owned"], i["songs"]) for i in answer["items"]] == [("Compilation", 30, 1, 2), ("Original", 10, 1, 2)]


def test_the_broad_order_takes_an_artists_further_albums_at_a_discount_and_still_says_what_they_bring_in(conn) -> None:
    for album, plays in (("P1", 100), ("P2", 90), ("P3", 80)):
        play(conn, "Pia", album, f"song of {album}", n=plays)
    play(conn, "Quinn", "Q1", "q", n=60)
    play(conn, "Rae", "R1", "r", n=50)
    by_plays = planner.plan(conn, mode="plays", now=NOW)["items"]
    broad = planner.plan(conn, mode="broad", now=NOW)["items"]
    assert [i["album"] for i in by_plays] == ["P1", "P2", "P3", "Q1", "R1"]
    assert [i["album"] for i in broad] == ["P1", "Q1", "R1", "P2", "P3"]  # (90 at half is 45, below 60 and 50)
    assert [i["gain"] for i in broad] == [100, 60, 50, 90, 80]
    assert planner.plan(conn, mode="broad", now=NOW)["summary"]["curve"][-1]["coverage"] == 1.0  # (the order changes what comes first, not what is reached in the end)


def test_a_further_album_that_would_be_worth_less_than_a_line_at_its_discount_is_left_out_of_the_broad_list(conn) -> None:
    play(conn, "Pia", "P1", "a", n=100)
    play(conn, "Pia", "P2", "b", n=5)  # (5 at half is 2.5)
    assert [i["album"] for i in planner.plan(conn, mode="broad", now=NOW)["items"]] == ["P1"]
    assert [i["album"] for i in planner.plan(conn, mode="plays", now=NOW)["items"]] == ["P1", "P2"]


def test_a_nonsense_order_is_refused_and_the_length_of_the_list_is_kept_within_bounds(conn) -> None:
    with pytest.raises(ValueError):
        planner.plan(conn, mode="random")
    fill(conn)
    assert len(planner.plan(conn, limit=1, now=NOW)["items"]) == 1 and len(planner.plan(conn, limit=0, now=NOW)["items"]) == 1
    assert len(planner.plan(conn, limit=10**9, now=NOW)["items"]) == 3


def test_only_the_plays_of_the_period_are_counted(conn) -> None:
    play(conn, "Alpha", "Old", "o", n=40, at=LONG_AGO)
    play(conn, "Beta", "New", "n", n=20, at=RECENT)
    assert listed(planner.plan(conn, mode="plays", now=NOW)) == [("Alpha", "Old"), ("Beta", "New")]
    year = planner.plan(conn, mode="plays", years=1, now=NOW)
    assert listed(year) == [("Beta", "New")] and year["summary"]["plays"] == 20 and year["years"] == 1
    assert listed(planner.plan(conn, mode="plays", years=3, now=NOW)) == [("Beta", "New")]  # (March 2020 is more than three years before October 2026)


# ------------------------------------------------------------------------------------------- what the person says


def test_an_album_that_is_set_aside_is_left_out_and_comes_back(conn) -> None:
    fill(conn)
    planner.hide(conn, "Alpha", "One", "have", NOW)
    answer = planner.plan(conn, mode="plays", now=NOW)
    assert [i["album"] for i in answer["items"]] == ["Two", "Three"] and answer["summary"]["hidden"] == 1
    assert [(h["artist"], h["album"], h["reason"]) for h in planner.hidden_list(conn)] == [("Alpha", "One", "have")]
    planner.hide(conn, "Alpha", "One", "skip", NOW)  # (changing its mind is not a second entry)
    assert [h["reason"] for h in planner.hidden_list(conn)] == ["skip"]
    assert planner.unhide(conn, "alpha", "ONE (Deluxe Edition)") == 1  # (found by the name the list compares, not the spelling it was hidden under)
    assert [i["album"] for i in planner.plan(conn, mode="plays", now=NOW)["items"]] == ["One", "Two", "Three"]
    with pytest.raises(ValueError):
        planner.hide(conn, "Alpha", "One", "never")


def test_hiding_one_edition_hides_the_others(conn) -> None:
    play(conn, "Alpha", "One (Deluxe)", "a", n=30)
    play(conn, "Alpha", "One", "b", n=20)
    assert [(i["album"], i["songs"]) for i in planner.plan(conn, now=NOW)["items"]] == [("One (Deluxe)", 2)]  # (the two names are one album)
    planner.hide(conn, "Alpha", "One", "skip", NOW)
    assert planner.plan(conn, now=NOW)["items"] == []


def test_a_saved_album_is_listed_though_it_was_never_played_until_the_library_has_some_of_it(conn) -> None:
    save(conn, "album", "Eta", "Dream")
    (item,) = planner.plan(conn, now=NOW)["items"]
    assert (item["artist"], item["album"], item["saved"], item["gain"], item["share"], item["songs"]) == ("Eta", "Dream", True, 0, 0.0, 0)
    own(conn, "Eta", "Dream", "One Song of It")
    assert planner.plan(conn, now=NOW)["items"] == []  # (it is being had: what is left of it is for the songs that were played)


def test_a_liked_song_counts_for_more_than_a_play_and_an_artist_followed_is_marked(conn) -> None:
    save(conn, "song", "Theta", "Lyric", "Liked One")
    save(conn, "artist", "Theta")
    (item,) = planner.plan(conn, now=NOW)["items"]
    assert (item["album"], item["liked"], item["followed"], item["gain"], [m["liked"] for m in item["missing"]]) == ("Lyric", 1, True, 0, [True])
    play(conn, "Theta", "Lyric", "Liked One", n=2)  # (the same song, played too: 2 plays and the liking)
    play(conn, "Iota", "Other", "Plain", n=4)
    answer = planner.plan(conn, mode="plays", now=NOW)
    assert [(i["album"], i["gain"]) for i in answer["items"]] == [("Lyric", 2), ("Other", 4)]  # (2 plays and a liking are worth 5, ahead of 4 plays; "gain" is plays alone)
    assert answer["items"][1]["followed"] is False


def test_what_is_saved_is_replaced_by_a_newer_picture_and_can_be_forgotten(conn) -> None:
    first = planner.replace_saved(conn, [("album", "A", "B", ""), ("song", "A", "B", "C"), ("song", "A", "B", "C"), ("artist", "A", "", "")], NOW)
    assert first == {"albums": 1, "songs": 1, "artists": 1}  # (the same song twice is one)
    assert planner.replace_saved(conn, [("album", "X", "Y", "")], NOW) == {"albums": 1, "songs": 0, "artists": 0}
    assert planner.forget_saved(conn) == 1 and planner.saved_counts(conn) == {"albums": 0, "songs": 0, "artists": 0}


# ------------------------------------------------------------------------------------------- what is handed over


def test_the_spreadsheet_has_names_and_counts_and_nothing_that_runs_when_it_is_opened(conn) -> None:
    play(conn, "=cmd|' /C calc'!A0", "+", "a", n=30)
    play(conn, "Alpha", "=", "b", n=20)
    play(conn, "-Dash", "@home", "c", n=10)
    rows = list(csv.reader(io.StringIO(planner.to_csv(planner.plan(conn, mode="plays", now=NOW)))))
    assert rows[0] == list(planner.COLUMNS) and [r[1:3] for r in rows[1:]] == [["'=cmd|' /C calc'!A0", "+"], ["Alpha", "="], ["'-Dash", "'@home"]]
    assert rows[1][3:8] == ["30", "1.5", "1", "0", "30"]
    assert not any(word in " ".join(planner.COLUMNS).lower() for word in ("ip", "address", "user", "account", "device", "country"))


def test_the_list_as_text_has_the_numbers_it_was_worked_out_from_and_pipes_do_not_break_its_table(conn) -> None:
    fill(conn)
    play(conn, "A|B", "C|D", "x", n=3)
    text = planner.to_markdown(planner.plan(conn, mode="plays", years=3, now=NOW))
    assert text.startswith("# What to get next\n") and "190 plays of 8 songs" in text and "the last 3 years" in text and "most played first" in text
    assert "| 1 | Alpha | One | 100 | 0 of 3 | 52.6% |" in text and "| 4 | A\\|B | C\\|D | 3 | 0 of 1 | 1.6% |" in text
    assert "top 4 → 99%" in text  # (188 of the 190 plays: Delta's 2 are not worth a line)
    assert "broad" in planner.to_markdown(planner.plan(conn, mode="broad", now=NOW))


def test_the_links_look_the_album_up_and_nothing_more(conn) -> None:
    play(conn, "Sigur Rós", "Ágætis byrjun", "Svefn-g-englar", n=9)
    (item,) = planner.plan(conn, now=NOW)["items"]
    assert [link["label"] for link in item["links"]] == ["MusicBrainz", "Bandcamp", "YouTube"]
    assert all(link["url"].startswith("https://") and "Sigur+R%C3%B3s+%C3%81g%C3%A6tis+byrjun" in link["url"] for link in item["links"])


# ------------------------------------------------------------------------------------------- a long history


def test_a_long_history_is_worked_out_in_seconds_not_minutes(conn) -> None:
    """Twenty thousand songs on two thousand albums, ten plays each on average, and a library with a tenth of them."""
    conn.execute("PRAGMA synchronous = OFF")
    plays, tracks = [], []
    for number in range(20_000):
        artist, album = f"Artist {number % 400}", f"Album {number % 2_000}"
        plays.extend((RECENT + number * 100 + i, 200_000, artist, f"Song {number}", album) for i in range(1 + number % 19))
        if number % 10 == 0:
            tracks.append((f"/music/long/{number}.mp3", artist, album, f"Song {number}"))
    conn.executemany("INSERT INTO play_history (track_id, source, played_at_epoch, ms_played, raw_artist_name, raw_track_name, raw_album_name) VALUES (NULL, 'future_scrobble', ?, ?, ?, ?, ?)", plays)
    conn.executemany("INSERT INTO tracks (file_path, artist, album, title, is_missing) VALUES (?, ?, ?, ?, 0)", tracks)
    conn.commit()
    began = time.monotonic()
    answer = planner.plan(conn, now=NOW)
    took = time.monotonic() - began
    assert len(answer["items"]) == 100 and answer["summary"]["candidates"] >= 300 and 0.05 < answer["summary"]["covered"] < 0.2
    assert [point["albums"] for point in answer["summary"]["curve"]][:3] == [10, 25, 50]
    assert answer["summary"]["curve"] == sorted(answer["summary"]["curve"], key=lambda point: point["coverage"]), "more albums never reach less"
    assert took < 15, f"{took:.1f} s for 20,000 songs"


# ------------------------------------------------------------------------------------------- what is kept between two looks


def reads(conn, call) -> tuple[object, int]:
    """What `call` answers, and how many times it read the history and the library from the database to do it."""
    statements: list[str] = []
    conn.set_trace_callback(statements.append)
    try:
        answer = call()
    finally:
        conn.set_trace_callback(None)
    return answer, sum(1 for text in statements if "GROUP BY LOWER(IFNULL(artist" in text or "FROM tracks WHERE is_missing = 0" in text)


def test_what_was_read_is_kept_for_the_next_look_and_read_again_when_the_history_or_the_library_changes(conn) -> None:
    fill(conn)
    first, first_reads = reads(conn, lambda: planner.plan(conn, mode="plays", now=NOW))
    again, again_reads = reads(conn, lambda: planner.plan(conn, mode="broad", now=NOW))  # (another order, the same history: nothing to read again)
    assert (first_reads, again_reads) == (2, 0)
    assert [i["album"] for i in first["items"]] == ["One", "Two", "Three"] and [i["album"] for i in again["items"]] == ["One", "Two", "Three"]

    play(conn, "Zeta", "Last", "z", n=500)  # (a play is added: the history is read again, and the library, which did not change, is not)
    changed, changed_reads = reads(conn, lambda: planner.plan(conn, mode="plays", now=NOW))
    assert changed_reads == 1 and changed["items"][0]["album"] == "Last"

    own(conn, "Zeta", "Last", "z")  # (a song is added to the library)
    owned, owned_reads = reads(conn, lambda: planner.plan(conn, mode="plays", now=NOW))
    assert owned_reads == 1 and "Last" not in [i["album"] for i in owned["items"]]

    conn.execute("UPDATE tracks SET title = 'something else'")  # (retagged: the song is no longer the one that was played)
    conn.commit()
    retagged, retagged_reads = reads(conn, lambda: planner.plan(conn, mode="plays", now=NOW))
    assert retagged_reads == 1 and retagged["items"][0]["album"] == "Last"

    conn.execute("UPDATE tracks SET is_missing = 1")  # (the files are gone)
    conn.commit()
    assert planner.plan(conn, mode="plays", now=NOW)["summary"]["songs_owned"] == 0
    conn.execute("DELETE FROM play_history WHERE raw_artist_name = 'Zeta'")  # (the plays are removed again)
    conn.commit()
    gone, gone_reads = reads(conn, lambda: planner.plan(conn, mode="plays", now=NOW))
    assert gone_reads == 1 and "Last" not in [i["album"] for i in gone["items"]]


def test_each_period_is_kept_apart_and_what_is_kept_has_a_limit(conn) -> None:
    play(conn, "Alpha", "Old", "o", n=40, at=LONG_AGO)
    play(conn, "Beta", "New", "n", n=20, at=RECENT)
    for _ in range(2):  # (asked in turn, twice: each gets its own answer)
        assert listed(planner.plan(conn, mode="plays", now=NOW)) == [("Alpha", "Old"), ("Beta", "New")]
        assert listed(planner.plan(conn, mode="plays", years=1, now=NOW)) == [("Beta", "New")]
    for years in range(1, 12):
        planner.plan(conn, mode="plays", years=years, now=NOW)
    assert len(planner._REMEMBERED) <= planner.MAX_REMEMBERED


def test_two_libraries_are_never_taken_for_one(tmp_path: Path) -> None:
    one, two = connect(tmp_path / "one.db"), connect(tmp_path / "two.db")
    try:
        play(one, "Alpha", "One", "a", n=9)
        play(two, "Beta", "Two", "b", n=9)
        assert listed(planner.plan(one, now=NOW)) == [("Alpha", "One")] and listed(planner.plan(two, now=NOW)) == [("Beta", "Two")]
        assert listed(planner.plan(one, now=NOW)) == [("Alpha", "One")]
    finally:
        one.close()
        two.close()


@pytest.mark.parametrize(
    ("title", "asked"),
    [
        ("Sweat", "Sweat"),
        ("Sweat (feat. Someone)", "Sweat"),
        ("Sweat [feat. Someone]", "Sweat"),
        ("Sweat - Remastered 2011", "Sweat"),
        ("Sweat (Remastered 2011) - Live", "Sweat - Live"),
        ("  Sweat   it  out ", "Sweat it out"),
        ("(feat. Someone)", "(feat. Someone)"),  # (nothing left of it: the title as it is)
        ("(Remastered)", "(Remastered)"),
        ("", ""),
        ("   ", ""),
        (None, ""),
    ],
)
def test_the_title_of_a_song_is_asked_for_without_what_only_says_which_version_it_is(title, asked: str) -> None:
    assert planner.song_name(title) == asked

