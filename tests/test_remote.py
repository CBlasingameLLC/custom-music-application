"""The remote: speakers report and are listed, commands wait for their speaker and go stale, and the routes refuse nonsense."""

from __future__ import annotations

import pytest

from musictoolkit.web import remote
from musictoolkit.web.remote import RemoteError, Speakers

A, B = "speaker-aaaa", "speaker-bbbb"


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def hub(clock) -> Speakers:
    return Speakers(clock)


def say(hub, speaker_id=A, name="Living room", controllable=True, **state):
    return hub.report(speaker_id, name, "computer", controllable, {"playing": False, **state})


# ------------------------------------------------------------------------------------------- the registry


def test_a_speaker_that_reports_is_listed_with_what_it_plays(hub, clock) -> None:
    say(hub, playing=True, position=12.5)
    clock.now += 2

    [listed] = hub.speakers()

    assert listed == {"id": A, "name": "Living room", "kind": "computer", "controllable": True, "state": {"playing": True, "position": 12.5}, "age": 2.0}


def test_the_most_recently_heard_speaker_is_listed_first(hub, clock) -> None:
    say(hub, A, "Living room")
    clock.now += 1
    say(hub, B, "Kitchen")

    assert [s["name"] for s in hub.speakers()] == ["Kitchen", "Living room"]
    clock.now += 1
    say(hub, A, "Living room")
    assert [s["name"] for s in hub.speakers()] == ["Living room", "Kitchen"]


def test_a_speaker_that_stops_reporting_drops_out(hub, clock) -> None:
    say(hub)
    clock.now += remote.GONE_AFTER
    assert len(hub.speakers()) == 1, "still there at the limit"

    clock.now += 0.1
    assert hub.speakers() == []
    with pytest.raises(RemoteError) as gone:
        hub.command(A, "pause", {})
    assert gone.value.status == 404


def test_a_speaker_that_says_goodbye_is_gone_at_once_and_so_are_its_commands(hub) -> None:
    say(hub)
    hub.command(A, "pause", {})
    hub.leave(A)

    assert hub.speakers() == []
    assert say(hub)["commands"] == [], "back again, it is not given what was left for it before it went"


def test_a_command_waits_for_the_speakers_next_report_and_is_given_once(hub) -> None:
    say(hub)
    first = hub.command(A, "seek", {"position": 30.0})
    second = hub.command(A, "pause", {})

    taken = say(hub)["commands"]

    assert taken == [{"id": first, "action": "seek", "position": 30.0}, {"id": second, "action": "pause"}]
    assert second > first
    assert say(hub)["commands"] == []


def test_a_command_for_one_speaker_is_not_given_to_another(hub) -> None:
    say(hub, A)
    say(hub, B, "Kitchen")
    hub.command(A, "next", {})

    assert say(hub, B, "Kitchen")["commands"] == []
    assert [c["action"] for c in say(hub, A)["commands"]] == ["next"]


def test_a_command_that_waited_too_long_is_not_done(hub, clock) -> None:
    say(hub)
    hub.command(A, "pause", {})
    clock.now += remote.STALE_AFTER
    hub.command(A, "next", {})
    say(hub)  # (keeps it listed)
    hub.command(A, "toggle", {})
    clock.now += remote.STALE_AFTER + 0.1
    later = hub.command(A, "previous", {})

    assert [(c["id"], c["action"]) for c in say(hub)["commands"]] == [(later, "previous")]


def test_only_so_many_commands_wait(hub) -> None:
    say(hub)
    for _ in range(remote.MAX_WAITING + 5):
        hub.command(A, "next", {})

    assert len(say(hub)["commands"]) == remote.MAX_WAITING


def test_a_speaker_that_does_not_take_orders_is_listed_but_cannot_be_told(hub) -> None:
    say(hub, controllable=False)

    assert hub.speakers()[0]["controllable"] is False
    with pytest.raises(RemoteError) as refused:
        hub.command(A, "pause", {})
    assert refused.value.status == 403 and "Living room" in refused.value.message


def test_a_speaker_that_stopped_taking_orders_is_not_given_what_was_left_for_it(hub) -> None:
    say(hub)
    hub.command(A, "pause", {})

    assert say(hub, controllable=False)["commands"] == []


def test_an_unknown_action_is_refused(hub) -> None:
    say(hub)
    with pytest.raises(RemoteError) as refused:
        hub.command(A, "format_disk", {})
    assert refused.value.status == 422


def test_speakers_report_quickly_only_while_a_remote_is_looking(hub, clock) -> None:
    assert say(hub)["every"] == remote.SLOW_EVERY
    hub.speakers()
    assert say(hub)["every"] == remote.FAST_EVERY

    clock.now += remote.WATCHED_FOR - 1
    assert say(hub)["every"] == remote.FAST_EVERY
    clock.now += 1
    assert say(hub)["every"] == remote.SLOW_EVERY


def test_sending_a_command_counts_as_looking(hub, clock) -> None:
    say(hub)
    clock.now += remote.WATCHED_FOR + 1
    say(hub)  # (still on, and nobody has looked for a minute)
    hub.command(A, "pause", {})

    assert say(hub)["every"] == remote.FAST_EVERY


def test_there_is_room_for_so_many_speakers_and_the_one_heard_from_longest_ago_makes_room(hub, clock) -> None:
    for n in range(remote.MAX_SPEAKERS):
        say(hub, f"speaker-{n:04d}", f"Screen {n}")
        clock.now += 0.01
    say(hub, "speaker-new1", "New")

    names = [s["name"] for s in hub.speakers()]
    assert len(names) == remote.MAX_SPEAKERS and "New" in names and "Screen 0" not in names and "Screen 1" in names


# ------------------------------------------------------------------------------------------- the routes


def report(client, speaker_id=A, **body):
    return client.put(f"/api/remote/speakers/{speaker_id}", json={"name": "Living room", "kind": "computer", **body})


def test_a_speaker_reports_and_is_listed_through_the_routes(web) -> None:
    answer = report(web.client, state={"item": {"track_id": 3, "title": "Glacier", "artist": "Aurora Vale"}, "playing": True, "position": 4, "duration": 200, "queue": [3, 4, 5]}).json()

    assert answer == {"commands": [], "every": remote.SLOW_EVERY}
    [speaker] = web.client.get("/api/remote/speakers").json()["items"]
    assert speaker["name"] == "Living room" and speaker["state"]["item"]["title"] == "Glacier" and speaker["state"]["queue"] == [3, 4, 5]
    assert speaker["state"]["repeat"] == "off" and speaker["state"]["volume"] == 1


def test_a_command_goes_through_the_routes_to_the_speaker(web) -> None:
    report(web.client)
    sent = web.client.post(f"/api/remote/speakers/{A}/commands", json={"action": "volume", "volume": 0.4})

    assert sent.status_code == 202
    assert report(web.client).json()["commands"] == [{"id": sent.json()["id"], "action": "volume", "volume": 0.4}]


def test_a_command_carries_only_what_its_action_needs(web) -> None:
    report(web.client)
    for body in ({"action": "pause", "volume": 0.2, "position": 9}, {"action": "seek", "position": 61.5, "volume": 0.3}, {"action": "repeat", "repeat": "one"}, {"action": "shuffle", "shuffle": False}):
        assert web.client.post(f"/api/remote/speakers/{A}/commands", json=body).status_code == 202

    taken = [{k: v for k, v in c.items() if k != "id"} for c in report(web.client).json()["commands"]]

    assert taken == [{"action": "pause"}, {"action": "seek", "position": 61.5}, {"action": "repeat", "repeat": "one"}, {"action": "shuffle", "shuffle": False}]


def test_playing_songs_on_another_speaker_hands_over_the_queue_and_where_it_was(web) -> None:
    report(web.client)
    body = {"action": "play_tracks", "track_ids": [7, 8, 9], "start": 1, "at": 42.5, "source": "Moved from a phone"}

    assert web.client.post(f"/api/remote/speakers/{A}/commands", json=body).status_code == 202
    [taken] = report(web.client).json()["commands"]
    assert {k: v for k, v in taken.items() if k != "id"} == body


@pytest.mark.parametrize("body", [
    {"action": "seek"}, {"action": "volume"}, {"action": "shuffle"}, {"action": "repeat"}, {"action": "play_tracks"},
    {"action": "play_tracks", "track_ids": []}, {"action": "play_tracks", "track_ids": [1, 2], "start": 2},
    {"action": "volume", "volume": 1.5}, {"action": "seek", "position": -1}, {"action": "repeat", "repeat": "twice"},
    {"action": "format_disk"},
])
def test_a_command_that_makes_no_sense_is_refused(web, body) -> None:
    report(web.client)

    assert web.client.post(f"/api/remote/speakers/{A}/commands", json=body).status_code == 422
    assert report(web.client).json()["commands"] == []


def test_a_command_for_a_speaker_that_is_not_on_is_a_404_and_one_that_says_no_a_403(web) -> None:
    assert web.client.post(f"/api/remote/speakers/{B}/commands", json={"action": "pause"}).status_code == 404

    report(web.client, controllable=False)
    refused = web.client.post(f"/api/remote/speakers/{A}/commands", json={"action": "pause"})
    assert refused.status_code == 403 and "does not take orders" in refused.json()["detail"]


@pytest.mark.parametrize("speaker_id", ["short", "has space here", "x" * 65, "semi;colon-id"])
def test_a_speaker_id_that_is_not_one_is_refused(web, speaker_id) -> None:
    assert report(web.client, speaker_id).status_code in (404, 422)
    assert web.client.get("/api/remote/speakers").json()["items"] == []


@pytest.mark.parametrize("body", [{"name": ""}, {"name": "x" * 61}, {"kind": "toaster"}, {"state": {"volume": 2}}, {"state": {"queue": list(range(501))}}])
def test_a_report_that_makes_no_sense_is_refused(web, body) -> None:
    assert web.client.put(f"/api/remote/speakers/{A}", json={"name": "Living room", **body}).status_code == 422


def test_a_speaker_that_leaves_through_the_route_is_not_listed(web) -> None:
    report(web.client)
    assert web.client.delete(f"/api/remote/speakers/{A}").json() == {"ok": True}
    assert web.client.get("/api/remote/speakers").json()["items"] == []


def test_a_name_is_kept_without_the_spaces_around_it(web) -> None:
    report(web.client, name="  Desk  ")
    assert web.client.get("/api/remote/speakers").json()["items"][0]["name"] == "Desk"


def test_the_times_and_sizes_that_the_screens_and_the_guide_promise() -> None:
    # A button on the phone acts within about a second while Remote is open; a closed screen leaves the list in 15 s;
    # a command is never done more than 10 s late; a speaker nobody looks at asks every 5 s.
    assert (remote.FAST_EVERY, remote.SLOW_EVERY, remote.WATCHED_FOR) == (1.0, 5.0, 60.0)
    assert (remote.GONE_AFTER, remote.STALE_AFTER) == (15.0, 10.0)
    assert (remote.MAX_SPEAKERS, remote.MAX_WAITING) == (32, 20)


def test_how_long_ago_a_speaker_was_heard_is_said_to_a_tenth_of_a_second(hub, clock) -> None:
    say(hub)
    clock.now += 2.3

    assert hub.speakers()[0]["age"] == 2.3
