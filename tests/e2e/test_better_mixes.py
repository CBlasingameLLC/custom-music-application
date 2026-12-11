"""Better mixes in the browser: the shelf and the page of the other mixes, a mix of one kind of music that says what it is made of, the tool that asks MusicBrainz, and its card on the tools page."""

from __future__ import annotations

import re
import threading

import pytest
from playwright.sync_api import expect

from musictoolkit.integrations import musicbrainz_client
from tests.conftest import make_track
from tests.e2e.conftest import add_library, api
from tests.e2e.test_accessibility import settled, violations
from tests.test_web_bettermixes import Brain

expect.set_options(timeout=15_000)

KINDS = ("Jazz", "Reggae", "Gospel", "Blues", "Soul", "Classical")  # six kinds of music, twelve songs of each, in five decades (the first and the last are in the same one; no year is 1970, which says nothing)


@pytest.fixture
def brain(monkeypatch: pytest.MonkeyPatch) -> Brain:
    fake = Brain()
    monkeypatch.setattr(musicbrainz_client, "Lookup", lambda: fake)
    monkeypatch.setattr(musicbrainz_client, "configure", lambda *args: None)
    return fake


def beats(live) -> None:
    """Twelve songs by an artist that has no genre (and a year each)."""
    for number in range(12):
        make_track(live.library / "Beats", f"{number}.mp3", title=f"Beat {number}", artist="Beat Maker", album="Beats", date="1999", tracknumber=number + 1)


def with_kinds(page, live, *, and_beats: bool = False) -> None:
    if and_beats:
        beats(live)
    for index, kind in enumerate(KINDS):
        for number in range(12):
            make_track(
                live.library / "Kinds" / kind, f"{number}.mp3", title=f"{kind} {number}", artist=f"{kind} Band {number % 4}", album=f"{kind} Album", genre=kind,
                date=str(1963 + 10 * (index % 5) + number % 7), tracknumber=number + 1,
            )
    add_library(page, live)


def with_beats(page, live, *, contact: str = "me@example.com") -> None:
    """Twelve songs by an artist that has no genre (and a year each), on top of the nine of the test library."""
    beats(live)
    add_library(page, live)
    live.ctx.config.musicbrainz.contact = contact


def open_page(page) -> None:
    page.evaluate("location.hash = '#/tools/mixes'")
    expect(page.get_by_role("heading", name="Better mixes", level=1)).to_be_visible()


def other_mixes(page):
    """The cards under "More mixes"."""
    return page.locator("h2.section-title", has_text="More mixes").locator("~ .grid .mix-card")


# ============================================================================================================================== the page of the mixes


def test_the_page_of_the_mixes_has_the_shelf_of_today_and_the_other_mixes_below_it(page, live) -> None:
    with_kinds(page, live)

    page.evaluate("location.hash = '#/mixes'")

    expect(page.get_by_role("heading", name="More mixes", level=2)).to_be_visible()
    answer = api(page, "/mixes")
    kinds = [m for m in answer["items"] if m["id"].startswith("family-")]
    decades = [m for m in answer["items"] if m["id"].startswith("decade-")]
    assert len(kinds) == 4 and len(decades) == 3, "four kinds of music and three decades a day"
    assert len(answer["more"]) == (len(KINDS) - 4) + (5 - 3) and not {m["id"] for m in answer["items"]} & {m["id"] for m in answer["more"]}
    expect(page.locator(".grid .mix-card")).to_have_count(len(answer["items"]) + len(answer["more"]))
    expect(other_mixes(page)).to_have_count(len(answer["more"]))
    first = answer["more"][0]
    other_mixes(page).first.click()
    expect(page.get_by_role("heading", name=first["title"], exact=True)).to_be_visible()


def test_without_other_mixes_the_page_has_no_section_for_them(page, live) -> None:
    add_library(page, live)

    page.evaluate("location.hash = '#/mixes'")

    expect(page.locator(".grid .mix-card").first).to_be_visible()
    expect(page.get_by_role("heading", name="More mixes")).to_have_count(0)
    assert api(page, "/mixes")["more"] == []


def test_home_shows_only_the_shelf_of_today(page, live) -> None:
    with_kinds(page, live)

    page.evaluate("location.hash = '#/'")
    expect(page.get_by_role("heading", name="Made for you")).to_be_visible()

    answer = api(page, "/mixes")
    for mix in answer["items"]:
        expect(page.locator(".shelf .mix-card .card-title", has_text=mix["title"])).to_be_visible()
    for mix in answer["more"]:
        expect(page.locator(".shelf .mix-card .card-title", has_text=mix["title"])).to_have_count(0)


def test_a_mix_of_a_kind_of_music_holds_only_that_kind_and_says_what_it_is_made_of(page, live) -> None:
    with_kinds(page, live)

    page.evaluate("location.hash = '#/mix/family-jazz'")

    expect(page.get_by_role("heading", name="Jazz Mix", exact=True)).to_be_visible()
    expect(page.locator(".mix-why")).to_have_text("12 songs of your library are jazz: 12 are tagged that way. A song that is not known to be of this kind is not in it.")
    expect(page.locator(".trow:not(.skeleton)")).to_have_count(12)
    titles = [t["title"] for t in api(page, "/mixes/family-jazz?size=200")["tracks"]]
    assert sorted(titles) == sorted(f"Jazz {n}" for n in range(12))


def test_a_mix_of_a_decade_holds_only_the_songs_of_that_decade(page, live) -> None:
    with_kinds(page, live)

    page.evaluate("location.hash = '#/mix/decade-1970'")

    expect(page.get_by_role("heading", name="1970s Mix", exact=True)).to_be_visible()
    songs = api(page, "/mixes/decade-1970?size=200")["tracks"]
    assert len(songs) == 12 and {t["artist"].split(" Band")[0] for t in songs} == {"Reggae"} and all(1970 <= t["year"] <= 1979 for t in songs)
    expect(page.locator(".mix-why")).to_contain_text("12 songs of your library came out in the 1970s.")


def test_a_mix_of_what_you_play_has_no_line_about_what_it_is_made_of(page, live) -> None:
    add_library(page, live)

    page.evaluate("location.hash = '#/mix/unheard'")

    expect(page.get_by_role("heading", name="Never played", exact=True)).to_be_visible()
    expect(page.locator(".mix-why")).to_have_count(0)


def test_songs_that_no_kind_of_music_places_are_said_to_be_in_no_mix_with_a_way_to_fix_it(page, live) -> None:
    with_beats(page, live)

    page.evaluate("location.hash = '#/mixes'")

    hint = page.locator(".hint-card", has_text="in no mix of a kind of music")
    expect(hint).to_contain_text("12 of 21 songs are in no mix of a kind of music, because nothing says which it is. MusicBrainz can be asked about 1 artist.")
    hint.get_by_role("link", name="Open Better mixes").click()
    expect(page.get_by_role("heading", name="Better mixes", level=1)).to_be_visible()


# ============================================================================================================================== the tool


def test_the_tools_page_has_a_card_that_says_what_is_left_to_ask_and_opens_the_page(page, live) -> None:
    with_beats(page, live)

    page.evaluate("location.hash = '#/tools'")
    tool = page.locator(".tool-card", has_text="Better mixes")

    expect(tool.locator("h2")).to_have_text("Better mixes")
    expect(tool.locator(".tool-status")).to_have_text("1 question to ask")
    tool.click()
    expect(page.get_by_role("heading", name="Better mixes", level=1)).to_be_visible()


def test_the_page_says_how_much_the_mixes_know_and_what_asking_will_do(page, live, brain) -> None:
    with_beats(page, live)

    open_page(page)

    stats = page.locator(".stat-row .stat")
    expect(stats).to_have_count(4)
    expect(stats.nth(0).locator("strong")).to_have_text("9")
    expect(stats.nth(1).locator("strong")).to_have_text("21")
    expect(stats.nth(2).locator("strong")).to_have_text("1")
    expect(stats.nth(3).locator("strong")).to_have_text("0")
    expect(page.locator(".fix-look").first).to_contain_text("9 of 21 songs (43%) are known to be of a kind of music, and 21 (100%) of a decade.")
    expect(page.locator(".fix-look").nth(1)).to_contain_text("It can be asked about 1 artist: one question a second, so about 1 minute.")
    expect(page.get_by_role("button", name="Ask about 1 artist")).to_be_enabled()


def test_with_a_contact_address_the_page_does_not_ask_for_one(page, live, brain) -> None:
    with_beats(page, live)

    open_page(page)

    expect(page.get_by_role("button", name="Ask about 1 artist")).to_be_enabled()
    expect(page.locator(".hint-card", has_text="contact email")).to_have_count(0)


def test_the_button_cannot_be_pressed_again_while_musicbrainz_is_being_asked(page, live, brain) -> None:
    with_beats(page, live)
    gate = threading.Event()
    brain.gate = gate
    open_page(page)

    page.get_by_role("button", name="Ask about 1 artist").click()

    expect(page.get_by_role("button", name="Ask about 1 artist")).to_be_disabled()
    gate.set()
    expect(page.locator(".toasts").get_by_text("1 artist asked, 1 given a kind of music.")).to_be_visible()


def test_without_a_contact_address_the_page_says_so_and_asking_cannot_start(page, live, brain) -> None:
    with_beats(page, live, contact="")

    open_page(page)

    expect(page.locator(".hint-card").first).to_contain_text("MusicBrainz asks every app to send a contact email")
    expect(page.locator(".hint-card").first.get_by_role("link", name="Add yours in Settings")).to_have_attribute("href", re.compile("#/settings$"))
    expect(page.get_by_role("button", name="Ask about 1 artist")).to_be_disabled()


def test_asking_places_the_songs_of_the_artist_and_they_get_a_mix(page, live, brain) -> None:
    with_beats(page, live)
    open_page(page)

    page.get_by_role("button", name="Ask about 1 artist").click()

    expect(page.locator(".toasts").get_by_text("1 artist asked, 1 given a kind of music.")).to_be_visible()
    assert brain.asked == [("artist", "Beat Maker")]
    stats = page.locator(".stat-row .stat strong")
    expect(stats.nth(0)).to_have_text("21")
    expect(stats.nth(2)).to_have_text("0")
    expect(page.get_by_role("button", name="Nothing to ask")).to_be_disabled()
    expect(page.locator(".fix-look").nth(1)).to_have_text("MusicBrainz has been asked everything that it can be asked.")
    page.get_by_role("link", name="See the mixes").click()
    expect(page.locator(".mix-card .card-title", has_text="Hip-Hop & Rap Mix")).to_be_visible()
    expect(page.locator(".hint-card", has_text="in no mix of a kind of music")).to_have_count(0)


# ============================================================================================================================== asking by itself

ALWAYS = "It also asks by itself, in the background, whenever new music comes in."


def by_itself(page):
    return page.get_by_role("checkbox", name="Ask by itself whenever new music comes in")


def test_as_it_comes_it_asks_by_itself_only_after_the_first_time_and_the_switch_turns_it_on_and_off(page, live, brain) -> None:
    with_beats(page, live)
    open_page(page)

    expect(by_itself(page)).not_to_be_checked()
    expect(page.locator(".auto-line")).to_have_text("After the first time you ask, it also asks by itself, in the background, whenever new music comes in.")

    by_itself(page).check()
    expect(page.locator(".auto-line")).to_have_text(ALWAYS)
    assert live.ctx.config.app.better_mixes_auto == "on"

    by_itself(page).uncheck()
    expect(page.locator(".auto-line")).to_have_text("It does not ask by itself: MusicBrainz is asked only when you press the button.")
    assert live.ctx.config.app.better_mixes_auto == "off"
    expect(by_itself(page)).not_to_be_checked()


def test_once_you_have_asked_it_asks_by_itself_and_the_page_says_what_the_last_time_came_to(page, live, brain) -> None:
    with_beats(page, live)
    open_page(page)

    page.get_by_role("button", name="Ask about 1 artist").click()

    expect(page.locator(".toasts").get_by_text("1 artist asked, 1 given a kind of music.")).to_be_visible()
    expect(by_itself(page)).to_be_checked()
    expect(page.locator(".auto-line")).to_contain_text(f"{ALWAYS} It was last asked by you on ")
    expect(page.locator(".auto-line")).to_contain_text(": 1 artist asked, 1 given a kind of music.")
    assert live.ctx.config.app.better_mixes_auto == "after_asking", "asking does not change the setting: it is what lets it ask by itself"
    finished = api(page, "/tools/mixes/info")["auto"]["last"]["finished"]
    said = page.evaluate("(iso) => new Date(iso).toLocaleString([], { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })", finished)
    expect(page.locator(".auto-line")).to_contain_text(f"by you on {said}: ")  # (the moment in words, in the time of this computer)


def test_a_read_of_the_page_that_comes_back_late_does_not_put_back_what_was_there_before(page, live, brain) -> None:
    """The page is read again when the library changes and when the switch is turned. A read asked for first and answered last says what was true before the switch: it is not shown."""
    with_beats(page, live)
    open_page(page)
    # (the scan that filled the library is told of now: when the page hears that a job ended it reads every page again, and a read in the middle of this test would hide what it looks for)
    page.evaluate("import('/static/js/state.js').then((s) => s.refreshJobs())")
    expect(by_itself(page)).not_to_be_checked()
    held = []

    def hold_the_first(route):
        if held:
            route.continue_()
        else:
            held.append((route, route.fetch()))  # (asked of the server now, given to the page later)

    page.route("**/api/tools/mixes/info", hold_the_first)
    page.evaluate("import('/static/js/state.js').then((s) => s.bumpLibrary())")
    deadline = 50
    while not held and deadline:
        page.wait_for_timeout(100)
        deadline -= 1
    assert held, "the page read itself again when the library changed"
    by_itself(page).check()
    expect(page.locator(".auto-line")).to_have_text(ALWAYS)

    route, answer = held[0]
    route.fulfill(response=answer)
    page.wait_for_timeout(500)
    assert by_itself(page).is_checked(), "the answer that came late was shown"  # (looked at once, not waited for: a later read would put the right one back)
    assert page.locator(".auto-line").inner_text() == ALWAYS


def test_a_run_by_itself_shows_on_the_page_while_it_asks_and_after(page, live, brain) -> None:
    live.ctx.config.app.better_mixes_auto = "on"
    with_beats(page, live)
    gate = threading.Event()
    brain.gate = gate
    open_page(page)
    expect(by_itself(page)).to_be_checked()

    assert live.ctx.bettermixes.tick() is True

    expect(page.locator(".job-banner")).to_contain_text("Asking MusicBrainz by itself about 1 artist and 0 songs")
    expect(page.get_by_role("button", name="Ask about 1 artist")).to_be_disabled()
    gate.set()
    expect(page.locator(".auto-line")).to_contain_text(f"{ALWAYS} It was last asked by itself on ")
    expect(page.locator(".stat-row .stat strong").nth(2)).to_have_text("0")
    assert brain.asked == [("artist", "Beat Maker")]


def test_without_a_contact_address_there_is_no_switch_for_asking_by_itself(page, live, brain) -> None:
    with_beats(page, live, contact="")

    open_page(page)

    expect(page.get_by_role("button", name="Ask about 1 artist")).to_be_disabled()
    expect(by_itself(page)).to_have_count(0)
    expect(page.locator(".auto-line")).to_have_count(0)


def test_settings_has_the_choice_of_when_it_asks_by_itself_with_the_others_that_go_online(page, live) -> None:
    page.evaluate("location.hash = '#/settings'")
    card = page.locator(".card-panel", has=page.get_by_role("heading", name="Online lookups"))
    choice = card.get_by_role("combobox", name="Ask MusicBrainz by itself about new artists and songs, for the mixes")

    expect(choice).to_have_value("after_asking")
    expect(choice.locator("option")).to_have_text(["After the first time I ask, on Better mixes", "Always", "Never: only when I ask"])
    choice.select_option("off")

    expect(page.get_by_text("Saved").first).to_be_visible()
    assert live.ctx.config.app.better_mixes_auto == "off"
    expect(card.get_by_role("link", name="Better mixes")).to_have_attribute("href", re.compile("#/tools/mixes$"))


# ============================================================================================================================== accessibility


@pytest.mark.parametrize("theme", ["dark", "light"])
def test_the_pages_have_nothing_axe_finds_wrong_in_either_theme(page, live, brain, theme: str) -> None:
    with_kinds(page, live, and_beats=True)
    live.ctx.config.musicbrainz.contact = "me@example.com"
    page.evaluate(f"import('/static/js/state.js').then((s) => s.setTheme('{theme}'))")
    for address, heading in (("#/mixes", "Made for you"), ("#/mix/family-jazz", "Jazz Mix"), ("#/tools/mixes", "Better mixes")):
        page.evaluate(f"location.hash = '{address}'")
        expect(page.get_by_role("heading", name=heading, level=1)).to_be_visible()
        settled(page)
        assert violations(page) == [], address
