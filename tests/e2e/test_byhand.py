"""One song at a time, by hand, in the browser: Remove from library (hidden, or to the trash) and Move to another album from a song's menu, and the songs dealt with by hand
on Mark and fix by hand, where a hidden song is shown again and a placed one let go."""

from __future__ import annotations

import mutagen
import pytest
from playwright.sync_api import expect

from tests.e2e.conftest import add_library, row
from tests.e2e.test_accessibility import settled, violations

expect.set_options(timeout=15_000)


def tags_of(path) -> dict:
    tags = mutagen.File(path, easy=True).tags or {}
    return {key: tags[key][0] for key in tags.keys()}


def song_file(live, name: str):
    return next(live.library.rglob(f"*{name}*.mp3"))


def menu(page, title: str, item: str) -> None:
    row(page, title).locator(".t1").click(button="right")
    page.get_by_role("menuitem", name=item).click()


STATE = "import('/static/js/state.js')"


def rev(page) -> int:
    return page.evaluate(f"{STATE}.then((s) => s.library.get().rev)")


def job_shown(page, kind: str) -> bool:
    """Whether the page knows of a job of this kind now, read once (the poll of the jobs would find it within four seconds anyway: what is checked is that it is shown at once)."""
    return page.evaluate(f"{STATE}.then((s) => s.jobs.get().items.some((j) => j.kind === '{kind}'))")


def open_by_hand(page) -> None:
    page.evaluate("location.hash = '#/tools/marks'")
    expect(page.get_by_role("heading", name="Mark and fix by hand", level=1)).to_be_visible()


def test_a_song_hidden_from_its_menu_leaves_the_library_and_comes_back_from_mark_and_fix(page, live) -> None:
    add_library(page, live)
    menu(page, "Wires", "Remove from library…")
    dialog = page.locator(".modal")
    expect(dialog.get_by_role("radio", name="Hide from the library")).to_be_checked()
    expect(dialog).to_contain_text("Its file stays where it is")

    before = rev(page)
    dialog.get_by_role("button", name="Hide", exact=True).click()

    expect(page.get_by_text("Hidden: 1 song.")).to_be_visible()
    assert rev(page) > before  # (the pages read the library again at once)
    expect(page.locator(".trow", has_text="Wires")).to_have_count(0)
    assert song_file(live, "Wires").is_file()
    open_by_hand(page)
    hidden = page.get_by_role("list", name="Hidden songs")
    expect(hidden).to_contain_text("Wires")
    hidden.get_by_role("button", name="Show Wires").click()
    expect(page.get_by_text("Shown again")).to_be_visible()
    expect(page.get_by_role("list", name="Hidden songs")).to_have_count(0)
    page.evaluate("location.hash = '#/songs'")
    expect(page.locator(".trow", has_text="Wires")).to_have_count(1)


def test_a_song_moved_to_the_trash_from_its_menu_is_gone_and_said_so(page, live, monkeypatch) -> None:
    gone = []
    monkeypatch.setattr("send2trash.send2trash", lambda path: (gone.append(path), __import__("os").remove(path)))
    add_library(page, live)
    menu(page, "Drift", "Remove from library…")
    dialog = page.locator(".modal")
    dialog.get_by_role("radio", name="Move to the trash").check()

    dialog.get_by_role("button", name="Move to the trash").click()
    expect(dialog).to_be_hidden()
    assert job_shown(page, "song-trash")

    expect(page.get_by_text("Moved 1 song to the trash.")).to_be_visible()
    expect(page.locator(".trow", has_text="Drift")).to_have_count(0)
    assert len(gone) == 1 and gone[0].endswith(".mp3")


def test_a_song_moved_to_another_album_has_it_in_its_file_can_be_undone_and_is_listed_as_placed(page, live) -> None:
    add_library(page, live)
    menu(page, "Glacier", "Move to another album…")
    dialog = page.locator(".modal")
    expect(dialog.get_by_label("Album", exact=True)).not_to_have_value("")
    dialog.get_by_label("Album", exact=True).fill("Northern Lights")
    dialog.get_by_role("button", name="Move", exact=True).click()
    expect(dialog).to_be_hidden()
    assert job_shown(page, "tags")

    expect(page.get_by_text("Moved 1 song to Northern Lights.")).to_be_visible()
    assert tags_of(song_file(live, "Glacier"))["album"] == "Northern Lights"
    open_by_hand(page)
    placed = page.get_by_role("list", name="Placed songs")
    expect(placed).to_contain_text("In Northern Lights")

    page.evaluate("location.hash = '#/songs'")
    menu(page, "Glacier", "Move to another album…")
    page.locator(".modal").get_by_label("Album", exact=True).fill("Southern Lights")
    page.locator(".modal").get_by_role("button", name="Move", exact=True).click()
    expect(page.get_by_text("Moved 1 song to Southern Lights.")).to_be_visible()
    page.locator(".toast", has_text="Southern Lights").get_by_role("button", name="Undo").click()
    expect(page.get_by_text("Undone: 1 song restored")).to_be_visible()
    assert tags_of(song_file(live, "Glacier"))["album"] == "Northern Lights"


def test_a_placed_song_can_be_let_go_so_the_fixes_may_change_it(page, live) -> None:
    add_library(page, live)
    menu(page, "Glacier", "Move to another album…")
    page.locator(".modal").get_by_label("Album", exact=True).fill("Northern Lights")
    page.locator(".modal").get_by_role("button", name="Move", exact=True).click()
    expect(page.get_by_text("Moved 1 song to Northern Lights.")).to_be_visible()
    open_by_hand(page)

    page.get_by_role("list", name="Placed songs").get_by_role("button", name="Let the fixes change Glacier").click()

    expect(page.get_by_text("The fixes may change it again")).to_be_visible()
    expect(page.get_by_role("list", name="Placed songs")).to_have_count(0)


def test_several_songs_are_removed_and_moved_together(page, live) -> None:
    add_library(page, live)
    row(page, "Glacier").locator(".t1").click()
    row(page, "Polar Night").locator(".t1").click(modifiers=["Control"])
    row(page, "Polar Night").locator(".t1").click(button="right")
    page.get_by_role("menuitem", name="Move to another album…").click()
    expect(page.locator(".modal")).to_contain_text("Move 2 songs to another album")
    page.locator(".modal").get_by_label("Album", exact=True).fill("Pair")
    page.locator(".modal").get_by_role("button", name="Move", exact=True).click()

    expect(page.get_by_text("Moved 2 songs to Pair.")).to_be_visible()
    assert tags_of(song_file(live, "Glacier"))["album"] == tags_of(song_file(live, "Polar Night"))["album"] == "Pair"


@pytest.mark.parametrize("theme", ["dark", "light"])
def test_the_dialogs_and_the_lists_have_nothing_axe_finds_wrong(page, live, theme) -> None:
    add_library(page, live)
    page.evaluate(f"import('/static/js/state.js').then((s) => s.setTheme('{theme}'))")
    menu(page, "Wires", "Remove from library…")
    settled(page)
    assert violations(page) == [], "remove"
    page.locator(".modal").get_by_role("button", name="Hide", exact=True).click()
    expect(page.get_by_text("Hidden: 1 song.")).to_be_visible()
    menu(page, "Glacier", "Move to another album…")
    settled(page)
    assert violations(page) == [], "move"
    page.locator(".modal").get_by_role("button", name="Move", exact=True).click()
    open_by_hand(page)
    expect(page.get_by_role("list", name="Hidden songs")).to_be_visible()
    settled(page)
    assert violations(page) == [], "mark and fix"
