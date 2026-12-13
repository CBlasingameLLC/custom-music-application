"""Year in review in a real browser: the facts, playing and keeping the top songs, the other years, the ways in
(Stats and the Home card in December and January), a phone's width, and what axe finds in both themes."""

from __future__ import annotations

import re
from datetime import datetime, timezone

import pytest
from playwright.sync_api import expect

from tests.e2e.conftest import add_library
from tests.e2e.test_accessibility import settled, violations
from tests.e2e.test_stats import shoot

expect.set_options(timeout=15_000)

MS = 3 * 60_000  # every play lasted three minutes


def at(year: int, month: int, day: int, hour: int = 12) -> int:
    return int(datetime(year, month, day, hour, tzinfo=timezone.utc).timestamp())


# 2025: Glacier 4 times, Gravel Dust 3, Wires 2 (all in the library), and a song that never was in it once. 2024: two plays.
PLAYS = [
    (at(2025, 1, 1, 9), "Aurora Vale", "Glacier"), (at(2025, 3, 4), "Aurora Vale", "Glacier"), (at(2025, 3, 5), "Aurora Vale", "Glacier"),
    (at(2025, 3, 6), "Aurora Vale", "Glacier"), (at(2025, 7, 1), "The Fernwoods", "Gravel Dust"), (at(2025, 7, 8), "The Fernwoods", "Gravel Dust"),
    (at(2025, 7, 15), "The Fernwoods", "Gravel Dust"), (at(2025, 9, 2), "Mara Quinn", "Wires"), (at(2025, 9, 3), "Mara Quinn", "Wires"),
    (at(2025, 10, 10), "Spotify Only Artist", "A Song You Never Owned"),
    (at(2024, 5, 1), "Aurora Vale", "Glacier"), (at(2024, 5, 2), "Aurora Vale", "Drift"),
]


def seed(page, live) -> None:
    add_library(page, live)
    with live.ctx.db() as conn:
        ids = {r["title"]: r["id"] for r in conn.execute("SELECT id, title FROM tracks")}
        for when, artist, title in PLAYS:
            conn.execute(
                "INSERT INTO play_history (source, played_at_epoch, ms_played, track_id, raw_artist_name, raw_track_name) VALUES ('future_scrobble', ?, ?, ?, ?, ?)",
                (when, MS, ids.get(title), artist, title),
            )
        conn.commit()


def open_review(page, year: int) -> None:
    page.evaluate(f"location.hash = '#/review/{year}'")
    expect(page.get_by_role("heading", name=str(year), level=1)).to_be_visible()


def fact(page, label: str):
    return page.locator(".review-fact", has=page.get_by_text(label, exact=True)).locator("dd").first


def test_a_year_told_in_a_few_big_facts(page, live) -> None:
    seed(page, live)
    open_review(page, 2025)

    expect(page.locator(".review-hero .eyebrow")).to_have_text("Your year in music")
    expect(page.locator(".big")).to_have_text("30")  # ten plays of three minutes
    expect(page.locator(".big-unit")).to_have_text("minutes of music")
    expect(page.locator(".review-hero")).to_contain_text("10 plays of 4 songs by 4 artists, on 10 days")
    expect(page.locator(".review-change")).to_have_text("400% more than 2024")  # 30 minutes against 6
    expect(page.locator(".review-change")).to_have_class(re.compile(r"\bup\b"))

    expect(page.get_by_role("heading", name="Aurora Vale", level=2)).to_be_visible()
    expect(page.locator(".review-slide", has_text="Your top artist")).to_contain_text("4 plays, 40% of everything you played")
    expect(page.get_by_role("list", name="Top artists").locator("li")).to_have_count(4)
    songs = page.get_by_role("list", name="Top songs").locator("li")
    expect(songs).to_have_count(4)
    expect(songs.nth(0)).to_contain_text("Glacier")
    expect(songs.nth(0)).to_contain_text("Aurora Vale · 4 plays")
    expect(songs.nth(3).get_by_role("button")).to_have_count(0)  # the song that is not in the library cannot be played

    expect(fact(page, "Top genre")).to_have_text("Electronic")
    expect(fact(page, "Biggest month")).to_have_text("March")
    expect(fact(page, "Favourite hour")).to_have_text(re.compile(r"^12\b"))
    expect(fact(page, "Longest streak")).to_have_text("3 days")
    expect(fact(page, "New artists")).to_have_text("3")
    expect(page.get_by_text(re.compile(r"^New to you: "))).to_contain_text("The Fernwoods")

    expect(page.get_by_role("heading", name="Glacier", level=2).last).to_be_visible()
    expect(page.locator(".review-slide", has_text="Where it started")).to_contain_text("the first song you played in 2025")
    expect(page.get_by_role("link", name="Every figure for 2025")).to_have_attribute("href", "#/stats?range=year:2025")
    page.set_viewport_size({"width": 1280, "height": 2400})
    shoot(page, "review-dark")


def test_the_top_songs_play_and_are_kept_as_a_playlist_of_what_is_in_the_library(page, live) -> None:
    seed(page, live)
    open_review(page, 2025)
    expect(page.get_by_text('"Your Top Songs 2025": the 3 most played songs of 2025 that are in your library.')).to_be_visible()

    page.get_by_role("button", name="Play your top songs").click()
    expect(page.locator(".playerbar .pb-text .t1")).to_have_text("Glacier")

    page.get_by_role("button", name="Save as playlist").click()
    expect(page.get_by_role("heading", name="Your Top Songs 2025", level=1)).to_be_visible()
    with live.ctx.db() as conn:
        titles = [r["title"] for r in conn.execute(
            "SELECT t.title FROM playlist_tracks p JOIN tracks t ON t.id = p.track_id JOIN playlists l ON l.id = p.playlist_id "
            "WHERE l.name = 'Your Top Songs 2025' ORDER BY p.position")]
    assert titles == ["Glacier", "Gravel Dust", "Wires"]


def test_a_year_with_none_of_its_songs_in_the_library_has_no_playlist_to_make(page, live) -> None:
    with live.ctx.db() as conn:
        conn.execute("INSERT INTO play_history (source, played_at_epoch, ms_played, raw_artist_name, raw_track_name) VALUES ('future_scrobble', ?, ?, 'Gone', 'Elsewhere')", (at(2023, 4, 4), MS))
        conn.commit()
    open_review(page, 2023)

    expect(page.get_by_role("button", name="Play your top songs")).to_be_disabled()
    expect(page.get_by_role("button", name="Save as playlist")).to_be_disabled()
    expect(page.get_by_text("None of 2023's most played songs is in your library, so there is no playlist to make.")).to_be_visible()
    expect(page.locator(".review-change")).to_have_count(0)  # nothing in 2022 to compare with


def test_the_arrows_go_between_the_years_with_plays(page, live) -> None:
    seed(page, live)
    open_review(page, 2025)
    nav = page.get_by_role("navigation", name="Other years")
    expect(nav.get_by_role("link")).to_have_count(1)

    nav.get_by_role("link", name="2024").click()
    expect(page.get_by_role("heading", name="2024", level=1)).to_be_visible()
    expect(page.locator(".big")).to_have_text("6")
    expect(page.locator(".review-change")).to_have_count(0)  # nothing in 2023

    with live.ctx.db() as conn:  # 2023 gets an hour: 2024's six minutes are then a fall
        conn.execute("INSERT INTO play_history (source, played_at_epoch, ms_played, raw_artist_name, raw_track_name) VALUES ('future_scrobble', ?, 3600000, 'Aurora Vale', 'Glacier')", (at(2023, 2, 2),))
        conn.commit()
    page.reload()
    expect(page.locator(".review-change")).to_have_text("90% less than 2023")
    expect(page.locator(".review-change")).to_have_class(re.compile(r"\bdown\b"))
    expect(page.locator(".review-change")).not_to_have_class(re.compile(r"\bup\b"))
    expect(page.get_by_role("navigation", name="Other years").get_by_role("link", name="2025")).to_be_visible()


def test_a_year_without_plays_says_so_and_points_to_the_stats(page, live) -> None:
    seed(page, live)
    page.allowed_statuses = [404]
    page.evaluate("location.hash = '#/review/2019'")

    expect(page.get_by_role("heading", name="No plays in 2019")).to_be_visible()
    page.get_by_role("link", name="Open Stats").click()
    expect(page.get_by_role("heading", name="Stats", exact=True)).to_be_visible()


def test_the_stats_of_a_calendar_year_lead_to_its_review(page, live) -> None:
    seed(page, live)
    page.evaluate("location.hash = '#/stats?range=year:2025'")
    expect(page.locator(".big")).to_have_text("30")
    expect(page.get_by_role("link", name="2025 in review")).to_be_visible()

    page.get_by_label("Period").select_option("all")
    expect(page.locator(".big")).to_have_text("36")  # all time: twelve plays
    expect(page.get_by_role("link", name=re.compile("in review"))).to_have_count(0)  # only a calendar year has one

    page.get_by_label("Period").select_option("year:2024")
    page.get_by_role("link", name="2024 in review").click()
    expect(page.get_by_role("heading", name="2024", level=1)).to_be_visible()


def test_while_another_years_figures_are_on_their_way_the_button_waits_for_them(page, live) -> None:
    seed(page, live)
    page.evaluate("location.hash = '#/stats?range=year:2025'")
    expect(page.get_by_role("link", name="2025 in review")).to_be_visible()
    held = []
    pattern = re.compile(r".*/api/stats/overview\?range=year%3A2024.*|.*/api/stats/overview\?range=year:2024.*")
    page.route(pattern, lambda route: held.append(route))

    page.get_by_label("Period").select_option("year:2024")
    page.wait_for_timeout(300)
    assert held, "the figures for 2024 were asked for"
    expect(page.get_by_role("link", name=re.compile("in review"))).to_have_count(0)  # 2025's figures are still on show: neither year fits them

    held[0].continue_()
    expect(page.get_by_role("link", name="2024 in review")).to_be_visible()
    expect(page.locator(".big")).to_have_text("6")


@pytest.mark.parametrize(("today", "year"), [("2025-12-05T10:00:00Z", 2025), ("2026-01-20T10:00:00Z", 2025), ("2025-01-03T10:00:00Z", 2024)])
def test_home_offers_the_review_in_december_and_january(page, live, today, year) -> None:
    seed(page, live)
    page.clock.set_fixed_time(today)
    page.evaluate("location.hash = '#/'")

    card = page.locator("a.review-card")
    expect(card).to_contain_text(f"Your {year} in review")
    if today.startswith(str(year)):
        expect(card).to_contain_text("The year so far: your artists, songs and listening habits")
    else:
        expect(card).to_contain_text("your artists, songs and listening habits")
        expect(card).not_to_contain_text("so far")
    shoot(page, f"review-home-{year}-{today[:7]}")
    card.click()
    expect(page.get_by_role("heading", name=str(year), level=1)).to_be_visible()


@pytest.mark.parametrize("today", ["2025-06-15T10:00:00Z", "2028-12-15T10:00:00Z"])
def test_home_has_no_review_card_out_of_season_or_for_a_year_without_plays(page, live, today) -> None:
    seed(page, live)
    page.clock.set_fixed_time(today)
    asked = []
    page.on("request", lambda request: asked.append(request.url) if "/api/stats/years" in request.url else None)
    page.evaluate("location.hash = '#/'")

    expect(page.get_by_role("link", name="Jump back in")).to_be_visible()
    expect(page.locator("a.review-card")).to_have_count(0)
    # in December (2028, no plays) Home asks which years have plays; in June it has no reason to
    assert (len(asked) > 0) == today.startswith("2028-12"), asked


def test_the_choices_behind_the_page(page, live) -> None:
    result = page.evaluate("""import('/static/js/views/review.js').then((m) => [
      m.reviewYearFor(new Date(2025, 11, 1), [{ year: 2025, plays: 3 }]),
      m.reviewYearFor(new Date(2026, 0, 31), [{ year: 2025, plays: 3 }]),
      m.reviewYearFor(new Date(2026, 1, 1), [{ year: 2025, plays: 3 }]),
      m.reviewYearFor(new Date(2025, 10, 30), [{ year: 2025, plays: 3 }]),
      m.reviewYearFor(new Date(2025, 11, 1), [{ year: 2025, plays: 0 }]),
      m.changeText(null, 2025), m.changeText({ percent: 0 }, 2025), m.changeText({ percent: -12 }, 2025), m.changeText({ percent: 1500 }, 2025),
      m.neighbours([{ year: 2021 }, { year: 2025 }, { year: 2023 }], 2023), m.neighbours([{ year: 2023 }], 2023),
      m.neighbours([{ year: 2019 }, { year: 2030 }, { year: 2022 }, { year: 2023 }, { year: 2027 }, { year: 2020 }], 2023),
    ])""")

    assert result == [
        2025, 2025, None, None, None,
        "", "about the same as 2024", "12% less than 2024", "1,500% more than 2024",
        {"previous": 2021, "next": 2025}, {"previous": None, "next": None},
        {"previous": 2022, "next": 2027},
    ]


def test_on_a_phone_nothing_runs_off_the_side(phone, live) -> None:
    seed(phone, live)
    open_review(phone, 2025)
    expect(phone.get_by_role("list", name="Top songs")).to_be_visible()

    assert phone.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    shoot(phone, "review-phone")


@pytest.mark.parametrize("theme", ["dark", "light"])
def test_axe_finds_nothing_wrong_in_either_theme(page, live, theme) -> None:
    seed(page, live)
    page.evaluate(f"import('/static/js/state.js').then((s) => s.setTheme('{theme}'))")
    open_review(page, 2025)
    settled(page)
    assert violations(page) == []

    page.clock.set_fixed_time("2025-12-05T10:00:00Z")
    page.evaluate("location.hash = '#/'")
    expect(page.locator("a.review-card")).to_be_visible()
    settled(page)
    assert violations(page) == []
