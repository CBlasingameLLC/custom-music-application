"""Mark and fix by hand in the browser: the card on the tools page, the artists whose albums are in pieces, a look at one of them and writing what is ticked (and undoing it), the marks that say what
an artist, an album or a song is, and what both do at a phone's width and for axe."""

from __future__ import annotations

import re
import threading
from pathlib import Path

import mutagen
import pytest
from playwright.sync_api import expect

from musictoolkit.ingest import tagedit, workalbums
from tests.conftest import make_track
from tests.e2e.conftest import add_library, api, wait_until
from tests.e2e.test_accessibility import settled, violations

expect.set_options(timeout=15_000)

PIANIST = "Composer A/Pianist One"
FIRST = "Etudes, Op. 10: No. {n} in C Major"
SECOND = "Etudes, Op. 25: No. {n} in C Major"


def tags_of(path: Path) -> dict:
    tags = mutagen.File(path, easy=True).tags or {}
    return {key: tags[key][0] for key in tags.keys()}


def pieces(live) -> dict[str, Path]:
    """Added to the test library: an artist whose every part of two works is an album of its own (twelve études of one opus, five of another), the way a store sends classical music."""
    files: dict[str, Path] = {}
    for opus, count, name in ((10, 12, FIRST), (25, 5, SECOND)):
        for number in range(1, count + 1):
            title = name.format(n=number)
            files[title] = make_track(live.library / "Composer A", f"{opus}-{number:02d}.mp3", title=title, artist=PIANIST, albumartist="Composer A", album=title)
    return files


def with_pieces(page, live) -> dict[str, Path]:
    files = pieces(live)
    add_library(page, live)
    return files


def another_artist(live) -> None:
    """Three songs of one work by another artist (one album would hold them all)."""
    for number in range(1, 4):
        title = f"Suite No. 1: Part {number}"
        make_track(live.library / "Composer B", f"{number}.mp3", title=title, artist="Composer B/Cellist", albumartist="Composer B", album=title)


def many_works(live, count: int) -> None:
    """`count` works of two songs each by one artist, every part an album of its own."""
    for work in range(1, count + 1):
        for part in range(1, 3):
            title = f"Suite No. {work:02d}: Part {part}"
            make_track(live.library / "Composer C", f"{work:02d}-{part}.mp3", title=title, artist="Composer C/Quartet", albumartist="Composer C", album=title)


def beats(live, count: int = 12) -> None:
    """Twelve songs (a mix needs twelve) by an artist that has no genre, all of 1999."""
    for number in range(count):
        make_track(live.library / "Beats", f"{number}.mp3", title=f"Beat {number}", artist="Beat Maker", album="Beats", date="1999", tracknumber=number + 1)


def with_beats(page, live, count: int = 12) -> None:
    beats(live, count)
    add_library(page, live)


def open_page(page, query: str = "") -> None:
    page.evaluate(f"location.hash = '#/tools/marks{query}'")
    expect(page.get_by_role("heading", name="Mark and fix by hand", level=1)).to_be_visible()


def cards(page):
    return page.locator(".fix-card")


def card(page, album: str):
    return page.locator(".fix-card", has=page.locator(".fix-title strong", has_text=album))


def look(page, artist: str = "Composer A") -> None:
    page.get_by_role("button", name=f"Look at {artist}").click()
    expect(page.locator(".mark-look")).to_be_visible()


def write(page, songs: int) -> None:
    page.get_by_role("button", name=f"Write to {songs} songs").click()
    page.locator(".modal").get_by_role("button", name=f"Write to {songs} songs").click()


def find(page, label: str, term: str) -> None:
    page.get_by_label(label).fill(term)


def pick(page, kind: str, title: str) -> None:
    page.get_by_role("list", name=re.compile("^Found for")).get_by_role("button", name=re.compile(rf"^{kind}\s*{re.escape(title)}")).click()


def marks(page):
    return page.get_by_role("list", name="Marks", exact=True).get_by_role("listitem")


def mix(page, mix_id: str) -> dict:
    return api(page, f"/mixes/{mix_id}?size=200")


def jobs_heard_of(page) -> None:
    """Waits until the page has heard that the scan which added the music is over (it looks every four seconds): that refreshes the page by itself, so a test of a refresh that the page asks for has to
    let it come first, or the page seems to have asked."""
    wait_until(page, "import('/static/js/state.js').then((m) => m.jobs.get().items.length > 0 && m.jobs.get().items.every((j) => j.status === 'done'))", 15)
    page.wait_for_load_state("networkidle")


# ============================================================================================================================== the tools page


def test_the_tools_page_has_a_card_that_says_how_many_artists_have_albums_in_pieces_and_opens_the_page(page, live) -> None:
    with_pieces(page, live)

    page.evaluate("location.hash = '#/tools'")
    tool = page.locator(".tool-card", has_text="Mark and fix by hand")

    expect(tool.locator("h2")).to_have_text("Mark and fix by hand")
    expect(tool.locator(".tool-status")).to_have_text("1 artist with albums in pieces")
    tool.click()
    expect(page.get_by_role("heading", name="Mark and fix by hand", level=1)).to_be_visible()


def test_the_card_counts_the_marks_too(page, live) -> None:
    with_beats(page, live)
    api(page, "/tools/marks", "POST", {"kind": "artist", "artist": "Beat Maker", "field": "family", "value": "hip-hop"})

    page.evaluate("location.hash = '#/tools'")

    expect(page.locator(".tool-card", has_text="Mark and fix by hand").locator(".tool-status")).to_have_text("1 mark")


# ============================================================================================================================== albums cut into pieces


def test_the_page_lists_the_artist_whose_albums_are_in_pieces_and_what_it_would_be(page, live) -> None:
    with_pieces(page, live)

    open_page(page)

    listed = page.get_by_role("list", name="Artists with albums in pieces").get_by_role("listitem")
    expect(listed).to_have_count(1)
    expect(listed.first).to_contain_text("Composer A")
    expect(listed.first).to_contain_text("17 albums for 17 songs; 2 albums if each work were one album.")
    stats = page.locator(".stat-row .stat strong")
    expect(stats.nth(0)).to_have_text("0")
    expect(stats.nth(1)).to_have_text("1")
    expect(page.locator(".fix-look").first).to_have_text("1 artist has songs named “Work: Part” that are an album each, such as an album for every movement of a symphony.")


def test_a_look_shows_a_card_for_each_work_with_its_songs_in_the_order_of_the_parts(page, live) -> None:
    with_pieces(page, live)
    open_page(page)

    look(page)

    expect(page.locator(".mark-look")).to_have_text("17 songs of Composer A would be written to, in 2 albums. Composer A would have 2 albums instead of 17.")
    expect(cards(page)).to_have_count(2)
    first = card(page, "Etudes, Op. 10")
    expect(first.locator(".fix-title")).to_have_text(f"Etudes, Op. 10 · {PIANIST}")
    expect(first.locator(".chip")).to_have_text("The name of the work")
    expect(first.locator(".fix-head .subtle").last).to_have_text("All 12 songs written to")
    expect(first.locator(".fix-says-one")).to_have_text("12 songs, on 12 albums now.")
    expect(first.locator(".fix-says li")).to_have_text(["The album name “Etudes, Op. 10” is written to 12 songs.", "The number of the song on the album, in the order of the parts, is written to 12 songs."])
    songs = first.locator(".fix-row")
    expect(songs).to_have_count(12)
    expect(songs.nth(0).locator(".fix-song strong")).to_have_text("No. 1 in C Major")
    expect(songs.nth(0).locator(".fix-change", has_text="Album")).to_have_text("AlbumEtudes, Op. 10: No. 1 in C MajorEtudes, Op. 10")
    expect(songs.nth(0).locator(".fix-change", has_text="Track")).to_have_text("Track1")
    expect(songs.nth(9).locator(".fix-song strong")).to_have_text("No. 10 in C Major")
    expect(songs.nth(9).locator(".fix-change", has_text="Track")).to_have_text("Track10")
    expect(page.locator(".fix-chosen")).to_have_text("2 albums ticked")
    expect(page.get_by_role("button", name="Write to 17 songs")).to_be_enabled()


def test_writing_puts_each_work_in_one_album_and_numbers_its_songs(page, live) -> None:
    files = with_pieces(page, live)
    open_page(page)
    look(page)

    write(page, 17)

    expect(page.get_by_text("Updated tags on 17 songs")).to_be_visible()
    for number in range(1, 13):
        tags = tags_of(files[FIRST.format(n=number)])
        assert (tags["album"], tags["tracknumber"].split("/")[0]) == ("Etudes, Op. 10", str(number))
    for number in range(1, 6):
        tags = tags_of(files[SECOND.format(n=number)])
        assert (tags["album"], tags["tracknumber"].split("/")[0]) == ("Etudes, Op. 25", str(number))
    assert {tags_of(path).get("discnumber") for path in files.values()} == {None}, "the songs have no disc number, and none is written"
    expect(page.locator(".mark-look")).to_have_text("Every work of Composer A that has two songs or more is already one album: nothing needs writing.")
    expect(cards(page)).to_have_count(0)
    expect(page.get_by_role("list", name="Artists with albums in pieces")).to_have_count(0)
    expect(page.locator(".fix-look").first).to_have_text("No artist in your library has an album for every part of its works. To look at one anyway, find it below.")
    assert api(page, "/tools/marks/info")["pieces"] == []


def test_an_album_that_is_unticked_is_not_written(page, live) -> None:
    files = with_pieces(page, live)
    before = tags_of(files[SECOND.format(n=1)])
    open_page(page)
    look(page)

    card(page, "Etudes, Op. 25").get_by_role("checkbox").uncheck()

    expect(page.locator(".fix-chosen")).to_have_text("1 album ticked")
    expect(card(page, "Etudes, Op. 25")).to_have_class(re.compile("off"))
    write(page, 12)
    expect(page.get_by_text("Updated tags on 12 songs")).to_be_visible()
    assert tags_of(files[FIRST.format(n=1)])["album"] == "Etudes, Op. 10"
    assert tags_of(files[SECOND.format(n=1)]) == before


def test_no_album_ticked_cannot_be_written_and_tick_all_ticks_them_again(page, live) -> None:
    with_pieces(page, live)
    open_page(page)
    look(page)

    page.get_by_role("button", name="Untick all").click()

    expect(page.locator(".fix-chosen")).to_have_text("No album is ticked")
    expect(page.get_by_role("button", name="Write to 0 songs")).to_be_disabled()
    page.get_by_role("button", name="Tick all", exact=True).click()
    expect(page.locator(".fix-chosen")).to_have_text("2 albums ticked")
    expect(page.get_by_role("button", name="Write to 17 songs")).to_be_enabled()


def test_it_can_be_undone_from_the_message_and_the_albums_are_in_pieces_again(page, live) -> None:
    files = with_pieces(page, live)
    before = {title: tags_of(path) for title, path in files.items()}
    open_page(page)
    look(page)
    write(page, 17)
    expect(page.get_by_text("Updated tags on 17 songs")).to_be_visible()

    page.get_by_role("button", name="Undo", exact=True).first.click()

    expect(page.get_by_text("Undone: 17 songs restored")).to_be_visible()
    assert {title: tags_of(path) for title, path in files.items()} == before
    expect(cards(page)).to_have_count(2)  # (the page looked again: the albums are in pieces again)


def test_it_can_be_undone_later_from_the_recent_changes_of_the_page(page, live) -> None:
    files = with_pieces(page, live)
    before = {title: tags_of(path) for title, path in files.items()}
    open_page(page)
    look(page)
    write(page, 17)
    expect(page.get_by_text("Updated tags on 17 songs")).to_be_visible()
    page.evaluate("location.hash = '#/tools'")
    open_page(page)

    recent = page.locator(".batch-row")
    expect(recent).to_have_count(1)
    expect(recent).to_contain_text("17 songs · album, track")
    recent.get_by_role("button", name="Undo").click()

    expect(page.get_by_text("Undone: 17 songs restored")).to_be_visible()
    assert {title: tags_of(path) for title, path in files.items()} == before
    expect(page.locator(".batch-row")).to_have_count(0)


def test_an_album_that_changed_after_the_look_is_skipped_and_told_and_the_rest_is_written(page, live) -> None:
    files = with_pieces(page, live)
    open_page(page)
    look(page)
    with live.ctx.db() as conn:  # (a song of the first album was numbered by something else since the look)
        conn.execute("UPDATE tracks SET track_number = 4 WHERE title = ?", (FIRST.format(n=4),))
        conn.commit()

    write(page, 17)

    expect(page.get_by_text("Updated tags on 5 songs")).to_be_visible()
    expect(page.locator(".toast").filter(has_text="1 album changed since you looked and was skipped. Look again to see it.")).to_be_visible()
    assert tags_of(files[SECOND.format(n=1)])["album"] == "Etudes, Op. 25"
    assert tags_of(files[FIRST.format(n=4)])["album"] == FIRST.format(n=4), "not written: it is not what the person saw"


def test_a_page_of_albums_is_shown_and_the_rest_come_with_show_more_and_a_new_look_starts_again(page, live) -> None:
    many_works(live, 22)
    add_library(page, live)
    open_page(page, "?artist=Composer%20C")

    expect(cards(page)).to_have_count(20)
    expect(page.get_by_role("button", name="Show more (2 left)")).to_be_visible()
    expect(page.get_by_role("button", name="Write to 44 songs")).to_be_enabled()
    page.get_by_role("button", name="Show more (2 left)").click()
    expect(cards(page)).to_have_count(22)
    expect(page.get_by_role("button", name=re.compile("^Show more"))).to_have_count(0)
    look(page, "Composer C")
    expect(cards(page)).to_have_count(20)


def test_an_album_that_is_already_in_order_is_told_and_not_listed_or_written(page, live) -> None:
    for number in range(1, 13):
        make_track(live.library / "Composer A", f"10-{number:02d}.mp3", title=FIRST.format(n=number), artist=PIANIST, albumartist="Composer A", album="Etudes, Op. 10", tracknumber=number, discnumber=1)
    for number in range(1, 6):
        make_track(live.library / "Composer A", f"25-{number:02d}.mp3", title=SECOND.format(n=number), artist=PIANIST, albumartist="Composer A", album=SECOND.format(n=number))
    add_library(page, live)
    open_page(page, "?artist=Composer%20A")

    expect(page.locator(".mark-look")).to_have_text("5 songs of Composer A would be written to, in 1 album. Composer A would have 2 albums instead of 6.")
    expect(page.get_by_text("1 album is already in order and is not listed.")).to_be_visible()
    expect(cards(page)).to_have_count(1)
    expect(card(page, "Etudes, Op. 25")).to_be_visible()
    expect(page.locator(".fix-chosen")).to_have_text("1 album ticked")
    expect(page.get_by_role("button", name="Write to 5 songs")).to_be_enabled()


def test_cancelling_the_question_writes_nothing(page, live) -> None:
    files = with_pieces(page, live)
    before = {title: tags_of(path) for title, path in files.items()}
    open_page(page)
    look(page)

    page.get_by_role("button", name="Write to 17 songs").click()
    page.locator(".modal").get_by_role("button", name="Cancel").click()

    expect(page.locator(".modal")).to_have_count(0)
    page.wait_for_timeout(500)
    assert {title: tags_of(path) for title, path in files.items()} == before
    assert [job for job in api(page, "/jobs")["jobs"] if job["kind"] == "tags"] == []


def test_while_songs_are_being_written_the_button_waits_and_the_job_is_shown(page, live, monkeypatch: pytest.MonkeyPatch) -> None:
    with_pieces(page, live)
    gate = threading.Event()
    real = tagedit.edit_each

    def slow(*args, **more):
        gate.wait(20)
        return real(*args, **more)

    monkeypatch.setattr(tagedit, "edit_each", slow)
    open_page(page)
    look(page)

    write(page, 17)

    expect(page.locator(".job-banner")).to_be_visible()
    expect(page.get_by_role("button", name="Write to 17 songs")).to_be_disabled()
    expect(page.get_by_role("button", name="Look at Composer A")).to_be_disabled()
    gate.set()
    expect(page.get_by_text("Updated tags on 17 songs")).to_be_visible()


def test_a_look_that_was_replaced_in_another_window_cannot_be_written_and_the_page_says_so(page, live) -> None:
    page.allowed_statuses.add(409)
    another_artist(live)
    files = with_pieces(page, live)
    open_page(page, "?artist=Composer%20A")
    expect(cards(page)).to_have_count(2)
    api(page, "/tools/marks/pieces/look", "POST", {"artist": "Composer B", "use_names": True})  # (another window looked at another artist: the look that this page holds is out of date)

    write(page, 17)

    expect(page.locator(".toast").filter(has_text="That list is out of date. Look again.")).to_be_visible()
    expect(page.locator(".job-banner")).to_have_count(0)
    assert tags_of(files[FIRST.format(n=1)])["album"] == FIRST.format(n=1), "nothing is written"


def late_look(monkeypatch: pytest.MonkeyPatch, fail: bool = False):
    """Composer A's look answers late (after `gate` is set), once `armed` is set; and fails then when asked."""
    armed, started, gate = threading.Event(), threading.Event(), threading.Event()
    real = workalbums.propose

    def slow(songs, **more):
        if armed.is_set() and songs and songs[0].credit == "Composer A":
            started.set()
            gate.wait(20)
            if fail:
                raise RuntimeError("this look went wrong")
        return real(songs, **more)

    monkeypatch.setattr(workalbums, "propose", slow)
    return armed, started, gate


def pick_artist(page, term: str, name: str) -> None:
    find(page, "Look at any other artist", term)
    page.get_by_role("list", name=f"Found for {term}").get_by_role("button", name=re.compile(rf"^Artist\s*{name}")).click()


def test_a_look_that_answers_late_does_not_replace_the_look_that_was_asked_after_it(page, live, monkeypatch: pytest.MonkeyPatch) -> None:
    pieces(live)
    another_artist(live)
    add_library(page, live)
    armed, started, gate = late_look(monkeypatch)
    open_page(page)
    expect(page.get_by_role("button", name="Look at Composer A")).to_be_visible()  # (the page has what it asks the artists of: only the look is made to wait)
    armed.set()

    page.get_by_role("button", name="Look at Composer A").click()
    assert started.wait(10)
    expect(page.locator(".spinner")).to_be_visible()
    pick_artist(page, "composer b", "Composer B")
    expect(page.locator(".mark-look")).to_contain_text("of Composer B")
    expect(cards(page)).to_have_count(1)
    expect(page.locator(".spinner")).to_have_count(0)
    gate.set()
    page.wait_for_timeout(1500)

    expect(page.locator(".mark-look")).to_contain_text("of Composer B")
    expect(cards(page)).to_have_count(1)
    expect(page.locator(".spinner")).to_have_count(0)


def test_a_look_that_fails_late_is_not_told_when_another_look_was_asked_after_it(page, live, monkeypatch: pytest.MonkeyPatch) -> None:
    page.allowed_statuses.add(500)
    pieces(live)
    another_artist(live)
    add_library(page, live)
    armed, started, gate = late_look(monkeypatch, fail=True)
    open_page(page)
    expect(page.get_by_role("button", name="Look at Composer A")).to_be_visible()
    armed.set()

    page.get_by_role("button", name="Look at Composer A").click()
    assert started.wait(10)
    pick_artist(page, "composer b", "Composer B")
    expect(cards(page)).to_have_count(1)
    gate.set()
    page.wait_for_timeout(1500)

    expect(page.locator(".toast")).to_have_count(0)
    expect(cards(page)).to_have_count(1)
    expect(page.locator(".mark-look")).to_contain_text("of Composer B")


def test_any_other_artist_is_found_by_what_is_typed_and_looked_at(page, live) -> None:
    with_pieces(page, live)
    open_page(page)

    find(page, "Look at any other artist", "composer")
    page.get_by_role("list", name="Found for composer").get_by_role("button", name=re.compile(r"^Artist\s*Composer A")).click()

    assert page.get_by_role("list", name=re.compile("^Found for")).count() == 0, "what was found is still listed after one was chosen"  # (at once, not when the typing has settled)
    expect(cards(page)).to_have_count(2)
    expect(page.get_by_label("Look at any other artist")).to_have_value("")
    expect(page.get_by_role("list", name=re.compile("^Found for"))).to_have_count(0)


def test_nothing_found_for_what_is_typed_is_said(page, live) -> None:
    with_pieces(page, live)
    open_page(page)

    find(page, "Look at any other artist", "zzzz nothing like it")

    expect(page.get_by_role("list", name="Found for zzzz nothing like it")).to_have_text("Nothing found for “zzzz nothing like it”.")


def test_every_artist_that_matches_is_offered_and_not_the_first_only(page, live) -> None:
    another_artist(live)
    many_works(live, 1)
    with_pieces(page, live)
    open_page(page)

    find(page, "Look at any other artist", "composer")

    found = page.get_by_role("list", name="Found for composer").get_by_role("button")
    expect(found).to_have_count(3)
    assert sorted(re.sub(r"\s+", " ", text).strip() for text in found.all_inner_texts()) == ["Artist Composer A 17 songs", "Artist Composer B 3 songs", "Artist Composer C 2 songs"]


def test_the_picker_says_that_it_is_looking_until_the_answer_has_come(page, live) -> None:
    with_pieces(page, live)
    open_page(page)
    held = []
    searching = re.compile(r"/api/search\?")
    page.route(searching, lambda route: held.append(route))  # (the answer is kept back until the test lets it go)

    find(page, "Look at any other artist", "composer")

    for _ in range(100):  # (the search is asked for once the typing has settled)
        if held:
            break
        page.wait_for_timeout(50)
    assert held, "the search was asked for"
    expect(page.get_by_role("list", name="Found for composer")).to_have_text("Looking…")  # (asked for, and not answered)
    page.unroute(searching)  # (the requests that were kept back go on their way)
    expect(page.get_by_role("list", name="Found for composer").get_by_role("button", name=re.compile(r"^Artist\s*Composer A"))).to_be_visible()
    expect(page.get_by_text("Looking…")).to_have_count(0)


def test_an_artist_with_no_work_of_two_songs_says_that_there_is_nothing_to_put_in_one_album(page, live) -> None:
    for number in range(1, 4):
        make_track(live.library / "Solo", f"{number}.mp3", title=f"Plain Song {number}", artist="Solo Artist", albumartist="Solo Artist", album="Plain Album", tracknumber=number)
    add_library(page, live)
    open_page(page)

    find(page, "Look at any other artist", "solo")
    page.get_by_role("list", name="Found for solo").get_by_role("button", name=re.compile(r"^Artist\s*Solo Artist")).click()

    expect(page.locator(".mark-look")).to_have_text("No work of Solo Artist has two songs or more by one performer, so there is nothing to put in one album.")
    expect(cards(page)).to_have_count(0)


def test_the_name_that_the_songs_already_have_can_be_used_or_left(page, live) -> None:
    for number in range(1, 4):
        title = f"Suite No. 1: Part {number}"
        make_track(live.library / "Composer B", f"{number}.mp3", title=title, artist="Composer B/Cellist", albumartist="Composer B", album="Cello Suites")
    add_library(page, live)
    open_page(page)
    find(page, "Look at any other artist", "composer b")
    page.get_by_role("list", name="Found for composer b").get_by_role("button", name=re.compile(r"^Artist\s*Composer B")).click()

    expect(card(page, "Cello Suites").locator(".chip")).to_have_text("The album its songs already have")
    page.get_by_label("Name an album after the album that its songs already have").uncheck()

    expect(card(page, "Suite No. 1")).to_be_visible()
    expect(card(page, "Suite No. 1").locator(".chip")).to_have_text("The name of the work")
    page.get_by_label("Name an album after the album that its songs already have").check()
    expect(card(page, "Cello Suites")).to_be_visible()


def test_an_artist_that_is_not_in_the_library_is_told_so(page, live) -> None:
    add_library(page, live)
    open_page(page, "?artist=Nobody%20At%20All")

    expect(page.locator(".toast").filter(has_text="That artist is not in the library")).to_be_visible()
    expect(cards(page)).to_have_count(0)


def test_the_bar_of_the_albums_is_held_at_the_top_while_the_albums_scroll_and_goes_with_them_before_the_marks(page, live) -> None:
    with_pieces(page, live)
    page.set_viewport_size({"width": 1280, "height": 420})  # (short, so that the form of the marks can be scrolled up to the top of the window)
    open_page(page, "?artist=Composer%20A")
    expect(cards(page)).to_have_count(2)
    bar = page.locator(".fix-bar")
    assert page.evaluate("getComputedStyle(document.querySelector('.fix-bar')).position") == "sticky"
    scroller = page.locator("#main")
    top = scroller.bounding_box()["y"]

    cards(page).last.evaluate("(e) => e.scrollIntoView({ block: 'start' })")  # (among the albums, past the place where the bar began)
    page.wait_for_timeout(300)
    held = bar.bounding_box()
    assert 0 <= held["y"] - top <= 8, f"the bar is not held at the top of the window while the albums scroll: {held}, the window starts at {top}"

    form = page.locator("label.field", has_text="Kind of music")
    form.evaluate("(e) => e.scrollIntoView({ block: 'start' })")  # (the marks are what is being worked on now)
    page.wait_for_timeout(300)
    edge, field = bar.bounding_box(), form.bounding_box()
    assert edge["y"] + edge["height"] <= field["y"] + 1, f"the bar of the albums lies over the form of the marks: {edge} over {field}"


def test_the_address_of_an_artist_looks_at_it_and_has_it_ready_to_mark(page, live) -> None:
    with_pieces(page, live)

    open_page(page, "?artist=Composer%20A")

    expect(cards(page)).to_have_count(2)
    expect(page.locator(".mark-subject")).to_contain_text("Artist: Composer A")
    expect(page.get_by_label("Kind of music")).to_be_visible()


def test_the_address_of_an_album_has_the_album_ready_to_mark(page, live) -> None:
    with_pieces(page, live)

    open_page(page, "?artist=Composer%20A&album=Etudes%2C%20Op.%2010%3A%20No.%201%20in%20C%20Major")

    expect(page.locator(".mark-subject")).to_contain_text("Album: Etudes, Op. 10: No. 1 in C Major by Composer A")


def test_the_page_of_an_artist_has_a_button_that_opens_this_page_with_the_artist_ready(page, live) -> None:
    with_pieces(page, live)
    page.evaluate("location.hash = '#/artist/Composer%20A'")

    page.locator(".hero-actions").get_by_role("button", name="Mark or fix").click()

    expect(page.get_by_role("heading", name="Mark and fix by hand", level=1)).to_be_visible()
    expect(cards(page)).to_have_count(2)
    expect(page.locator(".mark-subject")).to_contain_text("Artist: Composer A")


def test_the_page_of_an_album_has_a_button_that_opens_this_page_with_the_album_ready(page, live) -> None:
    with_pieces(page, live)
    key = next(item["key"] for item in api(page, "/albums?limit=500")["items"] if item["album"] == FIRST.format(n=1))
    page.evaluate(f"location.hash = '#/album/{key}'")

    page.locator(".hero-actions").get_by_role("button", name="Mark or fix").click()

    expect(page.get_by_role("heading", name="Mark and fix by hand", level=1)).to_be_visible()
    expect(page.locator(".mark-subject")).to_contain_text(f"Album: {FIRST.format(n=1)} by Composer A")
    expect(cards(page)).to_have_count(2)


# ============================================================================================================================== marks


def test_an_artist_marked_as_a_kind_of_music_is_listed_and_its_songs_are_in_that_mix(page, live) -> None:
    with_beats(page, live)
    open_page(page)
    assert "tracks" not in mix(page, "family-hip-hop")

    find(page, "Find an artist, an album or a song", "beat")
    pick(page, "Artist", "Beat Maker")
    expect(page.locator(".mark-subject")).to_contain_text("Artist: Beat Maker")
    page.get_by_label("Kind of music").select_option(label="Hip-Hop & Rap")
    page.get_by_role("button", name="Save the mark").click()

    expect(page.locator(".toast").filter(has_text="Marked. The mixes use it from now on, over what the tags and MusicBrainz say.")).to_be_visible()
    expect(marks(page)).to_have_count(1)
    expect(marks(page).first).to_contain_text("Artist")
    expect(marks(page).first).to_contain_text("Beat Maker")
    expect(marks(page).first).to_contain_text("Kind of music: Hip-Hop & Rap")
    expect(page.locator(".stat-row .stat strong").first).to_have_text("1")
    expect(page.get_by_text("1 mark (1 on an artist).")).to_be_visible()
    assert sorted(t["title"] for t in mix(page, "family-hip-hop")["tracks"]) == sorted(f"Beat {n}" for n in range(12))


def test_a_mark_is_taken_back_and_the_songs_are_in_that_mix_no_more(page, live) -> None:
    with_beats(page, live)
    api(page, "/tools/marks", "POST", {"kind": "artist", "artist": "Beat Maker", "field": "family", "value": "hip-hop"})
    open_page(page)
    assert len(mix(page, "family-hip-hop")["tracks"]) == 12
    jobs_heard_of(page)

    page.get_by_role("button", name="Remove the mark on Beat Maker").click()

    expect(marks(page)).to_have_count(0)
    expect(page.get_by_text("No marks yet.")).to_be_visible()
    assert "tracks" not in mix(page, "family-hip-hop")


def test_a_mark_that_is_gone_when_it_is_removed_is_told_and_the_list_is_read_again(page, live) -> None:
    with_beats(page, live)
    saved = api(page, "/tools/marks", "POST", {"kind": "artist", "artist": "Beat Maker", "field": "family", "value": "hip-hop"})
    open_page(page)
    expect(marks(page)).to_have_count(1)
    jobs_heard_of(page)
    api(page, f"/tools/marks/{saved['id']}", "DELETE")  # (taken back in another window)

    page.get_by_role("button", name="Remove the mark on Beat Maker").click()

    expect(page.locator(".toast").filter(has_text="That mark is not there any more")).to_be_visible()
    expect(marks(page)).to_have_count(0)


def test_a_year_is_a_mark_and_moves_the_songs_to_that_decade(page, live) -> None:
    with_beats(page, live)
    open_page(page)
    assert len(mix(page, "decade-1990")["tracks"]) == 12

    find(page, "Find an artist, an album or a song", "beat")
    pick(page, "Artist", "Beat Maker")
    page.get_by_label("Year", exact=True).fill("1985")
    expect(page.get_by_role("button", name="Save the mark")).to_be_enabled()
    page.get_by_role("button", name="Save the mark").click()

    expect(marks(page).first).to_contain_text("Year: 1985")
    assert len(mix(page, "decade-1980")["tracks"]) == 12
    assert "tracks" not in mix(page, "decade-1990")


def test_no_decade_leaves_the_songs_out_of_the_mixes_of_a_decade(page, live) -> None:
    with_beats(page, live)
    open_page(page)
    find(page, "Find an artist, an album or a song", "beat")
    pick(page, "Artist", "Beat Maker")

    page.get_by_label("No decade: keep it out of the mixes of a decade").check()

    expect(page.get_by_label("Year", exact=True)).to_be_disabled()
    page.get_by_role("button", name="Save the mark").click()
    expect(marks(page).first).to_contain_text("Year: none (left out of the mixes of a decade)")
    assert "tracks" not in mix(page, "decade-1990")


def test_a_kind_of_music_of_none_leaves_the_songs_out_of_the_mixes_of_a_kind(page, live) -> None:
    with_beats(page, live)
    api(page, "/tools/marks", "POST", {"kind": "artist", "artist": "Beat Maker", "field": "family", "value": "rock"})
    open_page(page)
    assert len(mix(page, "family-rock")["tracks"]) == 12
    find(page, "Find an artist, an album or a song", "beat")
    pick(page, "Artist", "Beat Maker")

    page.get_by_label("Kind of music").select_option(label="None of these: keep it out of the mixes of a kind of music")
    page.get_by_role("button", name="Save the mark").click()

    expect(marks(page)).to_have_count(1)
    expect(marks(page).first).to_contain_text("Kind of music: none (left out of the mixes of a kind of music)")
    assert "tracks" not in mix(page, "family-rock")


def test_a_year_of_three_digits_is_refused_before_it_is_sent(page, live) -> None:
    with_beats(page, live)
    open_page(page)
    find(page, "Find an artist, an album or a song", "beat")
    pick(page, "Artist", "Beat Maker")

    page.get_by_label("Year", exact=True).fill("198")
    expect(page.locator(".mark-problem")).to_have_count(0)  # (not while it is being typed)
    page.get_by_label("Year", exact=True).blur()

    expect(page.locator(".mark-problem")).to_have_text("Type the year with four digits, like 1998.")
    expect(page.get_by_label("Year", exact=True)).to_have_attribute("aria-invalid", "true")
    expect(page.get_by_role("button", name="Save the mark")).to_be_disabled()
    page.get_by_label("Year", exact=True).fill("1985")
    expect(page.locator(".mark-problem")).to_have_count(0)
    expect(page.get_by_role("button", name="Save the mark")).to_be_enabled()


def test_nothing_chosen_cannot_be_saved_and_two_choices_are_two_marks(page, live) -> None:
    with_beats(page, live)
    open_page(page)
    find(page, "Find an artist, an album or a song", "beat")
    pick(page, "Artist", "Beat Maker")
    expect(page.get_by_role("button", name="Save the mark")).to_be_disabled()
    options = page.get_by_label("Kind of music").locator("option")
    expect(options).to_have_count(17)  # (leave it as it is, the fifteen kinds, none of them)
    expect(options.first).to_have_text("Leave as it is")
    expect(options.last).to_have_text("None of these: keep it out of the mixes of a kind of music")

    page.get_by_label("Kind of music").select_option(label="Pop")
    page.get_by_label("Year", exact=True).fill("1985")

    page.get_by_role("button", name="Save 2 marks").click()
    expect(marks(page)).to_have_count(2)
    expect(page.locator(".toast").filter(has_text="2 marks saved. The mixes use them from now on")).to_be_visible()


def test_an_album_and_a_song_are_marked_through_the_picker_and_the_most_particular_mark_wins(page, live) -> None:
    with_beats(page, live, 13)
    api(page, "/tools/marks", "POST", {"kind": "artist", "artist": "Beat Maker", "field": "family", "value": "hip-hop"})
    open_page(page)

    find(page, "Find an artist, an album or a song", "beats")
    pick(page, "Album", "Beats")
    expect(page.locator(".mark-subject")).to_contain_text("Album: Beats by Beat Maker")
    page.get_by_label("Kind of music").select_option(label="Pop")
    page.get_by_role("button", name="Save the mark").click()
    expect(marks(page)).to_have_count(2)

    find(page, "Find an artist, an album or a song", "beat 3")
    pick(page, "Song", "Beat 3")
    expect(page.locator(".mark-subject")).to_contain_text("Song: Beat 3 by Beat Maker")
    page.get_by_label("Kind of music").select_option(label="Jazz")
    page.get_by_role("button", name="Save the mark").click()

    expect(marks(page)).to_have_count(3)
    expect(page.get_by_text("3 marks (1 on an artist, 1 on an album and 1 on a song).")).to_be_visible()
    assert sorted(t["title"] for t in mix(page, "family-pop")["tracks"]) == sorted(f"Beat {n}" for n in range(13) if n != 3), "the song's own mark is over its album's"
    assert "tracks" not in mix(page, "family-hip-hop"), "the album's mark is over its artist's"


def test_the_form_can_be_given_up_and_another_thing_chosen(page, live) -> None:
    with_beats(page, live)
    open_page(page)
    find(page, "Find an artist, an album or a song", "beat")
    pick(page, "Artist", "Beat Maker")
    page.get_by_label("Kind of music").select_option(label="Pop")

    page.get_by_role("button", name="Choose another").click()

    expect(page.get_by_label("Find an artist, an album or a song")).to_be_visible()
    expect(page.get_by_label("Kind of music")).to_have_count(0)
    find(page, "Find an artist, an album or a song", "beat")
    pick(page, "Artist", "Beat Maker")
    expect(page.get_by_label("Kind of music")).to_have_value("")  # (what was chosen before is not kept)
    page.get_by_label("Year", exact=True).fill("19")
    page.get_by_label("Year", exact=True).blur()
    expect(page.locator(".mark-problem")).to_have_count(1)
    page.get_by_role("button", name="Choose another").click()
    find(page, "Find an artist, an album or a song", "beat")
    pick(page, "Artist", "Beat Maker")
    page.get_by_label("Year", exact=True).fill("19")
    page.wait_for_timeout(300)  # (long enough for it to have been said, if it were going to be)
    expect(page.locator(".mark-problem")).to_have_count(0)  # (what was wrong before is not said again before the year has been left)


def test_the_form_is_empty_for_the_next_thing_chosen_after_marks_were_saved(page, live) -> None:
    with_beats(page, live)
    open_page(page)
    find(page, "Find an artist, an album or a song", "beat")
    pick(page, "Artist", "Beat Maker")
    page.get_by_label("Kind of music").select_option(label="Pop")
    page.get_by_label("Year", exact=True).fill("1985")
    page.get_by_role("button", name="Save 2 marks").click()
    expect(marks(page)).to_have_count(2)
    expect(page.get_by_label("Kind of music")).to_have_count(0)  # (the form is put away)

    find(page, "Find an artist, an album or a song", "beat")
    pick(page, "Artist", "Beat Maker")

    expect(page.get_by_label("Kind of music")).to_have_value("")
    expect(page.get_by_label("Year", exact=True)).to_have_value("")
    expect(page.get_by_role("button", name="Save the mark")).to_be_disabled()


def test_what_the_server_refuses_is_told_and_the_marks_are_listed_again(page, live) -> None:
    page.allowed_statuses.add(422)
    with_beats(page, live)
    open_page(page)
    find(page, "Find an artist, an album or a song", "beat")
    pick(page, "Artist", "Beat Maker")
    page.get_by_label("Year", exact=True).fill("2999")

    page.get_by_role("button", name="Save the mark").click()

    expect(page.locator(".toast").filter(has_text="that is not a year that can be right")).to_be_visible()
    expect(marks(page)).to_have_count(0)


# ============================================================================================================================== a phone and axe


def test_the_page_does_not_run_over_the_edge_of_a_phone(phone, live) -> None:
    with_pieces(phone, live)
    api(phone, "/tools/marks", "POST", {"kind": "artist", "artist": "Composer A", "field": "family", "value": "classical"})
    open_page(phone)
    look(phone)
    expect(cards(phone)).to_have_count(2)

    assert phone.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")
    for box in phone.locator(".fix-card").all():
        edge = box.bounding_box()
        assert edge is not None and edge["x"] >= 0 and edge["x"] + edge["width"] <= 391
    expect(phone.get_by_role("button", name="Write to 17 songs")).to_be_visible()
    find(phone, "Find an artist, an album or a song", "composer")
    expect(phone.get_by_role("list", name="Found for composer")).to_be_visible()
    assert phone.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")


@pytest.mark.parametrize("theme", ["dark", "light"])
@pytest.mark.parametrize("state", ["before", "found", "marking", "marked"])
def test_every_state_of_the_page_passes_axe_in_both_themes(page, live, state: str, theme: str) -> None:
    page.emulate_media(reduced_motion="reduce")
    pieces(live)
    beats(live)
    add_library(page, live)
    page.evaluate("(theme) => import('/static/js/state.js').then((s) => s.setTheme(theme))", theme)
    open_page(page)
    if state in ("found", "marking", "marked"):
        look(page)
        expect(cards(page)).to_have_count(2)
    if state in ("marking", "marked"):
        page.evaluate("location.hash = '#/tools/marks?artist=Composer%20A'")
        expect(page.locator(".mark-subject")).to_be_visible()
        page.get_by_label("Year", exact=True).fill("19")
        page.get_by_label("Year", exact=True).blur()
        expect(page.locator(".mark-problem")).to_be_visible()
    if state == "marked":
        api(page, "/tools/marks", "POST", {"kind": "artist", "artist": "Composer A", "field": "family", "value": "classical"})
        api(page, "/tools/marks", "POST", {"kind": "artist", "artist": "Composer A", "field": "year", "value": "none"})
        page.evaluate("location.hash = '#/tools'")
        open_page(page)
        expect(marks(page)).to_have_count(2)
    settled(page)

    assert violations(page) == []
