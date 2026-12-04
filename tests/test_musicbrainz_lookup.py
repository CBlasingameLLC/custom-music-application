"""What the tracklist look-up asks of MusicBrainz: the editions of a release group, one release with its tracks, and the three questions as the look-up puts them (the library behind them is stood in for)."""

from __future__ import annotations

from types import SimpleNamespace

import musicbrainzngs
import pytest

from musictoolkit.integrations import musicbrainz_client as client


@pytest.fixture
def configured(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(client, "_configured", True)


def refused(code: int) -> musicbrainzngs.ResponseError:
    return musicbrainzngs.ResponseError(cause=SimpleNamespace(code=code))


def test_the_editions_of_a_group_are_asked_for_with_their_discs_and_up_to_a_hundred_of_them(configured: None, monkeypatch: pytest.MonkeyPatch) -> None:
    asked: dict = {}

    def browse(**kwargs):
        asked.update(kwargs)
        return {"release-list": [{"id": "r1"}, {"id": "r2"}], "release-count": 2}

    monkeypatch.setattr(musicbrainzngs, "browse_releases", browse)

    assert client.releases_of_group("grp") == [{"id": "r1"}, {"id": "r2"}]
    assert asked == {"release_group": "grp", "includes": ["media"], "limit": 100}


def test_a_group_with_no_editions_has_an_empty_list(configured: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(musicbrainzngs, "browse_releases", lambda **kwargs: {})

    assert client.releases_of_group("grp") == []


def test_a_group_that_musicbrainz_does_not_know_has_no_editions_and_another_refusal_is_not_hidden(configured: None, monkeypatch: pytest.MonkeyPatch) -> None:
    def browse(code):
        def ask(**kwargs):
            raise refused(code)

        return ask

    monkeypatch.setattr(musicbrainzngs, "browse_releases", browse(404))
    assert client.releases_of_group("grp") == []
    monkeypatch.setattr(musicbrainzngs, "browse_releases", browse(503))
    with pytest.raises(musicbrainzngs.ResponseError):
        client.releases_of_group("grp")


def test_a_release_is_asked_for_with_its_recordings_and_credits(configured: None, monkeypatch: pytest.MonkeyPatch) -> None:
    asked: dict = {}

    def get(release, **kwargs):
        asked.update(kwargs, release=release)
        return {"release": {"id": release, "title": "The Wall"}}

    monkeypatch.setattr(musicbrainzngs, "get_release_by_id", get)

    assert client.release_with_tracks("rel") == {"id": "rel", "title": "The Wall"}
    assert asked == {"release": "rel", "includes": ["recordings", "artist-credits"]}


def test_a_release_that_musicbrainz_does_not_know_is_none_and_another_refusal_is_not_hidden(configured: None, monkeypatch: pytest.MonkeyPatch) -> None:
    def get(code):
        def ask(release, **kwargs):
            raise refused(code)

        return ask

    monkeypatch.setattr(musicbrainzngs, "get_release_by_id", get(404))
    assert client.release_with_tracks("rel") is None
    monkeypatch.setattr(musicbrainzngs, "get_release_by_id", get(500))
    with pytest.raises(musicbrainzngs.ResponseError):
        client.release_with_tracks("rel")


def test_a_release_that_has_no_release_in_the_answer_is_none(configured: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(musicbrainzngs, "get_release_by_id", lambda release, **kwargs: {})

    assert client.release_with_tracks("rel") is None


def test_nothing_is_asked_before_the_client_has_said_who_it_is(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(client, "_configured", False)

    with pytest.raises(RuntimeError):
        client.releases_of_group("grp")
    with pytest.raises(RuntimeError):
        client.release_with_tracks("rel")


def test_the_look_up_asks_through_the_three_functions(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(client, "search_release_groups", lambda query, limit=25: [("search", query, limit)])
    monkeypatch.setattr(client, "releases_of_group", lambda group: [("editions", group)])
    monkeypatch.setattr(client, "release_with_tracks", lambda release: {"asked": release})
    lookup = client.Lookup()

    assert lookup.search_groups("a query") == [("search", "a query", 10)]
    assert lookup.releases_of("grp") == [("editions", "grp")]
    assert lookup.release("rel") == {"asked": "rel"}


def test_the_recordings_of_a_song_are_asked_for_with_room_for_a_song_that_was_played_live_many_times(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(client, "search_recording", lambda artist, title, limit=5: [("search", artist, title, limit)])

    found = client.Lookup().search_recordings("an artist", "a title")

    assert found == [("search", "an artist", "a title", client.RECORDINGS_ASKED)] and client.RECORDINGS_ASKED == 25


def test_a_search_for_recordings_names_the_artist_and_the_title_and_keeps_the_releases_of_each(configured: None, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[dict] = []

    def search(**kwargs):
        seen.append(kwargs)
        return {"recording-list": [{"id": "rec", "release-list": [{"id": "rel"}]}]}

    monkeypatch.setattr(musicbrainzngs, "search_recordings", search)

    found = client.search_recording("an artist", "a title", limit=25)

    assert seen == [{"artist": "an artist", "recording": "a title", "limit": 25}] and found == [{"id": "rec", "release-list": [{"id": "rel"}]}]
