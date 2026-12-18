"""Fix everything in the browser: the card on the tools page, a look, the steps with what each would do, running the ticked ones, what each did and its undo, a stop, and what the page does at a phone's width."""

from __future__ import annotations

import re
import threading
from pathlib import Path

import mutagen
import pytest
from playwright.sync_api import expect

from musictoolkit.ingest import fixall, tagger
from musictoolkit.integrations import musicbrainz_client
from tests.conftest import make_track
from tests.e2e.conftest import add_library, wait_until
from tests.e2e.test_accessibility import settled, violations
from tests.e2e.test_fill_names import blanks
from tests.e2e.test_fix_albums import with_numbers, with_numbers_and_guests
from tests.test_web_enrich import RECORDINGS
from tests.test_web_years import Brain
from tests.test_web_realalbum import Brain as SongBrain

expect.set_options(timeout=15_000)

CONTACT = "me@example.com"
SONG_ALBUMS = "Albums of songs that have none, from MusicBrainz"
PEOPLE = ("Names from file names", "Missing tags from MusicBrainz", SONG_ALBUMS, "Albums and artists", "Years from MusicBrainz", "What each album holds")


def tags_of(path: Path) -> dict:
    tags = mutagen.File(path, easy=True).tags or {}
    return {key: tags[key][0] for key in tags.keys()}


def with_blanks(page, live) -> dict[str, Path]:
    files = blanks(live)
    add_library(page, live)
    return files


def with_epoch(page, live) -> dict[str, Path]:
    """The test library, and two albums of Alice In Chains: Dirt, whose three songs say 1970, and Facelift, whose songs say 1990 and one of them 1970."""
    files = {}
    for number, (title, album, year) in enumerate(
        [("Rooster", "Dirt", "1970"), ("Them Bones", "Dirt", "1970-01-01"), ("Would?", "Dirt", "1970"), ("Man in the Box", "Facelift", "1990"), ("Bleed the Freak", "Facelift", "1990"), ("I Can't Remember", "Facelift", "1970")],
        start=1,
    ):
        files[title] = make_track(live.library / "Alice In Chains" / album, f"{number:02d} - {title}.mp3", title=title, artist="Alice In Chains", albumartist="Alice In Chains", album=album, tracknumber=(number - 1) % 3 + 1, date=year)
    return files


@pytest.fixture
def brain(monkeypatch: pytest.MonkeyPatch) -> Brain:
    """MusicBrainz as the tests of the years know it, and as the lookup of the songs knows it."""
    fake = Brain()
    monkeypatch.setattr(musicbrainz_client, "Lookup", lambda: fake)
    monkeypatch.setattr(musicbrainz_client, "configure", lambda *args: fake.configured.append(args))
    monkeypatch.setattr(tagger.musicbrainz_client, "best_match", lambda artist, title: RECORDINGS.get(title))
    fake.releases_of = lambda group_id: []  # type: ignore[attr-defined]
    return fake


def open_page(page) -> None:
    page.evaluate("location.hash = '#/tools/fixall'")
    expect(page.get_by_role("heading", name="Fix everything", level=1)).to_be_visible()


def look(page) -> None:
    page.get_by_role("button", name="Look at the library").click()
    expect(page.locator(".fix-look")).to_be_visible()


def steps(page):
    return page.locator(".fix-card")


def step(page, title: str):
    return page.locator(".fix-card", has=page.locator(".fix-title strong", has_text=title))


def tick(page, title: str, on: bool = True) -> None:
    box = page.get_by_label(f"Run {title}")
    if box.is_checked() != on:
        box.click()


def choose(page, *titles: str) -> None:
    """Ticks these steps and no others."""
    for title in PEOPLE:
        tick(page, title, title in titles)


def run(page) -> None:
    page.locator(".fix-bar").get_by_role("button", name="Fix everything").click()
    page.locator(".modal").get_by_role("button", name="Fix everything").click()


def ran(page) -> None:
    """The run is over: the last run is on the page."""
    expect(page.locator(".job-banner")).to_have_count(0, timeout=60_000)
    expect(page.locator(".fixall-run")).to_be_visible()


def undo_of(page, title: str):
    return page.locator(".fixall-done", has=page.locator("strong", has_text=title)).get_by_role("button", name="Undo")


def done_lines(page) -> dict[str, str]:
    return {item.locator("strong").inner_text(): item.locator(".fixall-result").inner_text() for item in page.locator(".fixall-done").all()}


# ============================================================================================================================== the tools page


def test_the_tools_page_has_the_card_first_as_wide_as_the_page_and_it_opens_the_page(page, live) -> None:
    add_library(page, live)

    page.evaluate("location.hash = '#/tools'")
    first = page.locator(".tool-card").first

    expect(first.locator("h2")).to_have_text("Fix everything")
    expect(first).to_have_class(re.compile("tool-wide"))
    expect(first.locator(".tool-status")).to_have_text("")
    cards = page.locator(".tool-card").all()
    assert cards[0].bounding_box()["width"] > 1.5 * cards[1].bounding_box()["width"]
    first.click()
    expect(page.get_by_role("heading", name="Fix everything", level=1)).to_be_visible()


def test_before_a_look_the_page_has_a_button_and_no_step_and_says_which_tools_are_not_part_of_it(page, live) -> None:
    add_library(page, live)

    open_page(page)

    expect(page.get_by_role("button", name="Look at the library")).to_be_enabled()
    expect(steps(page)).to_have_count(0)
    expect(page.locator(".fixall-run")).to_have_count(0)
    hint = page.locator(".hint-card")
    expect(hint).to_contain_text("Organize files, Find duplicates, Convert songs and Files that cannot be played are not part of this")
    expect(hint.get_by_role("link")).to_have_text(["Organize files", "Find duplicates", "Convert songs", "Files that cannot be played"])
    hint.get_by_role("link", name="Find duplicates").click()
    expect(page.get_by_role("heading", name="Find duplicates", level=1)).to_be_visible()


# ============================================================================================================================== a look


def test_a_look_shows_each_step_with_what_it_would_do_and_ticks_the_ones_that_can_be_run_and_have_something_to_do(page, live) -> None:
    with_blanks(page, live)
    open_page(page)

    look(page)

    expect(page.locator(".fix-look")).to_have_text("19 songs looked at: 1 step has something to do. 2 steps need MusicBrainz, which asks for a contact address first (Settings).")
    expect(steps(page).locator(".fix-title strong")).to_have_text(list(PEOPLE))
    expect(step(page, "Names from file names").locator(".fixall-line")).to_have_text("7 songs in 3 folders get what their file names say. 3 folders of guesses are left to Fill in from file names.")
    expect(step(page, "Albums and artists").locator(".fixall-line")).to_have_text("Every album is whole.")
    expect(step(page, SONG_ALBUMS).locator(".fixall-line")).to_have_text("No song has lost its album.")
    expect(page.get_by_label("Run Names from file names")).to_be_checked()
    expect(page.get_by_label("Run Albums and artists")).not_to_be_checked()
    expect(page.locator(".fix-bar .fix-chosen")).to_have_text("1 step ticked")
    expect(page.locator(".fix-bar").get_by_role("button", name="Fix everything")).to_be_enabled()


def test_the_steps_that_ask_musicbrainz_cannot_be_ticked_without_the_contact_address_and_say_where_to_add_it(page, live) -> None:
    with_blanks(page, live)
    open_page(page)

    look(page)

    for title in ("Missing tags from MusicBrainz", "Years from MusicBrainz", "What each album holds"):
        one = step(page, title)
        expect(one.locator(".chip")).to_have_text("Asks MusicBrainz")
        expect(page.get_by_label(f"Run {title}")).to_be_disabled()
        expect(one.locator(".fix-head")).to_contain_text("MusicBrainz asks every app to send a contact email with its requests. Add yours in Settings first.")


def test_with_the_contact_address_the_steps_that_have_work_are_ticked_and_the_bar_says_how_long_they_take(page, live, brain) -> None:
    live.ctx.config.musicbrainz.contact = CONTACT
    with_blanks(page, live)
    open_page(page)

    look(page)

    expect(page.get_by_label("Run Missing tags from MusicBrainz")).to_be_checked()
    expect(page.get_by_label("Run What each album holds")).to_be_checked()
    expect(page.get_by_label("Run Years from MusicBrainz")).not_to_be_checked()  # (no album asks for a year)
    expect(step(page, "Missing tags from MusicBrainz").locator(".fix-head")).to_contain_text("About 1 minute")
    expect(page.locator(".fix-bar .fix-chosen")).to_have_text("3 steps ticked, about 2 minutes")


def test_a_look_can_be_asked_for_again_and_starts_with_its_own_ticks(page, live) -> None:
    with_blanks(page, live)
    open_page(page)
    look(page)
    tick(page, "Names from file names", False)
    expect(page.locator(".fix-bar .fix-chosen")).to_have_text("No step is ticked")
    expect(page.locator(".fix-bar").get_by_role("button", name="Fix everything")).to_be_disabled()

    page.get_by_role("button", name="Look again").click()

    expect(page.locator(".fix-bar .fix-chosen")).to_have_text("1 step ticked")
    expect(page.get_by_label("Run Names from file names")).to_be_checked()


def test_what_a_look_found_is_still_there_when_the_page_is_left_and_come_back_to(page, live) -> None:
    with_blanks(page, live)
    open_page(page)
    look(page)

    page.evaluate("location.hash = '#/tools'")
    expect(page.get_by_role("heading", name="Library tools", level=1)).to_be_visible()
    open_page(page)

    expect(page.locator(".fix-look")).to_have_text("19 songs looked at: 1 step has something to do. 2 steps need MusicBrainz, which asks for a contact address first (Settings).")
    expect(steps(page)).to_have_count(6)


def test_nothing_is_written_by_a_look(page, live) -> None:
    files = with_blanks(page, live)
    before = {name: tags_of(path) for name, path in files.items()}
    open_page(page)

    look(page)

    assert {name: tags_of(path) for name, path in files.items()} == before
    expect(page.locator(".fixall-run")).to_have_count(0)


# ============================================================================================================================== running


def test_the_ticked_steps_are_run_after_a_question_and_the_page_says_what_each_did(page, live) -> None:
    files = with_blanks(page, live)
    open_page(page)
    look(page)

    page.locator(".fix-bar").get_by_role("button", name="Fix everything").click()
    modal = page.locator(".modal")
    expect(modal).to_contain_text("Names from file names, one after the other.")
    assert tags_of(files["In the Flesh"]) == {}  # (nothing is written until the question is answered)
    modal.get_by_role("button", name="Fix everything").click()
    ran(page)

    assert tags_of(files["In the Flesh"]) == {"album": "The Wall", "title": "In the Flesh", "tracknumber": "1"}
    assert tags_of(files["Aurora Vale - Tune 9"]) == {"album": "Mix", "title": "Tune 9", "artist": "Aurora Vale"}
    assert done_lines(page) == {"Names from file names": "7 songs filled in from their file names. 3 folders of guesses are left to Fill in from file names."}
    expect(page.locator(".fixall-done .chip")).to_have_text("Done")
    expect(page.locator(".section-title")).to_contain_text("The last run")
    expect(steps(page)).to_have_count(0)  # (the look was used up: what is left is another look)
    expect(page.get_by_role("button", name="Look at the library")).to_be_visible()


def test_the_albums_step_says_how_many_songs_have_a_title_that_starts_with_their_number_and_leaves_them_to_fix_albums(page, live) -> None:
    with_numbers(page, live)
    open_page(page)

    look(page)

    expect(step(page, "Albums and artists").locator(".fixall-line")).to_have_text("Every album is whole. 3 songs have a title that starts with their own number, left to Fix albums.")
    expect(page.get_by_label("Run Albums and artists")).not_to_be_checked()  # (no album is joined: the step has nothing to write)
    expect(step(page, "Albums and artists").locator(".fixall-help, .subtle").first).to_contain_text("the titles that start with the number of the song")


def test_the_albums_step_writes_the_join_of_an_album_and_not_its_numbered_titles(page, live) -> None:
    files = with_numbers_and_guests(page, live)
    open_page(page)
    look(page)
    expect(step(page, "Albums and artists").locator(".fixall-line")).to_contain_text("2 songs have a title that starts with their own number, left to Fix albums.")
    choose(page, "Albums and artists")

    run(page)
    ran(page)

    heard = tags_of(files["02 - Heard 'Em Say"])
    assert (heard["albumartist"], heard["title"]) == ("Kanye West", "02 - Heard 'Em Say")  # (the song is joined to its album: its title is not written)
    assert tags_of(files["01 - Wake Up Mr. West"])["title"] == "01 - Wake Up Mr. West"
    assert done_lines(page) == {"Albums and artists": "1 album in pieces: 2 songs written to."}


def test_a_question_that_is_not_answered_yes_writes_nothing(page, live) -> None:
    files = with_blanks(page, live)
    open_page(page)
    look(page)

    page.locator(".fix-bar").get_by_role("button", name="Fix everything").click()
    page.locator(".modal").get_by_role("button", name="Cancel").click()

    expect(page.locator(".modal")).to_have_count(0)
    assert tags_of(files["In the Flesh"]) == {}
    expect(page.locator(".fixall-run")).to_have_count(0)


def test_a_step_that_was_not_ticked_is_not_run(page, live) -> None:
    files = with_blanks(page, live)
    live.ctx.config.musicbrainz.contact = CONTACT
    open_page(page)
    look(page)
    tick(page, "Names from file names", False)

    expect(page.locator(".fix-bar").get_by_role("button", name="Fix everything")).to_be_enabled()
    tick(page, "Missing tags from MusicBrainz", False)
    tick(page, "What each album holds", False)
    expect(page.locator(".fix-bar").get_by_role("button", name="Fix everything")).to_be_disabled()
    tick(page, "Albums and artists")
    expect(page.locator(".fix-bar .fix-chosen")).to_have_text("1 step ticked")
    run(page)
    ran(page)

    assert list(done_lines(page)) == ["Albums and artists"] and tags_of(files["In the Flesh"]) == {}


def test_what_a_step_wrote_is_taken_back_with_its_undo_and_the_undo_goes_away(page, live) -> None:
    files = with_blanks(page, live)
    open_page(page)
    look(page)
    run(page)
    ran(page)
    undo = undo_of(page, "Names from file names")
    expect(undo).to_be_visible()

    undo.click()

    expect(page.locator(".toast", has_text="Undone: 7 songs restored")).to_be_visible()
    expect(undo_of(page, "Names from file names")).to_have_count(0)
    assert tags_of(files["In the Flesh"]) == {} and tags_of(files["Track 01"]) == {}
    expect(page.locator(".fixall-done .chip")).to_have_text("Done")  # (the step is still told as done: it was)


def test_a_step_that_wrote_in_two_batches_is_taken_back_with_one_tap_and_the_last_batch_first(page, live) -> None:
    from musictoolkit.ingest import fixall, tagedit

    files = with_blanks(page, live)
    path = files["In the Flesh"]
    with live.ctx.db() as conn:
        song = conn.execute("SELECT id FROM tracks WHERE file_path = ?", (str(path),)).fetchone()["id"]
        first = tagedit.edit_tracks(conn, [song], {"title": "First"}).batch_id
        second = tagedit.edit_tracks(conn, [song], {"title": "Second"}).batch_id
        run = {**fixall.started(["names"]), "finished_at": "2026-12-04T01:00:00+00:00", "steps": [fixall.step_result("names", "done", songs=1, batches=[first, second], detail={"edited": 1})]}
        fixall.remember(conn, run)
    assert tags_of(path)["title"] == "Second"
    open_page(page)

    undo_of(page, "Names from file names").click()

    expect(undo_of(page, "Names from file names")).to_have_count(0)  # (both batches are taken back: nothing is left to undo)
    assert "title" not in tags_of(path)  # (the last first: the song has no title, as it had none before the first batch)


def test_the_last_run_is_still_there_with_its_undo_when_the_page_is_left_and_come_back_to(page, live) -> None:
    with_blanks(page, live)
    open_page(page)
    look(page)
    run(page)
    ran(page)

    page.evaluate("location.hash = '#/tools'")
    expect(page.locator(".tool-card").first.locator(".tool-status")).to_contain_text("Last run")
    open_page(page)

    expect(page.locator(".fixall-run")).to_be_visible()
    expect(undo_of(page, "Names from file names")).to_be_visible()


def test_while_it_runs_the_page_shows_the_job_and_the_buttons_wait(page, live) -> None:
    with_blanks(page, live)
    gate = threading.Event()
    open_page(page)
    look(page)
    live.ctx.jobs.submit("tags", "Saving tags for 1 song", lambda handle: gate.wait(timeout=60))

    expect(page.locator(".job-banner")).to_have_count(0)  # (a job of another tool: it is not this one)
    expect(page.get_by_role("button", name="Look again")).to_be_disabled()
    expect(page.locator(".fix-bar").get_by_role("button", name="Fix everything")).to_be_disabled()
    gate.set()
    expect(page.get_by_role("button", name="Look again")).to_be_enabled()


def with_everything(page, live) -> dict[str, Path]:
    """The test library, with songs that have no tags, and the two albums of Alice In Chains whose years are wrong; and MusicBrainz can be asked."""
    files = {**blanks(live), **with_epoch(page, live)}
    add_library(page, live)
    live.ctx.config.musicbrainz.contact = CONTACT
    return files


def test_with_the_contact_address_the_five_steps_that_are_ticked_run_and_each_says_what_it_did(page, live, brain) -> None:
    files = with_everything(page, live)
    open_page(page)
    look(page)
    expect(page.locator(".fix-bar .fix-chosen")).to_have_text("5 steps ticked, about 3 minutes")  # (every step has something to do and can be run: all are ticked but the suggestion, which has none)

    run(page)
    ran(page)

    lines = done_lines(page)
    assert list(lines) == [title for title in PEOPLE if title != SONG_ALBUMS]
    assert lines["Names from file names"].startswith("7 songs filled in from their file names.")
    assert lines["Albums and artists"] == "1 album year: 1 song written to."
    assert lines["Years from MusicBrainz"] == "MusicBrainz was asked about 1 album: 1 gave a year. 3 songs given a year."
    assert lines["What each album holds"].startswith("MusicBrainz was asked about ")
    expect(page.locator(".fixall-done .chip")).to_have_text(["Done"] * 5)
    assert tags_of(files["Rooster"])["date"] == "1992" and tags_of(files["I Can't Remember"])["date"] == "1990"
    assert len(brain.configured) >= 3
    expect(page.locator(".toast", has_text="Done: 5 steps.")).to_be_visible()
    expect(page.get_by_role("button", name="Undo")).to_have_count(3)  # (the steps that wrote: no song of the library was one that MusicBrainz knew, and what each album holds writes nothing to the songs)


def test_a_step_can_be_undone_without_the_others(page, live, brain) -> None:
    files = with_everything(page, live)
    open_page(page)
    look(page)
    choose(page, "Albums and artists", "Years from MusicBrainz")
    run(page)
    ran(page)
    assert tags_of(files["Rooster"])["date"] == "1992" and tags_of(files["I Can't Remember"])["date"] == "1990"

    undo_of(page, "Years from MusicBrainz").click()

    expect(page.locator(".toast", has_text="Undone: 3 songs restored")).to_be_visible()
    expect(undo_of(page, "Years from MusicBrainz")).to_have_count(0)
    expect(undo_of(page, "Albums and artists")).to_be_visible()
    assert tags_of(files["Rooster"])["date"] == "1970" and tags_of(files["I Can't Remember"])["date"] == "1990"


def test_a_run_can_be_stopped_and_what_was_written_before_stays_and_can_be_undone(page, live, brain) -> None:
    files = with_everything(page, live)
    open_page(page)
    look(page)
    choose(page, "Names from file names", "Years from MusicBrainz")
    brain.gate = threading.Event()

    run(page)
    banner = page.locator(".job-banner")
    expect(banner).to_contain_text("Fixing the library (2 steps)")
    expect(banner).to_contain_text("Step 2 of 2: Years from MusicBrainz")
    banner.get_by_role("button", name="Cancel").click()
    brain.gate.set()
    ran(page)

    assert list(done_lines(page)) == ["Names from file names", "Years from MusicBrainz"]
    expect(page.locator(".fixall-done .chip")).to_have_text(["Done", "Stopped"])
    expect(page.locator(".section-title")).to_contain_text("The last run was stopped")
    expect(page.locator(".toast", has_text="Stopped. 1 step done before that; what was written stays written.")).to_be_visible()
    assert tags_of(files["In the Flesh"])["title"] == "In the Flesh" and tags_of(files["Rooster"])["date"] == "1970"
    expect(undo_of(page, "Names from file names")).to_be_visible()


def test_a_page_opened_in_the_middle_of_a_run_titles_what_is_done_so_far_and_not_as_a_run_that_did_not_finish(page, live, brain) -> None:
    with_everything(page, live)
    open_page(page)
    look(page)
    choose(page, "Names from file names", "Years from MusicBrainz")
    brain.gate = threading.Event()

    run(page)
    expect(page.locator(".job-banner")).to_contain_text("Step 2 of 2: Years from MusicBrainz")
    page.evaluate("location.hash = '#/tools'")
    open_page(page)  # (the run is kept after each of its steps: the first is there, the second is being asked about)

    expect(page.locator(".section-title")).to_have_text("This run, so far")
    assert list(done_lines(page)) == ["Names from file names"]
    brain.gate.set()
    ran(page)

    expect(page.locator(".section-title")).to_contain_text("The last run")
    expect(page.locator(".section-title")).not_to_contain_text("so far")
    assert list(done_lines(page)) == ["Names from file names", "Years from MusicBrainz"]


def test_a_run_that_the_program_was_closed_in_the_middle_of_says_it_did_not_finish_whatever_other_job_is_going(page, live) -> None:
    with_blanks(page, live)
    with live.ctx.db() as conn:  # (what is kept of a run whose second step was never done: its first step, and no end)
        left = fixall.started(["names", "albums"])
        left["steps"].append(fixall.step_result("names", "done", detail={"edited": 0}))
        fixall.remember(conn, left)
    open_page(page)
    expect(page.locator(".section-title")).to_have_text("The last run did not finish")

    gate = threading.Event()
    live.ctx.jobs.submit("tags", "Saving tags for 1 song", lambda handle: gate.wait(timeout=60))
    try:
        expect(page.get_by_role("button", name="Look at the library")).to_be_disabled()  # (the page has seen the job of the other tool)
        expect(page.locator(".section-title")).to_have_text("The last run did not finish")
    finally:
        gate.set()


def test_a_step_that_cannot_ask_musicbrainz_says_so_and_the_others_are_still_done(page, live, brain) -> None:
    files = with_everything(page, live)
    brain.fail = TimeoutError("slow")
    open_page(page)
    look(page)
    choose(page, "Albums and artists", "Years from MusicBrainz")

    run(page)
    ran(page)

    lines = done_lines(page)
    assert lines["Albums and artists"] == "1 album year: 1 song written to."
    assert lines["Years from MusicBrainz"] == "No album needed MusicBrainz. MusicBrainz did not answer for 1 album."
    expect(page.locator(".fixall-done .chip")).to_have_text(["Done", "Done, with a problem"])
    expect(page.locator(".toast", has_text="2 steps run, 1 with a problem.")).to_be_visible()
    assert tags_of(files["Rooster"])["date"] == "1970" and tags_of(files["I Can't Remember"])["date"] == "1990"


# ============================================================================================================================== on a phone


def test_on_a_phone_the_steps_and_the_bar_fit_the_screen_and_the_bar_is_one_row(phone, live) -> None:
    with_blanks(phone, live)
    open_page(phone)
    look(phone)

    assert phone.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    for box in steps(phone).all():
        edge = box.bounding_box()
        assert edge is not None and edge["x"] >= 0 and edge["x"] + edge["width"] <= 391
    bar = phone.locator(".fix-bar")
    assert bar.bounding_box()["height"] < 80
    expect(bar.get_by_role("button")).to_have_text(["Fix everything"])


def test_on_a_phone_the_bar_is_one_row_when_every_step_is_ticked_and_the_button_is_on_the_screen(phone, live, brain) -> None:
    with_everything(phone, live)
    open_page(phone)
    look(phone)
    expect(phone.locator(".fix-bar .fix-chosen")).to_have_text("5 steps ticked, about 3 minutes")

    bar = phone.locator(".fix-bar")
    button = bar.get_by_role("button", name="Fix everything").bounding_box()

    assert bar.bounding_box()["height"] < 80 and button is not None and button["x"] + button["width"] <= 391 and button["x"] >= 0
    assert phone.evaluate("getComputedStyle(document.querySelector('.fix-bar')).position") == "sticky"


def test_on_a_phone_the_last_run_fits_the_screen_with_its_undo(phone, live) -> None:
    with_blanks(phone, live)
    open_page(phone)
    look(phone)
    run(phone)
    ran(phone)

    assert phone.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    edge = phone.locator(".fixall-done").first.bounding_box()
    assert edge is not None and edge["x"] >= 0 and edge["x"] + edge["width"] <= 391
    expect(undo_of(phone, "Names from file names")).to_be_visible()


def test_the_card_on_the_tools_page_is_one_column_wide_on_a_phone(phone, live) -> None:
    add_library(phone, live)

    phone.evaluate("location.hash = '#/tools'")
    first = phone.locator(".tool-card").first

    expect(first.locator("h2")).to_have_text("Fix everything")
    second = phone.locator(".tool-card").nth(1).bounding_box()
    assert first.bounding_box()["width"] == second["width"] and first.bounding_box()["y"] < second["y"]


@pytest.mark.parametrize("theme", ["dark", "light"])
@pytest.mark.parametrize("state", ["before", "looked", "running", "done"])
def test_every_state_of_the_page_passes_axe_in_both_themes(page, live, state: str, theme: str) -> None:
    page.emulate_media(reduced_motion="reduce")
    with_blanks(page, live)
    page.evaluate("(theme) => import('/static/js/state.js').then((s) => s.setTheme(theme))", theme)
    open_page(page)
    if state != "before":
        look(page)
    if state == "done":
        run(page)
        ran(page)
    gate = threading.Event()
    if state == "running":
        live.ctx.jobs.submit("fixall", "Fixing the library (1 step)", lambda handle: gate.wait(timeout=60))
        expect(page.locator(".job-banner")).to_be_visible()
    try:
        if state != "running":
            settled(page)
        assert violations(page) == []
    finally:
        gate.set()


# ============================================================================================================================== the albums of songs that have none


@pytest.fixture
def songs_brain(monkeypatch: pytest.MonkeyPatch) -> SongBrain:
    """MusicBrainz as far as the album of a song goes (the tests of the web routes have it): it knows two of the three songs."""
    fake = SongBrain()
    monkeypatch.setattr(musicbrainz_client, "Lookup", lambda: fake)
    monkeypatch.setattr(musicbrainz_client, "configure", lambda *args: fake.configured.append(args))
    return fake


def with_singles(page, live) -> dict[str, Path]:
    """The test library's songs that have lost their album: a single that is its own title, a song with no album at all and a song that MusicBrainz knows nothing of."""
    files = {
        "Gold Digger": make_track(live.library / "Singles", "Gold Digger.mp3", title="Gold Digger", artist="Kanye West", album="Gold Digger", tracknumber=1),
        "Jesus Walks": make_track(live.library / "Singles", "Jesus Walks.mp3", title="Jesus Walks", artist="Kanye West"),
        "Obscure Song": make_track(live.library / "Singles", "Obscure Song.mp3", title="Obscure Song", artist="Nobody Special", album="Obscure Song", tracknumber=1),
    }
    add_library(page, live)
    return files


def test_the_step_that_names_the_albums_of_songs_says_what_it_would_do_is_a_suggestion_and_starts_unticked(page, live, songs_brain) -> None:
    live.ctx.config.musicbrainz.contact = CONTACT
    with_singles(page, live)
    open_page(page)

    look(page)

    one = step(page, SONG_ALBUMS)
    expect(one.locator(".chip")).to_have_text(["Asks MusicBrainz", "A suggestion"])
    expect(one.locator(".fixall-line")).to_have_text(
        "MusicBrainz is asked which album each of 3 songs that have lost their album was first released on. Each song is given that album, its number on it and the year it came out."
    )
    expect(one.locator(".fixall-help")).to_contain_text("starts unticked")
    expect(one.locator(".fix-head")).to_contain_text("About 1 minute")
    expect(page.get_by_label(f"Run {SONG_ALBUMS}")).to_be_enabled()
    expect(page.get_by_label(f"Run {SONG_ALBUMS}")).not_to_be_checked()
    expect(page.locator(".fix-look")).to_contain_text("1 step is a suggestion and starts unticked: tick it if you want it run.")
    assert songs_brain.asked == []  # (a look asks nothing)


def test_without_the_contact_address_the_step_cannot_be_ticked_and_the_look_says_it_needs_musicbrainz(page, live, songs_brain) -> None:
    with_singles(page, live)
    open_page(page)

    look(page)

    expect(page.get_by_label(f"Run {SONG_ALBUMS}")).to_be_disabled()
    expect(step(page, SONG_ALBUMS).locator(".fix-head")).to_contain_text("MusicBrainz asks every app to send a contact email with its requests. Add yours in Settings first.")
    expect(page.locator(".fix-look")).to_contain_text("nothing can be done yet. 3 steps need MusicBrainz, which asks for a contact address first (Settings).")  # (the missing tags, this one and the tracklists)


def test_ticking_the_step_asks_the_songs_gives_each_the_album_and_it_is_taken_back_with_the_undo_of_the_step(page, live, songs_brain) -> None:
    live.ctx.config.musicbrainz.contact = CONTACT
    files = with_singles(page, live)
    before = {title: tags_of(path) for title, path in files.items()}
    open_page(page)
    look(page)

    choose(page, SONG_ALBUMS)
    expect(page.locator(".fix-bar .fix-chosen")).to_have_text("1 step ticked, about 1 minute")
    run(page)
    ran(page)

    assert done_lines(page) == {SONG_ALBUMS: "MusicBrainz was asked about 3 songs: it knows an album of 2. 2 songs given an album."}
    expect(page.locator(".fixall-done .chip")).to_have_text("Done")
    gold, walks = tags_of(files["Gold Digger"]), tags_of(files["Jesus Walks"])
    assert (gold["album"], gold["tracknumber"], gold["date"]) == ("Late Registration", "5", "2005")
    assert (walks["album"], walks["tracknumber"], walks["date"]) == ("The College Dropout", "4", "2004")
    assert tags_of(files["Obscure Song"]) == before["Obscure Song"]  # (what MusicBrainz knows nothing of is left as it was)
    undo_of(page, SONG_ALBUMS).click()
    expect(page.locator(".toast", has_text="Undone: 2 songs restored")).to_be_visible()
    assert {title: tags_of(path) for title, path in files.items()} == before


def test_the_step_tells_when_musicbrainz_stopped_answering_and_what_it_kept(page, live, songs_brain) -> None:
    live.ctx.config.musicbrainz.contact = CONTACT
    files = with_singles(page, live)
    songs_brain.fail = ConnectionError("no network")
    open_page(page)
    look(page)

    choose(page, SONG_ALBUMS)
    run(page)
    ran(page)

    expect(page.locator(".fixall-done .chip")).to_have_text("Done, with a problem")
    assert "MusicBrainz did not answer (ConnectionError); stopped after 0 songs of 3." in done_lines(page)[SONG_ALBUMS]
    assert tags_of(files["Gold Digger"])["album"] == "Gold Digger"


def test_ticking_the_step_adds_it_to_the_steps_that_are_ticked_and_the_others_can_be_unticked(page, live, songs_brain) -> None:
    live.ctx.config.musicbrainz.contact = CONTACT
    files = with_singles(page, live)
    open_page(page)
    look(page)
    expect(page.locator(".fix-bar .fix-chosen")).to_have_text("2 steps ticked, about 2 minutes")  # (the missing tags: the song with no album; and the tracklists: the albums that were not asked about)

    tick(page, SONG_ALBUMS)
    expect(page.locator(".fix-bar .fix-chosen")).to_have_text("3 steps ticked, about 3 minutes")
    tick(page, "Missing tags from MusicBrainz", False)
    tick(page, "What each album holds", False)
    expect(page.locator(".fix-bar .fix-chosen")).to_have_text("1 step ticked, about 1 minute")
    run(page)
    ran(page)

    assert list(done_lines(page)) == [SONG_ALBUMS] and tags_of(files["Jesus Walks"])["album"] == "The College Dropout"


@pytest.mark.parametrize("theme", ["dark", "light"])
def test_the_look_with_the_step_that_is_a_suggestion_passes_axe_in_both_themes(page, live, songs_brain, theme: str) -> None:
    page.emulate_media(reduced_motion="reduce")
    live.ctx.config.musicbrainz.contact = CONTACT
    with_singles(page, live)
    page.evaluate("(theme) => import('/static/js/state.js').then((s) => s.setTheme(theme))", theme)
    open_page(page)
    look(page)
    settled(page)

    assert violations(page) == []


def test_every_step_can_be_ticked_and_run_in_one_go_and_the_songs_are_named_before_the_albums_are_looked_at(page, live, brain) -> None:
    live.ctx.config.musicbrainz.contact = CONTACT
    brain.search_recordings = SongBrain().search_recordings  # type: ignore[attr-defined]  # (the one stand-in answers the years, the tracklists and the albums of songs)
    files = with_singles(page, live)
    open_page(page)
    look(page)

    choose(page, *PEOPLE)
    run(page)
    ran(page)

    assert list(done_lines(page)) == list(PEOPLE)
    expect(page.locator(".fixall-done .chip")).to_have_text(["Done"] * 6)
    assert tags_of(files["Gold Digger"])["album"] == "Late Registration" and tags_of(files["Jesus Walks"])["album"] == "The College Dropout"
    assert tags_of(files["Obscure Song"])["album"] == "Obscure Song"
    expect(page.locator(".toast", has_text="Done: 6 steps.")).to_be_visible()


# ============================================================================================================================== the albums cut into pieces: a suggestion


def test_a_look_suggests_the_albums_cut_into_pieces_and_each_artist_opens_in_mark_and_fix(page, live) -> None:
    from tests.e2e.test_marks import pieces

    pieces(live)
    add_library(page, live)
    open_page(page)
    look(page)

    card = page.locator(".pieces-card")
    expect(card.locator(".fix-title")).to_have_text("Albums cut into pieces")
    expect(card).to_contain_text("1 artist has albums cut into a piece for every part of a work: as one album for each work, that is 15 albums fewer.")
    expect(card.locator("input[type=checkbox]")).to_have_count(0)  # (a suggestion, not a step: there is nothing to tick)
    expect(card.locator(".pieces-list li > span")).to_have_text(["Composer A: 17 albums now, 2 albums as works"])
    expect(steps(page)).to_have_count(len(PEOPLE))  # (the steps are as they were)

    card.get_by_role("link", name="Look at Composer A in Mark and fix by hand").click()

    expect(page.get_by_role("heading", name="Mark and fix by hand", level=1)).to_be_visible()
    assert "artist=Composer%20A" in page.url


def test_a_library_with_nothing_cut_into_pieces_has_no_such_card(page, live) -> None:
    add_library(page, live)
    open_page(page)
    look(page)

    expect(steps(page)).to_have_count(len(PEOPLE))
    expect(page.locator(".pieces-card")).to_have_count(0)


@pytest.mark.parametrize("theme", ["dark", "light"])
def test_the_card_of_the_albums_cut_into_pieces_has_nothing_axe_finds_wrong(page, live, theme) -> None:
    from tests.e2e.test_marks import pieces

    pieces(live)
    add_library(page, live)
    page.evaluate(f"import('/static/js/state.js').then((s) => s.setTheme('{theme}'))")
    open_page(page)
    look(page)
    expect(page.locator(".pieces-card")).to_be_visible()
    settled(page)

    assert violations(page) == []
