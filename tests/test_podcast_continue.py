"""Continue listening: the episodes started and not finished, the one listened to last first, and the next new episode of each show that has none started."""

from __future__ import annotations

import pytest

from musictoolkit.net import guard
from tests.fake_streams import PodcastSite, serve_script

AUDIO = bytes(range(256)) * 40


@pytest.fixture
def site():
    host = PodcastSite(AUDIO)
    with guard.local_urls_allowed(), serve_script(host.script()) as server:
        host.base = server.url
        host.server = server
        yield host


def follow(web, site) -> dict:
    response = web.client.post("/api/podcasts", json={"feed_url": site.base + "/feed.xml"})
    assert response.status_code == 201, response.text
    return response.json()


def add_show(web, title: str, episodes: list[tuple[str, str, float, int]]) -> dict[str, int]:
    """Another show, written straight into the database: (title, published, length in seconds, new) for each episode. Returns the ids of its episodes by title."""
    with web.ctx.db() as conn:
        podcast = conn.execute(
            "INSERT INTO podcasts (feed_url, title, subscribed_at) VALUES (?, ?, '2025-06-01T00:00:00+00:00')", (f"https://{title.lower().replace(' ', '-')}.example/feed", title)
        ).lastrowid
        ids = {}
        for name, published, length, new in episodes:
            ids[name] = conn.execute(
                "INSERT INTO podcast_episodes (podcast_id, guid, title, published_at, duration_seconds, audio_url, is_new) VALUES (?, ?, ?, ?, ?, 'https://x.example/a.mp3', ?)",
                (podcast, f"{title}-{name}", name, published, length, new),
            ).lastrowid
        conn.commit()
    return ids


def where(web, episode_id: int, seconds: float) -> None:
    assert web.client.post(f"/api/podcasts/episodes/{episode_id}/progress", json={"position": seconds}).status_code == 200


def going_on(web, **params) -> list[tuple[str, str]]:
    response = web.client.get("/api/podcasts/continue", params=params)
    assert response.status_code == 200, response.text
    return [(item["title"], item["why"]) for item in response.json()["items"]]


def test_nothing_is_going_on_before_anything_is_followed(web) -> None:
    assert web.client.get("/api/podcasts/continue").json() == {"items": []}


def test_a_show_that_is_kept_up_with_offers_its_newest_new_episode(web, site) -> None:
    follow(web, site)
    assert going_on(web) == [("Second", "next")]  # (the latest few of a show just followed are new; the newest is the one to hear)


def test_an_episode_that_was_started_comes_first_with_what_is_left_and_the_show_does_not_offer_another(web, site) -> None:
    podcast = follow(web, site)
    first = next(e["id"] for e in web.client.get(f"/api/podcasts/{podcast['id']}").json()["items"] if e["title"] == "First")
    where(web, first, 600)
    answer = web.client.get("/api/podcasts/continue").json()["items"]
    assert [(e["title"], e["why"]) for e in answer] == [("First", "started")]  # (not "Second" as well: the one that was started is gone on with first)
    assert answer[0]["position"] == 600 and answer[0]["left"] == 3000 and answer[0]["kind"] == "episode" and answer[0]["podcast_title"] == "The Test Show"


def test_the_episode_that_was_listened_to_last_is_first_and_a_later_show_comes_after_them(web) -> None:
    a = add_show(web, "Show A", [("A1", "2025-06-01T00:00:00+00:00", 1000, 1)])
    b = add_show(web, "Show B", [("B1", "2025-06-02T00:00:00+00:00", 1000, 1)])
    add_show(web, "Show C", [("C1", "2025-06-03T00:00:00+00:00", 1000, 1), ("C0", "2025-05-01T00:00:00+00:00", 1000, 1)])
    add_show(web, "Show D", [("D1", "2025-06-04T00:00:00+00:00", 1000, 0)])  # (not new: a back catalogue is not offered)
    where(web, a["A1"], 100)
    where(web, b["B1"], 200)
    assert going_on(web) == [("B1", "started"), ("A1", "started"), ("C1", "next")]
    where(web, a["A1"], 150)  # (A is listened to again: it is first)
    assert going_on(web) == [("A1", "started"), ("B1", "started"), ("C1", "next")]


def test_an_episode_that_was_started_before_the_time_was_kept_comes_after_those_that_have_one(web) -> None:
    old = add_show(web, "Old", [("O1", "2025-06-09T00:00:00+00:00", 1000, 1)])
    new = add_show(web, "New", [("N1", "2025-06-01T00:00:00+00:00", 1000, 1)])
    with web.ctx.db() as conn:  # (started by a version that did not write down when)
        conn.execute("UPDATE podcast_episodes SET position_seconds = 50 WHERE id = ?", (old["O1"],))
        conn.commit()
    where(web, new["N1"], 40)
    assert going_on(web) == [("N1", "started"), ("O1", "started")]


def test_an_episode_that_is_finished_or_marked_heard_is_no_longer_offered_and_the_next_one_is(web, site) -> None:
    podcast = follow(web, site)
    episodes = {e["title"]: e["id"] for e in web.client.get(f"/api/podcasts/{podcast['id']}").json()["items"]}
    where(web, episodes["Second"], 590)  # (10 minutes long: ten seconds from the end is heard)
    assert going_on(web) == [("First", "next")]  # (Second is heard: the next new one of the show is First)
    web.client.post(f"/api/podcasts/episodes/{episodes['First']}/played", json={"played": True})
    assert going_on(web) == []
    web.client.post(f"/api/podcasts/episodes/{episodes['Second']}/played", json={"played": False})  # (marked not heard: new again)
    assert going_on(web) == [("Second", "next")]


def test_how_many_are_offered_can_be_asked_for_and_is_kept_within_bounds(web) -> None:
    for number in range(6):
        add_show(web, f"Show {number}", [(f"E{number}", f"2025-06-0{number + 1}T00:00:00+00:00", 1000, 1)])
    assert len(going_on(web)) == 6 and len(going_on(web, limit=4)) == 4
    assert web.client.get("/api/podcasts/continue", params={"limit": 0}).status_code == 200 and len(going_on(web, limit=0)) == 1  # (at least one)
    assert len(going_on(web, limit=100000)) == 6


def test_the_episode_started_is_offered_in_the_listing_of_new_episodes_too(web, site) -> None:
    podcast = follow(web, site)
    first = next(e["id"] for e in web.client.get(f"/api/podcasts/{podcast['id']}").json()["items"] if e["title"] == "First")
    where(web, first, 60)
    assert "First" in [e["title"] for e in web.client.get("/api/podcasts/new").json()["items"]]  # (what New episodes lists is unchanged)
    assert going_on(web) == [("First", "started")]


def test_the_episodes_of_a_show_can_be_asked_for_the_oldest_first_and_the_newest_stays_the_usual(web) -> None:
    ids = add_show(web, "Serial", [("One", "2025-01-01T00:00:00+00:00", 600, 0), ("Two", "2025-02-01T00:00:00+00:00", 600, 0), ("Three", "2025-03-01T00:00:00+00:00", 600, 0)])
    podcast = web.client.get("/api/podcasts").json()["items"][0]["id"]
    titles = lambda **params: [e["title"] for e in web.client.get(f"/api/podcasts/{podcast}", params=params).json()["items"]]  # noqa: E731
    assert titles() == ["Three", "Two", "One"] and titles(order="newest") == ["Three", "Two", "One"]
    assert titles(order="oldest") == ["One", "Two", "Three"]
    assert titles(order="oldest", limit=2, offset=1) == ["Two", "Three"] and titles(order="nonsense") == ["Three", "Two", "One"]
    web.client.post(f"/api/podcasts/episodes/{ids['One']}/played", json={"played": True})
    assert titles(order="oldest", unplayed="true") == ["Two", "Three"]
