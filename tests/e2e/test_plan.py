"""What to get next, in the browser: the list worked out from the plays, what the account data adds, setting an album aside, and taking the list away (on a desktop and on a phone)."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest
from playwright.sync_api import expect

from tests.e2e.conftest import PHONE, add_library, api, signed_in_page, wait_until
from tests.e2e.test_import import choose_zip, open_import
from tests.test_web_plan import LIBRARY

expect.set_options(timeout=10_000)


def history(live, *albums: tuple[str, str, str, int]) -> None:
    """Plays written into the history: (artist, album, song, how many times)."""
    with live.ctx.db() as conn:
        for artist, album, title, n in albums:
            conn.executemany(
                "INSERT INTO play_history (track_id, source, played_at_epoch, ms_played, raw_artist_name, raw_track_name, raw_album_name) VALUES (NULL, 'future_scrobble', ?, 200000, ?, ?, ?)",
                [(1_760_000_000 + i, artist, title, album) for i in range(n)],
            )
        conn.commit()


def open_tab(page) -> None:
    page.evaluate("location.hash = '#/discover'")
    expect(page.get_by_role("tab", name="What to get")).to_have_attribute("aria-selected", "true")


def titles(page) -> list[str]:
    return [t.strip() for t in page.locator(".plan-item h2").all_inner_texts()]


def list_is(page, expected: list[str]) -> None:
    """The list on the screen, once it has been drawn (it is asked for, so it arrives a moment after the tab does)."""
    wait_until(page, f"JSON.stringify([...document.querySelectorAll('.plan-item h2')].map((h) => h.textContent.trim())) === {json.dumps(json.dumps(expected, separators=(',', ':')))}", 10)


def test_discover_opens_on_what_to_get_and_asks_for_history_when_there_is_none(page, live):
    open_tab(page)
    expect(page.get_by_role("heading", name="Your listening history comes first")).to_be_visible()
    page.get_by_role("button", name="Import Spotify data").click()
    expect(page.get_by_role("heading", name="Import Spotify history", exact=True)).to_be_visible()


def test_the_albums_come_in_order_with_what_they_bring_in_and_where_to_look_them_up(page, live):
    history(live, ("Alpha", "One", "a1", 50), ("Alpha", "One", "a2", 30), ("Beta", "Two", "b1", 40))
    open_tab(page)
    list_is(page, ["Alpha - One", "Beta - Two"])
    first = page.locator(".plan-item").first
    expect(first).to_contain_text("80 plays")
    expect(first).to_contain_text("you have 0 of the 2 songs you play")
    expect(first).to_contain_text("adds 67% of your listening")
    expect(first).to_contain_text("a1 (50)")
    assert [a.inner_text().strip() for a in first.locator(".reco-links a").all()] == ["MusicBrainz", "Bandcamp", "YouTube"]
    expect(first.get_by_role("link", name="Bandcamp")).to_have_attribute("href", "https://bandcamp.com/search?q=Alpha+One")
    expect(page.locator(".stat", has_text="of what you play is in your library already").locator("strong")).to_have_text("0%")
    expect(page.locator(".plan-curve-row", has_text="Top 2")).to_contain_text("100%")


def test_songs_that_are_in_the_library_are_not_wanted_again(page, live):
    add_library(page, live)  # (the test library: Aurora Vale's Northern Lights has Glacier, Polar Night and Drift)
    history(live, ("Aurora Vale", "Northern Lights", "Glacier", 40), ("Gamma", "Three", "g1", 10))
    open_tab(page)
    list_is(page, ["Gamma - Three"])
    expect(page.locator(".stat", has_text="of what you play is in your library already").locator("strong")).to_have_text("80%")


def test_the_order_and_the_period_can_be_chosen(page, live):
    history(live, ("Pia", "P1", "p1", 100), ("Pia", "P2", "p2", 90), ("Quinn", "Q1", "q1", 60))
    open_tab(page)
    list_is(page, ["Pia - P1", "Quinn - Q1", "Pia - P2"])  # (broad: a second album by one artist counts for half)
    page.get_by_role("button", name="Most played").click()
    list_is(page, ["Pia - P1", "Pia - P2", "Quinn - Q1"])
    page.get_by_role("button", name="Last year").click()
    expect(page.get_by_role("heading", name="Nothing to get")).to_be_visible()  # (the plays are from 2025: more than a year before the test's clock)


def test_an_album_can_be_set_aside_and_brought_back(page, live):
    history(live, ("Alpha", "One", "a1", 50), ("Beta", "Two", "b1", 40))
    open_tab(page)
    page.locator(".plan-item", has_text="Alpha - One").get_by_role("button", name="I have this").click()
    expect(page.get_by_text("One is left out: you have it.")).to_be_visible()
    expect(page.locator(".plan-item")).to_have_count(1)
    page.get_by_role("button", name="Set aside (1)").click()
    expect(page.locator(".batch-row")).to_contain_text("Alpha - One")
    expect(page.locator(".batch-row")).to_contain_text("I have this")
    page.get_by_role("button", name="Bring back").click()
    expect(page.locator(".plan-item")).to_have_count(2)
    assert api(page, "/plan/hidden")["items"] == []


def test_the_list_is_taken_away_as_text_and_as_a_spreadsheet(page, live):
    history(live, ("Alpha", "One", "a1", 50))
    page.context.grant_permissions(["clipboard-read", "clipboard-write"])
    open_tab(page)
    page.get_by_role("button", name="Copy the list").click()
    expect(page.get_by_text("Copied. Paste it into a message to share the list.")).to_be_visible()
    text = page.evaluate("navigator.clipboard.readText()")
    assert text.startswith("# What to get next") and "| 1 | Alpha | One | 50 |" in text
    spreadsheet = page.get_by_role("link", name="Spreadsheet")
    expect(spreadsheet).to_have_attribute("href", "/api/plan/export?format=csv&mode=broad&period=all&limit=200".replace("/api", page.evaluate("location.origin") + "/api"))
    with page.expect_download() as download:
        spreadsheet.click()
    assert download.value.suggested_filename == "what-to-get-next.csv"
    assert Path(download.value.path()).read_text(encoding="utf-8-sig").splitlines()[1].startswith("1,Alpha,One,50")


def test_what_was_saved_on_spotify_comes_in_with_the_account_data_and_counts_for_more(page, live, tmp_path):
    history(live, ("Artist C", "Other Album", "other", 5))
    path = tmp_path / "account.zip"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("Spotify Account Data/YourLibrary.json", json.dumps(LIBRARY))
    open_import(page)
    choose_zip(page, path)
    expect(page.locator(".stat", has_text="you saved").locator("strong")).to_have_text("1")
    expect(page.locator(".stat", has_text="you liked").locator("strong")).to_have_text("2")
    expect(page.locator(".stat", has_text="you follow").locator("strong")).to_have_text("2")
    page.get_by_role("button", name="Add what I saved on Spotify").click()
    expect(page.locator(".callout", has_text="Kept 1 saved album, 2 liked songs and 2 followed artists")).to_be_visible()
    page.get_by_role("link", name="what to get next").click()
    expect(page.get_by_role("tab", name="What to get")).to_have_attribute("aria-selected", "true")
    expect(page.locator(".plan-item", has_text="Artist C - Album C")).to_contain_text("Saved on Spotify")
    expect(page.locator(".plan-item", has_text="Artist A - Album A")).to_contain_text("1 liked song")
    expect(page.locator(".plan-item", has_text="Artist A - Album A")).to_contain_text("You follow Artist A")
    expect(page.locator(".radar-foot")).to_contain_text("From Spotify: 1 saved album, 2 liked songs, 2 followed artists")
    page.get_by_role("button", name="Forget", exact=True).click()
    page.locator(".modal").get_by_role("button", name="Forget it").click()
    expect(page.locator(".plan-item", has_text="Saved on Spotify")).to_have_count(0)


@pytest.fixture
def phone(browser, live):
    pages = signed_in_page(browser, live, device=PHONE)
    page = next(pages)
    yield page
    next(pages, None)


def test_on_a_phone_each_album_fits_the_screen_with_its_buttons(phone, live):
    history(live, ("An Artist With A Rather Long Name Indeed", "An Album With A Title That Goes On And On", "a very long song title that keeps going", 50), ("Beta", "Two", "b1", 40))
    open_tab(phone)
    expect(phone.locator(".plan-item")).to_have_count(2)
    assert phone.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth"), "nothing sticks out sideways"
    item = phone.locator(".plan-item").first
    for name in ("I have this", "Not interested"):
        button = item.get_by_role("button", name=name)
        expect(button).to_be_visible()
        box = button.bounding_box()
        assert box["x"] >= 0 and box["x"] + box["width"] <= phone.viewport_size["width"], name


# ------------------------------------------------------------------------------------------- accessibility (the tour of every screen has no list in it: its history has nothing that is not in the library and named by album)


@pytest.mark.parametrize("theme", ["dark", "light"])
def test_the_list_and_what_goes_with_it_pass_the_accessibility_checks_in_both_themes(page, live, tmp_path, theme):
    a11y = pytest.importorskip("tests.e2e.test_accessibility")
    history(live, ("Alpha", "One", "a1", 50), ("Alpha", "One", "a2", 30), ("Beta", "Two", "b1", 40), ("Gamma", "Three (Deluxe)", "g1", 12))
    page.emulate_media(reduced_motion="reduce", color_scheme=theme)
    page.evaluate("(theme) => import('/static/js/state.js').then((s) => s.setTheme(theme))", theme)
    open_tab(page)
    list_is(page, ["Alpha - One", "Beta - Two", "Gamma - Three (Deluxe)"])
    a11y.settled(page)
    assert a11y.violations(page) == [], "the list"

    page.locator(".plan-item", has_text="Beta - Two").get_by_role("button", name="Not interested").click()
    page.get_by_role("button", name="Set aside (1)").click()
    expect(page.locator(".batch-row")).to_have_count(1)
    page.locator(".plan-how summary").click()
    a11y.settled(page)
    assert a11y.violations(page) == [], "the set-aside list and the explanation, open"

    path = tmp_path / "account.zip"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("Spotify Account Data/YourLibrary.json", json.dumps(LIBRARY))
    open_import(page)
    choose_zip(page, path)
    expect(page.locator(".stat", has_text="you saved")).to_be_visible()
    a11y.settled(page)
    assert a11y.violations(page) == [], "the import, with what an account data export holds"
