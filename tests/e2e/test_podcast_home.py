"""Podcasts on the home page and on the page of a show: what to go on with is one tap away (the episode that was started, or the next new one of a show that is kept up with), a show that
was started can be resumed from its page, and one that is heard from its beginning is kept oldest first."""

from __future__ import annotations

import pytest
from playwright.sync_api import expect

from tests.e2e.conftest import add_library, api, wait_until
from tests.e2e.test_radio_podcasts import PLAYER, follow_show, local_hosts, show  # noqa: F401 (fixtures: the fake hosts, and a show with six episodes of 12 seconds)

expect.set_options(timeout=10_000)
TITLE = f"{PLAYER}.then((m) => m.current(m.player.get()) && m.current(m.player.get()).title)"


def new_episode_ids(page) -> dict[str, int]:
    return {e["title"]: e["id"] for e in api(page, "/podcasts/new")["items"]}


def listen_to(page, title: str, seconds: float) -> int:
    """Play the episode, get to `seconds` in it and stop: where listening stopped is written down by the page when it pauses."""
    episode = new_episode_ids(page)[title]
    page.evaluate(f"{PLAYER}.then(async (m) => {{ const e = await fetch('/api/podcasts/episodes/{episode}').then((r) => r.json()); await m.playQueue([e], 0); }})")
    wait_until(page, f"{PLAYER}.then((m) => m.player.get().playing && m.deckState().decks.some((d) => d.time > 0.2))", 15)
    page.evaluate(f"{PLAYER}.then((m) => {{ m.seek({seconds}); m.pause(); }})")
    wait_until(page, f"fetch('/api/podcasts/episodes/{episode}').then((r) => r.json()).then((e) => e.position > {seconds - 1})", 10)
    return episode


def continue_shelf(page):
    return page.locator(".shelf", has=page.get_by_role("heading", name="Continue listening"))


def test_home_offers_the_new_episode_of_a_show_that_is_followed_and_plays_it(page, live, show):
    add_library(page, live)
    follow_show(page, show)
    page.evaluate("location.hash = '#/'")
    card = continue_shelf(page).locator(".episode-card")
    expect(card).to_have_count(1)
    expect(card).to_contain_text("Episode 6")
    expect(card).to_contain_text("The Test Show")
    expect(card).to_contain_text("New")

    card.click()

    wait_until(page, f"{TITLE}.then((t) => t === 'Episode 6')", 10)
    wait_until(page, f"{PLAYER}.then((m) => m.player.get().playing)", 10)


def test_an_episode_that_was_listened_to_in_part_is_offered_with_what_is_left_and_goes_on_there(page, live, show):
    add_library(page, live)
    follow_show(page, show)
    episode = listen_to(page, "Episode 6", 7)
    page.evaluate("location.hash = '#/'")
    card = continue_shelf(page).locator(".episode-card")
    expect(card).to_have_count(1)
    expect(card).to_contain_text("Episode 6")
    expect(card).to_contain_text("left")
    expect(card).not_to_contain_text("New")  # (it was started: the others of the show are not offered beside it)
    expect(card.locator(".card-progress > div")).to_be_visible()

    card.click()

    wait_until(page, f"{PLAYER}.then((m) => m.player.get().playing && m.deckState().decks.some((d) => d.time >= 6))", 10)  # (it began where it stopped)
    assert page.evaluate(f"{PLAYER}.then((m) => m.current(m.player.get()).id)") == episode


def test_the_page_of_the_podcasts_has_the_same_shelf_above_the_shows(page, live, show):
    add_library(page, live)
    follow_show(page, show)
    listen_to(page, "Episode 5", 4)
    page.evaluate("location.hash = '#/podcasts'")
    page.get_by_role("tab", name="Subscriptions").click()  # (the page was left on the tab for finding shows)
    shelf = continue_shelf(page)
    expect(shelf.locator(".episode-card")).to_have_count(1)
    expect(shelf.locator(".episode-card")).to_contain_text("Episode 5")
    expect(page.locator(".podcast-card")).to_have_count(1)


def test_the_page_of_a_show_says_resume_for_an_episode_that_was_started_and_goes_on_there(page, live, show):
    add_library(page, live)
    podcast = follow_show(page, show)
    episode = listen_to(page, "Episode 5", 6)
    page.evaluate(f"location.hash = '#/podcast/{podcast}'")
    button = page.get_by_role("button", name="Resume")
    expect(button).to_be_visible()
    expect(page.locator(".resume-line")).to_contain_text("Episode 5")

    button.click()

    wait_until(page, f"{PLAYER}.then((m) => m.player.get().playing && m.deckState().decks.some((d) => d.time >= 5))", 10)
    assert page.evaluate(f"{PLAYER}.then((m) => m.current(m.player.get()).id)") == episode


def test_a_show_with_nothing_started_says_play(page, live, show):
    add_library(page, live)
    podcast = follow_show(page, show)
    page.evaluate(f"location.hash = '#/podcast/{podcast}'")
    expect(page.locator("#main").get_by_role("button", name="Play", exact=True)).to_be_visible()
    expect(page.get_by_role("button", name="Resume")).to_have_count(0)


def test_a_show_can_be_heard_from_its_first_episode_and_the_choice_is_kept(page, live, show):
    add_library(page, live)
    podcast = follow_show(page, show)
    page.evaluate(f"location.hash = '#/podcast/{podcast}'")
    titles = lambda: [t.strip() for t in page.locator(".episode .ep-title").all_inner_texts()]  # noqa: E731
    wait_until(page, "document.querySelectorAll('.episode').length === 6")
    assert titles()[0].startswith("Episode 6")

    page.get_by_role("button", name="Oldest first").click()
    wait_until(page, "document.querySelector('.episode .ep-title').textContent.startsWith('Episode 1')")
    assert [t.split("\n")[0].replace("New", "").strip() for t in titles()] == [f"Episode {n}" for n in range(1, 7)]

    page.locator("#main").get_by_role("button", name="Play", exact=True).click()  # (the first one not heard, in the order the list is in)
    wait_until(page, f"{TITLE}.then((t) => t === 'Episode 1')", 10)

    page.reload()
    page.wait_for_selector(".episode")
    expect(page.get_by_role("button", name="Oldest first")).to_have_attribute("aria-pressed", "true")
    assert titles()[0].startswith("Episode 1")


@pytest.mark.parametrize("theme", ["dark", "light"])
def test_the_new_podcast_screens_pass_the_accessibility_checks_in_both_themes(page, live, show, theme):
    a11y = pytest.importorskip("tests.e2e.test_accessibility")
    add_library(page, live)
    podcast = follow_show(page, show)
    listen_to(page, "Episode 5", 4)
    page.emulate_media(reduced_motion="reduce", color_scheme=theme)
    page.evaluate("(theme) => import('/static/js/state.js').then((s) => s.setTheme(theme))", theme)
    for where, ready in (("#/", ".shelf .episode-card"), ("#/podcasts", ".shelf .episode-card"), (f"#/podcast/{podcast}", ".resume-line")):
        page.evaluate(f"location.hash = '{where}'")
        if where == "#/podcasts":
            page.get_by_role("tab", name="Subscriptions").click()
        page.wait_for_selector(ready)
        a11y.settled(page)
        assert a11y.violations(page) == [], where
