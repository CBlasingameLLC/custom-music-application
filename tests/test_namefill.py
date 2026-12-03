"""Fill in from file names: what the name of a file and of its folders says (title, track, disc, artist, album), when it is believed, and that a tag that has a value is never touched."""

from __future__ import annotations

from itertools import count
from pathlib import Path

import pytest

from musictoolkit.db.connection import connect
from musictoolkit.ingest import namefill
from musictoolkit.ingest.namefill import Fix, Song, analyze, clean_folder, disc_of, generic_folder, numbered, parse, split_artist

ROOT = str(Path("/music"))
_ids = count(1)


def song(path: str, title: str = "", artist: str = "", album_artist: str = "", album: str = "", track: int = 0, disc: int = 0, writable: bool = True) -> Song:
    return Song(next(_ids), str(Path(path)), title, artist, album_artist, album, track, disc, writable)


def tagged(artists: tuple[str, ...] = ("Aurora Vale", "The Fernwoods", "Mara Quinn"), per: int = 4) -> list[Song]:
    """A library that is filed Artist/Album, and whose songs say so in their tags: what makes a folder a sure album."""
    return [
        song(f"/music/{artist}/{artist} Album/{n:02d} - Tune {n}.mp3", f"Tune {n}", artist, "", f"{artist} Album", n)
        for artist in artists
        for n in range(1, per + 1)
    ]


def edits(report: namefill.Report) -> dict[int, dict]:
    """Every song that is written to, and what it is given, over every fix (a song can be in the fix of the certainties and in the one of the guesses)."""
    given: dict[int, dict] = {}
    for fix in report.fixes:
        for song_id, changes in fix.edits:
            assert not set(given.get(song_id, {})) & set(changes), "two fixes never write the same tag of one song"
            given.setdefault(song_id, {}).update(changes)
    return given


def fix_of(report: namefill.Report, kind: str, folder: str) -> Fix:
    found = [fix for fix in report.fixes if fix.kind == kind and fix.path == str(Path(folder))]
    assert len(found) == 1, [(fix.kind, fix.path) for fix in report.fixes]
    return found[0]


# ====================================================================================================================== one name

PARSED = [
    ("01 - Come Together", (1, 0, 3, "Come Together")),
    ("01. Come Together", (1, 0, 3, "Come Together")),
    ("01) Come Together", (1, 0, 3, "Come Together")),
    ("(01) Come Together", (1, 0, 3, "Come Together")),
    ("[01] Come Together", (1, 0, 3, "Come Together")),
    ("01 – Come Together", (1, 0, 3, "Come Together")),
    ("1-03 - Time", (3, 1, 3, "Time")),
    ("2.05 Money", (5, 2, 3, "Money")),
    ("Track 04 - Brain Damage", (4, 0, 3, "Brain Damage")),
    ("Track04 - Brain Damage", (4, 0, 3, "Brain Damage")),
    ("01-Come Together", (1, 0, 2, "Come Together")),
    ("01_Come_Together", (1, 0, 2, "Come Together")),
    ("01_-_Come_Together", (1, 0, 2, "Come Together")),
    ("01 Come Together", (1, 0, 1, "Come Together")),
    ("99 Problems", (99, 0, 1, "Problems")),
    ("7-Eleven", (7, 0, 2, "Eleven")),
    ("  01  -  Spaces   Between  ", (1, 0, 3, "Spaces Between")),
    ("01 - Pink Floyd - Time", (1, 0, 3, "Pink Floyd - Time")),
    ("Come Together", (0, 0, 0, "Come Together")),
    ("Come_Together", (0, 0, 0, "Come Together")),
    ("Come_Together - Take 2", (0, 0, 0, "Come_Together - Take 2")),
    ("1979", (0, 0, 0, "1979")),
    ("01", (0, 0, 0, "01")),
    ("Track01", (0, 0, 0, "Track01")),
    ("10,000 Days", (0, 0, 0, "10,000 Days")),
    ("101 - Title", (0, 0, 0, "101 - Title")),
    ("00 - Hidden", (0, 0, 0, "00 - Hidden")),
    ("0-03 - Title", (0, 0, 0, "0-03 - Title")),
    ("01 -Title", (1, 0, 3, "Title")),
    ("01 - Come_Together", (1, 0, 3, "Come_Together")),
    ("01_Come__Together", (1, 0, 2, "Come Together")),
    ("", (0, 0, 0, "")),
]


@pytest.mark.parametrize(("stem", "expected"), PARSED)
def test_a_file_name_says_the_track_it_starts_with_how_sure_that_is_and_the_rest(stem: str, expected: tuple) -> None:
    got = parse(stem)

    assert (got.track, got.disc, got.strength, got.rest) == expected


def test_a_number_and_a_mark_with_a_space_is_surer_than_a_mark_and_surer_than_a_space() -> None:
    strengths = [parse(stem).strength for stem in ("01 - A", "01-A", "01 A", "A")]

    assert strengths == [3, 2, 1, 0]


USABLE = [
    ("Come Together", True), ("Song 2", True), ("1999 Remix", True), ("Track 7 Reprise", True), ("Untitled Goose", True),
    ("Track 01", False), ("Track01", False), ("track 12", False), ("Untitled", False), ("Untitled 3", False), ("Audio Track 05", False), ("AudioTrack05", False), ("Unknown", False),
    ("01", False), ("1979", False), ("", False), ("   ", False), ("-", False),
]


@pytest.mark.parametrize(("title", "usable"), USABLE)
def test_a_name_that_is_a_number_or_track_and_a_number_is_no_title(title: str, usable: bool) -> None:
    assert namefill._usable(title) is usable


@pytest.mark.parametrize(("text", "name"), [("Queen", True), ("Wu-Tang Clan", True), ("U2", True), ("Part 1", False), ("Disc 2", False), ("CD1", False), ("Intro", False), ("Live", False), ("Track 3", False), ("12", False), ("", False), ("Various Artists", False), ("x" * 61, False)])
def test_what_comes_before_a_dash_is_an_artist_unless_it_is_a_number_a_part_or_too_long(text: str, name: bool) -> None:
    assert namefill._name_like(text) is name


# ====================================================================================================================== the folder agrees


def names(*stems: str):
    return [parse(stem) for stem in stems]


def test_a_folder_agrees_on_track_numbers_when_most_of_its_files_start_with_one_and_no_two_are_alike() -> None:
    assert numbered(names("01 - A", "02 - B", "03 - C"))
    assert numbered(names("01-A", "02-B")) and numbered(names("05-A", "06-B", "07-C")), "a mark with no space is enough, whatever the numbers"
    assert numbered(names("01 - A", "02 - B", "C")), "two of three"
    assert not numbered(names("01 - A", "B", "C")), "one of three"
    assert not numbered(names("01 - A", "01 - B", "03 - C")), "two songs cannot be the first"
    assert not numbered([]) and not numbered(names("A", "B"))


def test_the_same_number_on_two_discs_is_not_a_clash() -> None:
    assert numbered(names("1-01 - A", "1-02 - B", "2-01 - C"))
    assert not numbered(names("1-01 - A", "1-01 - B"))


def test_a_name_that_starts_with_a_number_and_a_space_is_a_track_only_when_every_file_does_and_they_start_low() -> None:
    assert numbered(names("01 A", "02 B", "03 C")) and numbered(names("02 A", "03 B", "04 C"))
    assert not numbered(names("99 Problems", "Hard Knock Life")), "99 Problems"
    assert not numbered(names("21 Guns", "22 Acacia Avenue", "23 Skies")), "they do not start low"
    assert not numbered(names("01 A", "02 B")), "two are too few for a space to be enough"
    assert not numbered(names("01 A", "02 B", "C")), "and every one has to"


def test_a_folder_of_one_file_agrees_only_when_the_name_has_a_mark_and_a_space() -> None:
    assert numbered(names("01 - Time")) and numbered(names("01. Time"))
    assert not numbered(names("7-Eleven")) and not numbered(names("99 Problems"))


# ====================================================================================================================== the pieces of a name


def test_an_artist_and_a_title_are_split_at_the_first_dash_that_has_a_space_each_side() -> None:
    assert split_artist("Queen - Bohemian Rhapsody") == ("Queen", "Bohemian Rhapsody")
    assert split_artist("Queen – Bohemian Rhapsody") == ("Queen", "Bohemian Rhapsody") and split_artist("Queen — Bohemian Rhapsody") == ("Queen", "Bohemian Rhapsody")
    assert split_artist("Rock - Paper - Scissors") == ("Rock", "Paper - Scissors")
    assert split_artist("Wu-Tang Clan") is None and split_artist("Bohemian Rhapsody") is None
    assert split_artist("Queen - ") is None and split_artist(" - Title") is None and split_artist("") is None


FOLDERS = [
    ("The Wall", "The Wall"), ("The Wall (1979)", "The Wall"), ("The Wall [1979]", "The Wall"), ("The Wall (1979) [FLAC]", "The Wall"), ("2005 - Graduation", "Graduation"),
    ("Graduation [320]", "Graduation"), ("Graduation (320 kbps)", "Graduation"), ("Graduation [MP3]", "Graduation"), ("Graduation [24-96]", "Graduation"), ("Graduation [FLAC] (2007)", "Graduation"),
    ("Abbey Road (Remastered)", "Abbey Road (Remastered)"), ("  The   Wall ", "The Wall"), ("1989", "1989"), ("(2005)", ""), ("1999 - 2005 - Album", "Album"),
]


@pytest.mark.parametrize(("folder", "album"), FOLDERS)
def test_a_folder_is_an_album_without_the_year_or_the_format_it_carries(folder: str, album: str) -> None:
    assert clean_folder(folder) == album


@pytest.mark.parametrize(("folder", "disc"), [("CD 2", 2), ("CD2", 2), ("Disc 1", 1), ("disc1", 1), ("Disk 3", 3), ("CD1 - Part One", 1), ("Disc 12", 12), ("CD_2", 2), ("Discovery", 0), ("CD", 0), ("CD 0", 0), ("Cd Collection", 0), ("The Wall", 0)])
def test_a_folder_called_cd_disc_or_disk_and_a_number_is_a_disc(folder: str, disc: int) -> None:
    assert disc_of(folder) == disc


@pytest.mark.parametrize(("folder", "generic"), [("Music", True), ("music", True), ("Unknown Album", True), ("New Folder", True), ("Downloads", True), ("2005", True), ("Various Artists", True), ("VA", True), ("", True), ("The Wall", False), ("Pink Floyd", False), ("Music Box", False)])
def test_a_folder_that_is_called_music_or_downloads_is_no_album_and_no_artist(folder: str, generic: bool) -> None:
    assert generic_folder(folder) is generic


# ====================================================================================================================== an album from its names


def test_an_album_with_no_tags_is_filled_from_the_names_of_its_files_and_folders() -> None:
    library = tagged()
    wall = [song(f"/music/Pink Floyd/The Wall/{n:02d} - {title}.mp3") for n, title in enumerate(["In the Flesh", "The Thin Ice", "Another Brick in the Wall"], 1)]

    report = analyze([*library, *wall], [ROOT])

    titles = fix_of(report, "titles", "/music/Pink Floyd/The Wall")
    assert titles.edits == [
        (wall[0].id, {"title": "In the Flesh", "track_number": 1, "album": "The Wall"}),
        (wall[1].id, {"title": "The Thin Ice", "track_number": 2, "album": "The Wall"}),
        (wall[2].id, {"title": "Another Brick in the Wall", "track_number": 3, "album": "The Wall"}),
    ]
    assert titles.counts == {"title": 3, "track_number": 3, "album": 3} and titles.songs == 3 and titles.folder == "Pink Floyd / The Wall"
    guesses = fix_of(report, "guesses", "/music/Pink Floyd/The Wall")
    assert [changes for _, changes in guesses.edits] == [{"artist": "Pink Floyd"}] * 3, "an artist that nothing confirms is a guess"
    assert [fix.kind for fix in report.fixes] == ["titles", "guesses"] and [fix.id for fix in report.fixes] == [1, 2]
    assert titles.key == f"titles|{Path('/music/Pink Floyd/The Wall')}"


def test_an_artist_that_the_library_already_has_is_a_certainty() -> None:
    library = [*tagged(), song("/music/Pink Floyd/Meddle/01 - One of These Days.mp3", "One of These Days", "Pink Floyd", "", "Meddle", 1)]
    wall = [song(f"/music/Pink Floyd/The Wall/{n:02d} - {title}.mp3") for n, title in enumerate(["In the Flesh", "The Thin Ice"], 1)]

    report = analyze([*library, *wall], [ROOT])

    assert [fix.kind for fix in report.fixes] == ["titles"]
    assert [changes for _, changes in report.fixes[0].edits] == [
        {"title": "In the Flesh", "track_number": 1, "artist": "Pink Floyd", "album": "The Wall"},
        {"title": "The Thin Ice", "track_number": 2, "artist": "Pink Floyd", "album": "The Wall"},
    ]


def test_a_tag_that_has_a_value_is_never_given_another() -> None:
    library = tagged()
    half = song("/music/Pink Floyd/The Wall/02 - The Thin Ice.mp3", title="Thin Ice", artist="Roger Waters", album="Not The Wall", track=0)
    full = song("/music/Pink Floyd/The Wall/03 - Another Brick.mp3", title="Brick", artist="Roger Waters", album="Not The Wall", track=9, disc=1)
    other = song("/music/Pink Floyd/The Wall/01 - Flesh.mp3")

    report = analyze([*library, half, full, other], [ROOT])

    given = edits(report)
    assert given[half.id] == {"track_number": 2}, "its title, artist and album are its own"
    assert full.id not in given, "a song that has them all is left as it is"
    assert given[other.id]["title"] == "Flesh" and given[other.id]["track_number"] == 1


def test_a_track_number_is_taken_only_when_the_folder_agrees_on_it() -> None:
    hits = [song("/music/Rap/Hits/99 Problems.mp3"), song("/music/Rap/Hits/Hard Knock Life.mp3")]
    eleven = [song("/music/Misc/Shop/7-Eleven.mp3")]
    spaces = [song(f"/music/Misc/Spaces/{n:02d} Tune {n}.mp3") for n in (1, 2, 3)]
    mostly = [song("/music/Misc/Mostly/02 - Two.mp3"), song("/music/Misc/Mostly/03 - Three.mp3"), song("/music/Misc/Mostly/Four.mp3")]

    report = analyze([*tagged(), *hits, *eleven, *spaces, *mostly], [ROOT])

    given = edits(report)
    assert [given[s.id]["title"] for s in hits] == ["99 Problems", "Hard Knock Life"] and not any("track_number" in given[s.id] for s in hits)
    assert given[eleven[0].id]["title"] == "7-Eleven" and "track_number" not in given[eleven[0].id]
    assert [(given[s.id]["title"], given[s.id]["track_number"]) for s in spaces] == [("Tune 1", 1), ("Tune 2", 2), ("Tune 3", 3)]
    assert [(given[s.id]["title"], given[s.id].get("track_number")) for s in mostly] == [("Two", 2), ("Three", 3), ("Four", None)]


def test_a_folder_whose_numbers_cannot_be_trusted_says_so_when_a_mark_follows_them_and_not_when_only_a_space_does() -> None:
    clash = [song("/music/Misc/Clash/01 - A.mp3", title="A"), song("/music/Misc/Clash/01 - B.mp3", title="B"), song("/music/Misc/Clash/03 - C.mp3", title="C")]
    hits = [song("/music/Rap/Hits/99 Problems.mp3", title="99 Problems"), song("/music/Rap/Hits/Hard Knock Life.mp3", title="Hard Knock Life")]

    report = analyze([*tagged(), *clash, *hits], [ROOT])

    assert [(left.folder, left.songs) for left in report.left] == [("Misc / Clash", 3)]
    assert "do not agree on track numbers" in report.left[0].why
    assert not any("track_number" in changes for changes in edits(report).values())


def test_a_file_named_artist_dash_title_gives_the_title_and_the_artist() -> None:
    library = [*tagged(), song("/music/Queen/Greatest/01 - Radio Ga Ga.mp3", "Radio Ga Ga", "Queen", "", "Greatest", 1)]
    mix = [song(f"/music/Downloads/Mix/{name}.mp3") for name in ("Queen - Bohemian Rhapsody", "Aurora Vale - Tune 9", "Some Unknown - Thing")]

    report = analyze([*library, *mix], [ROOT])

    given = edits(report)
    assert [given[s.id]["title"] for s in mix] == ["Bohemian Rhapsody", "Tune 9", "Thing"]
    assert given[mix[0].id].get("artist") == "Queen" and given[mix[1].id].get("artist") == "Aurora Vale", "the library has these artists: they are certain"
    guesses = fix_of(report, "guesses", "/music/Downloads/Mix")
    assert guesses.edits == [(mix[2].id, {"artist": "Some Unknown"})], "an artist that only this name says is a guess"


def test_every_file_of_a_folder_naming_the_same_artist_makes_it_certain_even_when_the_library_does_not_have_it() -> None:
    mix = [song(f"/music/Downloads/Queen/Queen - {title}.mp3") for title in ("A Kind of Magic", "Radio Ga Ga", "Who Wants to Live Forever")]

    report = analyze([*tagged(), *mix], [ROOT])

    assert [fix.kind for fix in report.fixes] == ["titles"]
    assert [changes["artist"] for _, changes in report.fixes[0].edits] == ["Queen"] * 3
    assert [changes["title"] for _, changes in report.fixes[0].edits][0] == "A Kind of Magic"


def test_the_artist_of_a_song_that_has_one_is_taken_off_the_front_of_its_title_only_when_it_is_the_same() -> None:
    same = song("/music/Queen/Greatest/Queen - Radio Ga Ga.mp3", artist="Queen", album="Greatest", track=1)
    other = song("/music/Queen/Greatest/Queen - Under Pressure.mp3", artist="Queen & David Bowie", album="Greatest", track=2)

    report = analyze([*tagged(), same, other], [ROOT])

    given = edits(report)
    assert given[same.id]["title"] == "Radio Ga Ga"
    assert given[other.id]["title"] == "Queen - Under Pressure", "the artist is not the one in the name: the name is the title"


def test_a_name_with_a_dash_in_it_is_a_title_unless_the_folder_agrees_that_it_is_artist_dash_title() -> None:
    single = song("/music/Misc/One/Rock - Paper - Scissors.mp3")
    two = [song("/music/Misc/Two/Rock - Paper.mp3"), song("/music/Misc/Two/Scissors.mp3")]

    report = analyze([*tagged(), single, *two], [ROOT])

    given = edits(report)
    assert given[single.id]["title"] == "Rock - Paper - Scissors", "one file is no agreement"
    assert given[two[0].id]["title"] == "Rock - Paper" and given[two[1].id]["title"] == "Scissors", "one of two is not two thirds"


def test_the_discs_of_an_album_are_one_fix_and_each_song_is_given_its_disc() -> None:
    discs = [
        song("/music/Pink Floyd/The Wall/CD 1/01 - In the Flesh.mp3"), song("/music/Pink Floyd/The Wall/CD 1/02 - The Thin Ice.mp3"),
        song("/music/Pink Floyd/The Wall/CD 2/01 - Hey You.mp3"), song("/music/Pink Floyd/The Wall/Disc 3/1-02 - Odd.mp3"),
    ]

    report = analyze([*tagged(), *discs], [ROOT])

    wall = fix_of(report, "titles", "/music/Pink Floyd/The Wall")
    assert wall.songs == 4 and wall.folder == "Pink Floyd / The Wall"
    assert [changes for _, changes in wall.edits] == [
        {"title": "In the Flesh", "track_number": 1, "disc_number": 1, "album": "The Wall"},
        {"title": "The Thin Ice", "track_number": 2, "disc_number": 1, "album": "The Wall"},
        {"title": "Hey You", "track_number": 1, "disc_number": 2, "album": "The Wall"},
        {"title": "Odd", "track_number": 2, "disc_number": 1, "album": "The Wall"},
    ], "the disc in the name of a file is the disc; the disc folder is it when the name says none"
    assert [changes["artist"] for _, changes in fix_of(report, "guesses", "/music/Pink Floyd/The Wall").edits] == ["Pink Floyd"] * 4


def test_the_certainties_of_an_album_whose_discs_differ_in_what_they_lack_are_one_fix() -> None:
    first = [song("/music/Pink Floyd/The Wall/CD 1/01 - In the Flesh.mp3"), song("/music/Pink Floyd/The Wall/CD 1/02 - The Thin Ice.mp3")]
    second = [song("/music/Pink Floyd/The Wall/CD 2/01 - Hey You.mp3", title="Hey You"), song("/music/Pink Floyd/The Wall/CD 2/02 - Comfortably Numb.mp3", title="Comfortably Numb")]

    report = analyze([*tagged(), *first, *second], [ROOT])

    wall = fix_of(report, "titles", "/music/Pink Floyd/The Wall")
    assert [(song_id, changes.get("title"), changes["disc_number"]) for song_id, changes in wall.edits] == [
        (first[0].id, "In the Flesh", 1), (first[1].id, "The Thin Ice", 1), (second[0].id, None, 2), (second[1].id, None, 2),
    ]
    assert wall.counts == {"title": 2, "track_number": 4, "disc_number": 4, "album": 4} and wall.songs == 4 and len(wall.rows) == 4
    assert not [fix for fix in report.fixes if fix.kind == "details"], "no fix of its own for the numbers of the disc that has its titles"
    guesses = fix_of(report, "guesses", "/music/Pink Floyd/The Wall")
    assert (guesses.with_id, guesses.shared) == (wall.id, 4)


def test_a_song_that_has_no_artist_or_album_is_given_the_one_that_the_other_songs_of_its_folder_have() -> None:
    folder = [song(f"/music/Mara Quinn/Static Hearts/{n:02d} - Tune {n}.mp3", f"Tune {n}", "Mara Quinn", "", "Static Hearts", n) for n in range(1, 5)]
    blank = song("/music/Mara Quinn/Static Hearts/05 - Last One.mp3")
    odd = song("/music/Misc/Mixed/01 - One.mp3", "One", "A", "", "Mixed", 1)
    odd_two = song("/music/Misc/Mixed/02 - Two.mp3", "Two", "B", "", "Mixed", 2)
    odd_blank = song("/music/Misc/Mixed/03 - Three.mp3")

    report = analyze([*tagged(), *folder, blank, odd, odd_two, odd_blank], [ROOT])

    given = edits(report)
    assert given[blank.id] == {"title": "Last One", "track_number": 5, "artist": "Mara Quinn", "album": "Static Hearts"}
    assert given[odd_blank.id].get("artist") is None, "the other songs do not agree on an artist (a compilation): and the name of the folder above is not one"


def test_a_name_that_says_no_title_is_left_alone_and_told_and_still_gives_what_it_can() -> None:
    tape = [song("/music/Misc Tapes/Tape 1/Track 01.mp3"), song("/music/Misc Tapes/Tape 1/Track 02.mp3"), song("/music/Misc Tapes/Tape 1/Untitled.mp3")]

    report = analyze([*tagged(), *tape], [ROOT])

    assert [(left.folder, left.songs) for left in report.left] == [("Misc Tapes / Tape 1", 3)]
    assert "no title" in report.left[0].why
    given = edits(report)
    assert all("title" not in given[s.id] for s in tape) and all(given[s.id].get("album") == "Tape 1" for s in tape)


def test_the_formats_whose_tags_cannot_be_written_are_counted_and_not_written_to() -> None:
    old = [song("/music/Old/Album/01 - Old Song.wma", writable=False), song("/music/Old/Album/02 - Older.mp3")]

    report = analyze([*tagged(), *old], [ROOT])

    assert report.unwritable == 1, "one song, though it has something to be written in the certainties and in the guesses"
    assert old[0].id not in edits(report) and old[1].id in edits(report)
    assert report.summary()["unwritable"] == report.unwritable


def test_a_song_outside_the_library_folders_and_one_directly_in_one_get_nothing_from_their_folders() -> None:
    outside = song("/elsewhere/Pink Floyd/The Wall/01 - In the Flesh.mp3")
    loose = song("/music/01 - Loose.mp3")

    report = analyze([*tagged(), outside, loose], [ROOT])

    given = edits(report)
    assert given[outside.id]["title"] == "In the Flesh" and "album" not in given[outside.id] and "artist" not in given[outside.id]
    assert given[loose.id]["title"] == "Loose" and "album" not in given[loose.id] and "artist" not in given[loose.id]


def test_a_folder_that_is_an_artists_is_not_an_album() -> None:
    queen = [*tagged(), song("/music/Queen/Greatest/01 - Radio Ga Ga.mp3", "Radio Ga Ga", "Queen", "", "Greatest", 1)]
    bare = song("/music/Queen/02 - Under Pressure.mp3")
    selftitled = song("/music/Metallica/Metallica/01 - Enter Sandman.mp3")

    report = analyze([*queen, bare, selftitled], [ROOT])

    given = edits(report)
    assert "album" not in given[bare.id] and given[bare.id]["title"] == "Under Pressure"
    assert given[selftitled.id]["album"] == "Metallica", "an album that is called as its artist is still an album: the folder above it is the artist's"


def test_a_folder_name_is_only_a_guess_at_an_album_when_the_library_is_not_filed_that_way() -> None:
    scattered = [song(f"/music/Dump/{n:02d} - Tune.mp3", f"Tune {n}", f"Artist {n}", "", f"Album {n}", n) for n in range(1, 13)]
    blank = song("/music/Pink Floyd/The Wall/01 - In the Flesh.mp3")

    report = analyze([*scattered, blank], [ROOT])

    assert report.layout["album_sure"] is False
    assert fix_of(report, "titles", "/music/Pink Floyd/The Wall").edits == [(blank.id, {"title": "In the Flesh", "track_number": 1})]
    guess = fix_of(report, "guesses", "/music/Pink Floyd/The Wall")
    assert guess.edits == [(blank.id, {"artist": "Pink Floyd", "album": "The Wall"})]


def test_a_library_with_too_few_songs_with_an_album_cannot_tell_how_it_is_filed() -> None:
    few = [song(f"/music/A/B/{n:02d} - T.mp3", "T", "A", "", "B", n) for n in range(1, 5)]

    report = analyze([*few, song("/music/C/D/01 - Tune.mp3")], [ROOT])

    assert report.layout["album_sure"] is False and report.layout["albums"] == 4 and report.layout["album_hits"] == 4


def test_the_fixes_come_certainties_first_each_kind_by_folder_and_numbered() -> None:
    blanks = [song("/music/B/Two/01 - Two.mp3"), song("/music/A/One/01 - One.mp3")]
    numbers = [song("/music/Z/Last/05 - Last.mp3", title="Last", artist="Z", album="Last")]

    report = analyze([*tagged(), *blanks, *numbers], [ROOT])

    assert [(fix.id, fix.kind, fix.path) for fix in report.fixes] == [
        (1, "titles", str(Path("/music/A/One"))), (2, "titles", str(Path("/music/B/Two"))), (3, "details", str(Path("/music/Z/Last"))),
        (4, "guesses", str(Path("/music/A/One"))), (5, "guesses", str(Path("/music/B/Two"))),
    ]
    assert fix_of(report, "details", "/music/Z/Last").edits == [(numbers[0].id, {"track_number": 5})]


def test_what_is_written_is_a_blank_less_after_it_is_written() -> None:
    songs = [*tagged(), *(song(f"/music/Pink Floyd/The Wall/{n:02d} - {title}.mp3") for n, title in enumerate(["In the Flesh", "The Thin Ice", "Brick"], 1))]
    given = edits(analyze(songs, [ROOT]))
    fields = {"title": "title", "track_number": "track", "disc_number": "disc", "artist": "artist", "album": "album"}

    written = [
        Song(s.id, s.path, **({"title": s.title, "artist": s.artist, "album_artist": s.album_artist, "album": s.album, "track": s.track, "disc": s.disc} | {fields[k]: v for k, v in given.get(s.id, {}).items()}))
        for s in songs
    ]

    assert given, "something was to be written"
    assert analyze(written, [ROOT]).fixes == [], "a second look finds nothing more"


def test_the_summary_counts_the_folders_the_songs_and_each_thing_that_is_written() -> None:
    blanks = [song(f"/music/Pink Floyd/The Wall/{n:02d} - {title}.mp3") for n, title in enumerate(["In the Flesh", "The Thin Ice"], 1)]

    report = analyze([*tagged(), *blanks], [ROOT])

    assert report.summary() == {
        "songs": 14, "unwritable": 0, "fixes": 2, "edited_songs": 2, "left": 0,
        "layout": {"albums": 12, "album_hits": 12, "album_sure": True, "minimum": 10},
        "kinds": {"titles": 1, "details": 0, "guesses": 1},
        "totals": {"title": 2, "track_number": 2, "disc_number": 0, "artist": 2, "album": 2},
    }
    assert report.edited_songs == 2, "two songs, each in the fix of its certainties and in the one of its guesses"


def test_a_fix_lists_some_of_its_songs_and_says_how_many_it_writes_to() -> None:
    many = [song(f"/music/Pink Floyd/Many/{n:02d} - Tune {n}.mp3") for n in range(1, 12)]

    report = analyze([*tagged(), *many], [ROOT])

    titles = fix_of(report, "titles", "/music/Pink Floyd/Many")
    assert titles.changed == 11 and titles.songs == 11 and len(titles.rows) == namefill.SHOWN_SONGS
    assert titles.rows[0] == {"id": many[0].id, "file": "01 - Tune 1.mp3", "title": "", "track_number": 1, "album": "Many"} or titles.rows[0]["file"] == "01 - Tune 1.mp3"
    assert titles.to_dict()["changed"] == 11 and titles.to_dict()["counts"] == {"title": 11, "track_number": 11, "album": 11}


def test_the_guesses_of_an_album_know_the_fix_of_its_certainties_and_how_many_songs_they_share() -> None:
    wall = [song(f"/music/Pink Floyd/The Wall/{n:02d} - {title}.mp3") for n, title in enumerate(["In the Flesh", "The Thin Ice"], 1)]
    queen = [song("/music/Queen/Greatest/01 - Radio Ga Ga.mp3", "Radio Ga Ga", "", "", "Greatest", 1), song("/music/Queen/Greatest/02 - Under Pressure.mp3", "Under Pressure", "", "", "Greatest", 2)]
    tape = [song("/music/Misc Tapes/Tape 1/Track 01.mp3")]

    report = analyze([*tagged(), *wall, *queen, *tape], [ROOT])

    by_path = {(fix.kind, fix.path): fix for fix in report.fixes}
    wall_titles, wall_guesses = by_path[("titles", str(Path("/music/Pink Floyd/The Wall")))], by_path[("guesses", str(Path("/music/Pink Floyd/The Wall")))]
    assert (wall_guesses.with_id, wall_guesses.shared) == (wall_titles.id, 2) and (wall_titles.with_id, wall_titles.shared) == (0, 0)
    queen_guesses = by_path[("guesses", str(Path("/music/Queen/Greatest")))]
    assert (queen_guesses.with_id, queen_guesses.shared) == (0, 0), "its songs have their titles and numbers: there is no fix of certainties to share them with"
    assert report.edited_songs == len({song_id for fix in report.fixes for song_id, _ in fix.edits})


def test_the_edits_of_a_song_are_one_when_they_are_written() -> None:
    plan = [(1, {"title": "A"}), (2, {"title": "B"}), (1, {"artist": "X"}), (3, {"album": "C"}), (2, {"album": "D"})]

    assert namefill.merged(plan) == [(1, {"title": "A", "artist": "X"}), (2, {"title": "B", "album": "D"}), (3, {"album": "C"})]
    assert namefill.merged([]) == []


# ====================================================================================================================== the library


@pytest.fixture
def conn(tmp_path: Path):
    connection = connect(tmp_path / "names.db")
    yield connection
    connection.close()


def add(conn, path: str, title=None, artist=None, album_artist=None, album=None, track=None, disc=None, missing: int = 0, no_audio: int = 0) -> int:
    cursor = conn.execute(
        "INSERT INTO tracks (file_path, title, artist, album_artist, album, track_number, disc_number, is_missing, no_audio) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (path, title, artist, album_artist, album, track, disc, missing, no_audio),
    )
    conn.commit()
    return cursor.lastrowid


def test_the_songs_that_are_read_are_the_ones_that_can_be_found_and_have_audio_with_their_blanks_as_nothing(conn) -> None:
    kept = add(conn, "/music/A/B/01 - One.mp3", title="  One  ", artist="A  A", album_artist="Z", album="B", track=1, disc=2)
    blank = add(conn, "/music/A/B/02.flac")
    add(conn, "/music/A/B/03 - Gone.mp3", title="Gone", missing=1)
    add(conn, "/music/A/B/04 - Tags only.mp3", title="Tags only", no_audio=1)

    songs = namefill.load(conn)

    assert [(s.id, s.title, s.artist, s.album_artist, s.album, s.track, s.disc, s.writable) for s in songs] == [
        (kept, "One", "A A", "Z", "B", 1, 2, True), (blank, "", "", "", "", 0, 0, True),
    ]


@pytest.mark.parametrize(("path", "writable"), [("/m/a.mp3", True), ("/m/a.FLAC", True), ("/m/a.m4a", True), ("/m/a.ogg", True), ("/m/a.opus", True), ("/m/a.wma", False), ("/m/a.wav", False), ("/m/a.aiff", False)])
def test_a_song_is_writable_when_its_format_has_tags_that_can_be_written(conn, path: str, writable: bool) -> None:
    add(conn, path)

    assert [s.writable for s in namefill.load(conn)] == [writable]


def test_the_blanks_are_counted_from_the_songs_that_can_be_found_and_have_audio(conn) -> None:
    add(conn, "/m/1.mp3", title="T", artist="A", album="B", track=1)
    add(conn, "/m/2.mp3")
    add(conn, "/m/3.mp3", title="   ", artist="  ", album=" ", track=0)
    add(conn, "/m/4.mp3", title="T", album_artist="Z", album="B", track=2)
    add(conn, "/m/5.mp3", title="T", artist="A", album="B", track=3, missing=1)
    add(conn, "/m/6.mp3", no_audio=1)

    assert namefill.count_blanks(conn) == {"songs": 4, "titles": 2, "numbers": 2, "artists": 2, "albums": 2}, "an artist is blank when the album artist is too"


def test_a_library_with_no_songs_has_no_blanks(conn) -> None:
    assert namefill.count_blanks(conn) == {"songs": 0, "titles": 0, "numbers": 0, "artists": 0, "albums": 0}


# ====================================================================================================================== where a song is


def test_a_song_is_in_the_nearest_library_folder_that_holds_it() -> None:
    nested = [ROOT, str(Path("/music/Pink Floyd"))]

    assert namefill._where(str(Path("/music/Pink Floyd/The Wall/01 - X.mp3")), nested).folders == ("The Wall",)
    assert namefill._where(str(Path("/music/Pink Floyd/The Wall/01 - X.mp3")), [ROOT]).folders == ("Pink Floyd", "The Wall")
    assert namefill._where(str(Path("/elsewhere/The Wall/01 - X.mp3")), nested).folders is None
    assert namefill._where(str(Path("/music/01 - X.mp3")), nested).folders == ()


def test_a_disc_folder_straight_under_a_library_folder_gives_the_disc_and_no_album() -> None:
    alone = song("/music/CD 1/01 - Tune.mp3")

    report = analyze([*tagged(), alone], [ROOT])

    assert edits(report)[alone.id] == {"title": "Tune", "track_number": 1, "disc_number": 1}


def test_the_folders_that_are_shown_are_the_last_two_of_the_albums_own() -> None:
    deep = song("/music/Rock/Pink Floyd/The Wall/01 - In the Flesh.mp3")
    disc = song("/music/Rock/Queen/Greatest/CD 2/01 - Radio Ga Ga.mp3")

    report = analyze([*tagged(), deep, disc], [ROOT])

    assert fix_of(report, "titles", "/music/Rock/Pink Floyd/The Wall").folder == "Pink Floyd / The Wall"
    assert fix_of(report, "titles", "/music/Rock/Queen/Greatest").folder == "Queen / Greatest"
    assert namefill.SHOWN_SONGS == 6


# ====================================================================================================================== is the library filed by its folders


def filed(hits: int, total: int) -> list[Song]:
    """`total` songs that have an Album, `hits` of them in a folder of that name."""
    return [
        song(f"/music/Artist {n}/Album {n}/01 - T.mp3", "T", f"Artist {n}", "", f"Album {n}", 1) if n < hits
        else song(f"/music/Dump/Folder {n}/01 - T.mp3", "T", f"Artist {n}", "", f"Elsewhere {n}", 1)
        for n in range(total)
    ]


@pytest.mark.parametrize(("hits", "total", "sure"), [(9, 9, False), (10, 10, True), (11, 11, True), (6, 10, True), (5, 10, False), (7, 11, True), (6, 11, False), (60, 100, True), (59, 100, False)])
def test_a_library_is_filed_by_album_when_ten_songs_or_more_have_an_album_and_sixty_in_a_hundred_of_them_are_in_a_folder_of_its_name(hits: int, total: int, sure: bool) -> None:
    layout = analyze(filed(hits, total), [ROOT]).layout

    assert (layout["albums"], layout["album_hits"], layout["album_sure"]) == (total, hits, sure)


def test_only_the_songs_that_are_in_a_library_folder_and_have_an_album_tell_how_it_is_filed() -> None:
    outside = [song(f"/elsewhere/x{n}/01 - T.mp3", "T", "A", "", "Album", 1) for n in range(10)]
    unnamed = [song(f"/music/Dump/Unnamed {n}/01 - T.mp3", "T", "A", "", "", 1) for n in range(10)]

    layout = analyze([*filed(10, 10), *outside, *unnamed], [ROOT]).layout

    assert (layout["albums"], layout["album_hits"], layout["album_sure"]) == (10, 10, True)


# ====================================================================================================================== which artists are believed


def test_an_artist_that_is_various_is_no_artist_that_the_library_has() -> None:
    various = [song(f"/music/Misc/Hits/{n:02d} - Hit.mp3", "Hit", "Someone", "Various Artists", "Hits", n) for n in range(1, 4)]
    single = song("/music/Misc/One/Various Artists - Tune.mp3")

    report = analyze([*tagged(), *various, single], [ROOT])

    assert edits(report)[single.id]["title"] == "Various Artists - Tune"


def test_an_artist_that_the_library_has_as_an_album_artist_is_an_artist_that_it_has() -> None:
    library = [*tagged(), song("/music/PF/Meddle/01 - One.mp3", "One", "", "Pink Floyd", "Meddle", 1)]
    single = song("/music/Misc/One/Pink Floyd - Time.mp3")

    report = analyze([*library, single], [ROOT])

    assert edits(report)[single.id]["title"] == "Time" and fix_of(report, "titles", "/music/Misc/One").edits[0][1]["artist"] == "Pink Floyd"


def test_a_single_file_that_names_an_artist_the_library_has_is_split_though_a_folder_of_one_agrees_on_nothing() -> None:
    library = [*tagged(), song("/music/Queen/Greatest/01 - Radio Ga Ga.mp3", "Radio Ga Ga", "Queen", "", "Greatest", 1)]
    single = song("/music/Downloads/One/Queen - Under Pressure.mp3")

    report = analyze([*library, single], [ROOT])

    assert edits(report)[single.id]["title"] == "Under Pressure" and edits(report)[single.id]["artist"] == "Queen"


def test_a_folder_of_parts_is_not_a_folder_of_artists() -> None:
    suite = [song(f"/music/Misc/Suite/{name}.mp3") for name in ("Part 1 - Intro", "Part 2 - Main", "Part 3 - Outro")]

    report = analyze([*tagged(), *suite], [ROOT])

    given = edits(report)
    assert [given[s.id]["title"] for s in suite] == ["Part 1 - Intro", "Part 2 - Main", "Part 3 - Outro"]
    assert not any("artist" in given[s.id] for s in suite)


def test_an_artist_that_only_most_of_the_files_name_is_not_a_certainty() -> None:
    mix = [song(f"/music/Downloads/Mix/{name}.mp3") for name in ("Queen - A", "Queen - B", "David Bowie - C")]

    report = analyze([*tagged(), *mix], [ROOT])

    assert [fix.kind for fix in report.fixes] == ["titles", "guesses"]
    assert sorted(changes["artist"] for _, changes in fix_of(report, "guesses", "/music/Downloads/Mix").edits) == ["David Bowie", "Queen", "Queen"]
    assert not any("artist" in changes for _, changes in fix_of(report, "titles", "/music/Downloads/Mix").edits)


def test_a_folder_called_music_or_downloads_is_no_artist_for_the_songs_in_its_folders() -> None:
    nameless = song("/music/Downloads/Mix/Track 01.mp3")

    report = analyze([*tagged(), nameless], [ROOT])

    assert "artist" not in edits(report)[nameless.id]


def test_a_folder_called_artist_dash_album_gives_the_artist_and_the_album() -> None:
    blank = song("/music/Pink Floyd - The Wall (1979)/01 - In the Flesh.mp3")
    known = [*tagged(), song("/music/Pink Floyd/Meddle/01 - One.mp3", "One", "Pink Floyd", "", "Meddle", 1)]

    unknown = analyze([*tagged(), blank], [ROOT])
    sure = analyze([*known, blank], [ROOT])

    assert fix_of(unknown, "titles", "/music/Pink Floyd - The Wall (1979)").edits == [(blank.id, {"title": "In the Flesh", "track_number": 1, "album": "The Wall"})]
    assert fix_of(unknown, "guesses", "/music/Pink Floyd - The Wall (1979)").edits == [(blank.id, {"artist": "Pink Floyd"})], "an artist that nothing confirms is a guess"
    assert fix_of(sure, "titles", "/music/Pink Floyd - The Wall (1979)").edits == [(blank.id, {"title": "In the Flesh", "track_number": 1, "artist": "Pink Floyd", "album": "The Wall"})]


def test_the_artist_of_a_folder_called_artist_dash_album_is_taken_off_its_name_only_when_it_is_the_artist_of_the_song() -> None:
    same = song("/music/Pink Floyd - The Wall/01 - In the Flesh.mp3", title="In the Flesh", artist="Pink Floyd", track=1)
    other = song("/music/Waters - Radio KAOS/01 - Radio Waves.mp3", title="Radio Waves", artist="Roger Waters", track=1)

    report = analyze([*tagged(), same, other], [ROOT])

    given = edits(report)
    assert given[same.id] == {"album": "The Wall"} and given[other.id] == {"album": "Waters - Radio KAOS"}


def test_an_album_that_is_called_as_an_artist_the_library_has_is_an_album_when_a_folder_of_the_artist_is_above_it() -> None:
    library = [*tagged(), song("/music/Metallica/Load/01 - Ain't My Bitch.mp3", "Ain't My Bitch", "Metallica", "", "Load", 1)]
    selftitled = song("/music/Metallica/Metallica/01 - Enter Sandman.mp3")
    bare = song("/music/Metallica/02 - Sad but True.mp3")

    report = analyze([*library, selftitled, bare], [ROOT])

    given = edits(report)
    assert given[selftitled.id]["album"] == "Metallica" and "album" not in given[bare.id]


# ====================================================================================================================== what the other songs of a folder say


def test_what_most_of_a_folders_songs_say_needs_two_songs_and_seven_in_ten() -> None:
    commonest = namefill._commonest

    assert commonest(["A"]) == "" and commonest(["A", ""]) == "", "one song is not most of a folder"
    assert commonest(["A", "A"]) == "A" and commonest(["", "A", "A"]) == "A", "a song that says nothing does not count"
    assert commonest(["A"] * 7 + ["B"] * 3) == "A" and commonest(["A"] * 6 + ["B"] * 4) == ""
    assert commonest(["A"] * 4 + ["B"]) == "A", "not every one of them has to"
    assert commonest([]) == "" and commonest(["", ""]) == ""


def test_a_song_is_given_the_artist_and_the_album_that_the_others_of_its_folder_say_over_what_its_folders_are_called() -> None:
    others = [song(f"/music/The Quinn Sessions/SH/{n:02d} - Tune {n}.mp3", f"Tune {n}", "Mara Quinn", "", "Static Hearts", n) for n in range(1, 5)]
    blank = song("/music/The Quinn Sessions/SH/05 - Last One.mp3")

    report = analyze([*tagged(), *others, blank], [ROOT])

    assert [fix.kind for fix in report.fixes] == ["titles"], "the others say it: it is a certainty"
    assert fix_of(report, "titles", "/music/The Quinn Sessions/SH").edits == [(blank.id, {"title": "Last One", "track_number": 5, "artist": "Mara Quinn", "album": "Static Hearts"})]


def test_one_song_that_has_an_artist_does_not_give_it_to_the_others() -> None:
    one = song("/music/Misc/Pair/01 - One.mp3", "One", "Someone", "", "Pair", 1)
    blank = song("/music/Misc/Pair/02 - Two.mp3")

    report = analyze([*tagged(), one, blank], [ROOT])

    assert "artist" not in edits(report)[blank.id]


def test_songs_by_various_artists_do_not_give_that_artist_to_the_others_of_their_folder() -> None:
    hits = [song(f"/music/Misc/Hits/{n:02d} - Hit {n}.mp3", f"Hit {n}", "Various Artists", "", "Hits", n) for n in range(1, 5)]
    blank = song("/music/Misc/Hits/05 - Hit 5.mp3")

    report = analyze([*tagged(), *hits, blank], [ROOT])

    assert "artist" not in edits(report)[blank.id]


# ====================================================================================================================== one song of a folder


def test_the_artist_that_a_song_has_as_an_album_artist_is_taken_off_the_front_of_its_title() -> None:
    queen = song("/music/Queen/Greatest/Queen - Radio Ga Ga.mp3", album_artist="Queen", album="Greatest", track=1)

    report = analyze([*tagged(), queen], [ROOT])

    assert edits(report)[queen.id]["title"] == "Radio Ga Ga"


def test_numbers_that_clash_are_told_when_a_mark_follows_them_with_no_space_too() -> None:
    clash = [song("/music/Misc/Clash/01-A.mp3", title="A"), song("/music/Misc/Clash/01-B.mp3", title="B"), song("/music/Misc/Clash/03-C.mp3", title="C")]

    report = analyze([*tagged(), *clash], [ROOT])

    assert [(left.folder, left.songs) for left in report.left] == [("Misc / Clash", 3)]


def test_a_disc_that_a_song_has_is_never_given_another() -> None:
    disc_two = song("/music/Pink Floyd/The Wall/CD 1/01 - A.mp3", title="A", artist="Pink Floyd", album="The Wall", track=1, disc=2)
    blank = song("/music/Pink Floyd/The Wall/CD 1/02 - B.mp3")

    report = analyze([*tagged(), disc_two, blank], [ROOT])

    assert disc_two.id not in edits(report) and edits(report)[blank.id]["disc_number"] == 1


def test_the_disc_in_a_name_is_taken_only_when_the_folder_agrees_on_the_numbers() -> None:
    names = [song("/music/Misc/Disordered/1-03 - A.mp3"), song("/music/Misc/Disordered/B.mp3"), song("/music/Misc/Disordered/C.mp3")]

    report = analyze([*tagged(), *names], [ROOT])

    given = edits(report)
    assert not any("disc_number" in given[s.id] or "track_number" in given[s.id] for s in names)
    assert given[names[0].id]["title"] == "1-03 - A"


def test_a_song_that_has_an_artist_is_given_the_album_of_an_artist_dash_album_folder_without_the_artist() -> None:
    tagged_song = song("/music/Pink Floyd - The Wall/01 - X.mp3", title="X", artist="Pink Floyd", track=1)

    report = analyze([*tagged(), tagged_song], [ROOT])

    assert edits(report)[tagged_song.id] == {"album": "The Wall"}


def test_the_certainties_of_two_discs_list_no_more_songs_than_a_fix_lists() -> None:
    first = [song(f"/music/Pink Floyd/The Wall/CD 1/{n:02d} - Tune {n}.mp3") for n in range(1, 5)]
    second = [song(f"/music/Pink Floyd/The Wall/CD 2/{n:02d} - Tune {n}.mp3", title=f"Tune {n}") for n in range(1, 5)]

    report = analyze([*tagged(), *first, *second], [ROOT])

    wall = fix_of(report, "titles", "/music/Pink Floyd/The Wall")
    assert wall.changed == 8 and len(wall.rows) == namefill.SHOWN_SONGS == 6


def test_a_folder_called_music_or_downloads_is_no_album() -> None:
    blank = song("/music/Pink Floyd/Downloads/01 - In the Flesh.mp3")

    report = analyze([*tagged(), blank], [ROOT])

    assert edits(report)[blank.id] == {"title": "In the Flesh", "track_number": 1, "artist": "Pink Floyd"}


def test_a_folder_that_is_called_artist_dash_something_above_an_album_is_no_artist() -> None:
    blank = song("/music/Pink Floyd - Discography/The Wall/01 - In the Flesh.mp3")

    report = analyze([*tagged(), blank], [ROOT])

    assert edits(report)[blank.id] == {"title": "In the Flesh", "track_number": 1, "album": "The Wall"}


def test_a_guess_for_a_song_that_the_certainties_do_not_write_to_is_not_counted_as_shared() -> None:
    blank = song("/music/Pink Floyd/The Wall/01 - In the Flesh.mp3")
    titled = song("/music/Pink Floyd/The Wall/02 - The Thin Ice.mp3", title="The Thin Ice", album="The Wall", track=2)

    report = analyze([*tagged(), blank, titled], [ROOT])

    titles, guesses = fix_of(report, "titles", "/music/Pink Floyd/The Wall"), fix_of(report, "guesses", "/music/Pink Floyd/The Wall")
    assert [song_id for song_id, _ in titles.edits] == [blank.id] and [song_id for song_id, _ in guesses.edits] == [blank.id, titled.id]
    assert (guesses.with_id, guesses.shared) == (titles.id, 1)
