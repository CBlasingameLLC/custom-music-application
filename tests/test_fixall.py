"""Fix everything, the part that needs no job and no network (ingest/fixall.py): the steps and their order, what the plan says of each, and what a step wrote, told from the log of tag edits."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from musictoolkit.db.connection import connect
from musictoolkit.ingest import albumfix, fixall, namefill


@pytest.fixture
def conn(tmp_path: Path):
    connection = connect(tmp_path / "library.db")
    yield connection
    connection.close()


def names_fix(kind: str, *songs: int) -> namefill.Fix:
    return namefill.Fix(key=f"{kind}{songs}", folder="Folder", path=f"/music/{kind}{songs}", kind=kind, songs=len(songs), counts={}, rows=[], edits=[(song, {"title": "T"}) for song in songs])


def album_fix(kind: str, *songs: int) -> albumfix.Fix:
    return albumfix.Fix(
        key=f"{kind}{songs}", album="Album", artist="Artist", kind=kind, songs=len(songs), changed=len(songs), artist_set=0, album_set=0, disc_set=0, named=0, sources=[], folders=[], rows=[],
        edits=[(song, {"album": "Album"}) for song in songs],
    )


def left(name: str) -> albumfix.Left:
    return albumfix.Left(name, 2, "why")


def make_plan(names=(), albums=(), asks=(), lefts=(), **figures):
    figures = {"to_look_up": 0, "waiting": 0, "due": 0, "contact": True, **figures}
    return fixall.plan(
        names=namefill.Report(fixes=list(names)), albums=albumfix.Report(fixes=list(albums), left=list(lefts), ask_years=list(asks)), **figures
    )


def by_key(rows: list[dict]) -> dict[str, dict]:
    return {row["key"]: row for row in rows}


# ============================================================================================================================== the steps


def test_the_steps_are_six_in_the_order_in_which_each_helps_the_next() -> None:
    assert fixall.STEPS == ("names", "tags", "songalbums", "albums", "years", "tracklists")
    assert set(fixall.TITLES) == set(fixall.STEPS)


def test_the_steps_that_ask_musicbrainz_are_the_four_that_need_the_network() -> None:
    assert fixall.NETWORK == {"tags", "songalbums", "years", "tracklists"}


def test_the_step_that_writes_what_a_database_suggests_is_the_one_that_starts_unticked() -> None:
    assert fixall.SUGGESTED == {"songalbums"} and fixall.SUGGESTED <= set(fixall.STEPS)


def test_the_fixes_that_can_give_a_song_its_album_are_the_names_and_the_albums_that_are_joined_but_not_the_artists_or_the_years() -> None:
    assert fixall.REAL_ALBUM_KINDS == ("names", "join", "compilation")
    assert set(fixall.REAL_ALBUM_KINDS) <= set(albumfix.KINDS)


def test_what_the_names_say_for_sure_is_written_and_the_guesses_are_not() -> None:
    assert fixall.NAME_KINDS == ("titles", "details")
    assert "guesses" in namefill.KINDS


def test_every_kind_of_fix_albums_is_written_but_the_albums_that_the_history_suggests_and_the_titles_that_start_with_a_number() -> None:
    assert fixall.ALBUM_KINDS == ("artists", "join", "compilation", "years")
    assert fixall.LEFT_TO_FIX_ALBUMS == ("names", "titles")  # (a title that is there is replaced: a person sees each song with its title before and after, which only Fix albums shows)
    assert set(fixall.ALBUM_KINDS) | set(fixall.LEFT_TO_FIX_ALBUMS) == set(albumfix.KINDS) and not set(fixall.ALBUM_KINDS) & set(fixall.LEFT_TO_FIX_ALBUMS)
    assert "names" in albumfix.KINDS and "titles" in albumfix.KINDS


def test_a_match_of_musicbrainz_is_written_at_ninety_percent_as_fix_missing_tags_calls_good() -> None:
    assert fixall.GOOD_MATCH == 0.9


@pytest.mark.parametrize(
    ("questions", "expected"),
    [(-5, 0), (0, 0), (1, 1), (10, 1), (50, 1), (100, 2), (600, 12), (1000, 20), (1800, 36)],
)
def test_about_how_many_minutes_a_number_of_questions_take(questions: int, expected: int) -> None:
    assert fixall.minutes(questions) == expected


# ============================================================================================================================== the plan


def test_the_plan_has_a_row_for_each_step_in_the_order_they_run() -> None:
    rows = make_plan()

    assert [row["key"] for row in rows] == list(fixall.STEPS)
    assert [row["title"] for row in rows] == [fixall.TITLES[key] for key in fixall.STEPS]
    assert [row["network"] for row in rows] == [key in fixall.NETWORK for key in fixall.STEPS]


def test_with_nothing_to_do_no_step_has_work_and_none_takes_time() -> None:
    rows = make_plan()

    assert [row["work"] for row in rows] == [False] * 6
    assert [row["minutes"] for row in rows] == [0] * 6
    assert [row["available"] for row in rows] == [True] * 6 and [row["why"] for row in rows] == [""] * 6


def test_the_names_step_counts_only_what_the_names_say_for_sure() -> None:
    row = by_key(make_plan(names=[names_fix("titles", 1, 2), names_fix("details", 3), names_fix("guesses", 1, 4), names_fix("guesses", 5)]))["names"]

    assert (row["count"], row["songs"], row["guesses"], row["work"]) == (2, 3, 2, True)


def test_a_song_that_two_folders_of_names_write_to_is_one_song() -> None:
    row = by_key(make_plan(names=[names_fix("titles", 1, 2), names_fix("details", 2, 3)]))["names"]

    assert (row["count"], row["songs"]) == (2, 3)


def test_only_guesses_leave_the_names_step_nothing_to_do() -> None:
    row = by_key(make_plan(names=[names_fix("guesses", 1, 2)]))["names"]

    assert (row["count"], row["songs"], row["guesses"], row["work"]) == (0, 0, 1, False)


def test_the_albums_step_counts_each_kind_but_not_the_albums_the_history_suggests() -> None:
    fixes = [album_fix("artists", 1), album_fix("join", 2, 3), album_fix("join", 4), album_fix("compilation", 5, 6), album_fix("years", 7), album_fix("names", 8, 9)]

    row = by_key(make_plan(albums=fixes, lefts=[left("Odd"), left("Other")]))["albums"]

    assert row["kinds"] == {"artists": 1, "join": 2, "compilation": 1, "years": 1}
    assert (row["count"], row["songs"], row["left"], row["work"]) == (5, 7, 2, True)


def test_a_song_that_two_album_fixes_write_to_is_one_song() -> None:
    row = by_key(make_plan(albums=[album_fix("artists", 1, 2), album_fix("join", 2, 3)]))["albums"]

    assert (row["count"], row["songs"]) == (2, 3)


def test_the_albums_step_does_not_write_the_titles_that_start_with_a_number_but_says_how_many_songs_have_one() -> None:
    fixes = [album_fix("join", 2, 3), album_fix("titles", 3, 4, 5), album_fix("titles", 6), album_fix("years", 7)]

    row = by_key(make_plan(albums=fixes))["albums"]

    assert row["kinds"] == {"artists": 0, "join": 1, "compilation": 0, "years": 1}  # (no "titles" among what it writes)
    assert (row["count"], row["songs"], row["titles"], row["work"]) == (2, 3, 4, True)  # (the songs of the join and the year; four songs have a title that it leaves)


def test_a_library_that_only_has_titles_that_start_with_a_number_leaves_the_albums_step_nothing_to_do() -> None:
    row = by_key(make_plan(albums=[album_fix("titles", 1, 2), album_fix("titles", 3)]))["albums"]

    assert (row["count"], row["songs"], row["titles"], row["work"], row["kinds"]) == (0, 0, 3, False, {"artists": 0, "join": 0, "compilation": 0, "years": 0})


def test_the_albums_step_says_no_title_is_left_when_none_is() -> None:
    row = by_key(make_plan(albums=[album_fix("join", 1, 2)]))["albums"]

    assert row["titles"] == 0 and by_key(make_plan())["albums"]["titles"] == 0


def test_the_years_step_asks_about_each_album_once_however_its_songs_spell_it() -> None:
    asks = [("Alice In Chains", "Dirt"), ("alice in chains", "Dirt (2022 Remaster)"), ("Alice In Chains", "Facelift")]

    row = by_key(make_plan(asks=asks))["years"]

    assert (row["count"], row["questions"], row["work"]) == (2, 2, True)


def test_the_tags_step_looks_up_the_songs_that_have_no_tags_and_writes_the_matches_that_wait() -> None:
    row = by_key(make_plan(to_look_up=300, waiting=40))["tags"]

    assert (row["count"], row["waiting"], row["questions"], row["minutes"], row["work"]) == (300, 40, 300, 6, True)


def test_the_tags_step_has_work_when_matches_wait_even_if_no_song_is_to_be_looked_up() -> None:
    row = by_key(make_plan(waiting=3))["tags"]

    assert (row["count"], row["waiting"], row["questions"], row["minutes"], row["work"]) == (0, 3, 0, 0, True)


def test_the_songalbums_step_asks_about_the_songs_that_have_lost_their_album_and_writes_the_albums_it_already_knows() -> None:
    row = by_key(make_plan(lost_asks=700, lost_named=40))["songalbums"]

    assert (row["count"], row["waiting"], row["questions"], row["minutes"], row["work"], row["suggested"]) == (700, 40, 700, 14, True, True)


def test_the_songalbums_step_has_work_when_albums_are_known_even_if_no_song_is_to_be_asked() -> None:
    row = by_key(make_plan(lost_named=3))["songalbums"]

    assert (row["count"], row["waiting"], row["questions"], row["minutes"], row["work"]) == (0, 3, 0, 0, True)


def test_the_songalbums_step_has_nothing_to_do_when_no_song_has_lost_its_album() -> None:
    row = by_key(make_plan())["songalbums"]

    assert (row["count"], row["waiting"], row["questions"], row["work"]) == (0, 0, 0, False)


def test_only_the_step_that_writes_what_a_database_suggests_is_told_to_start_unticked() -> None:
    assert {row["key"] for row in make_plan() if row["suggested"]} == {"songalbums"}


def test_the_tracklists_step_asks_about_the_albums_that_were_not_asked_about() -> None:
    row = by_key(make_plan(due=250))["tracklists"]

    assert (row["count"], row["questions"], row["minutes"], row["work"]) == (250, 250, 5, True)


def test_the_years_step_takes_a_minute_for_a_few_albums_and_the_names_step_none() -> None:
    rows = by_key(make_plan(names=[names_fix("titles", 1)], asks=[("A", "B")]))

    assert (rows["years"]["minutes"], rows["names"]["minutes"], rows["names"]["questions"]) == (1, 0, 0)


def test_without_the_contact_address_the_steps_that_ask_musicbrainz_are_not_available_and_say_why() -> None:
    rows = by_key(make_plan(names=[names_fix("titles", 1)], to_look_up=2, due=2, lost_asks=2, asks=[("A", "B")], contact=False))

    assert [rows[key]["available"] for key in fixall.STEPS] == [True, False, False, True, False, False]
    assert rows["tags"]["why"] == rows["songalbums"]["why"] == rows["years"]["why"] == rows["tracklists"]["why"] == fixall.NEEDS_CONTACT
    assert rows["names"]["why"] == rows["albums"]["why"] == ""
    assert "contact email" in fixall.NEEDS_CONTACT and "Settings" in fixall.NEEDS_CONTACT


def test_a_step_that_cannot_be_run_still_says_how_long_it_would_take() -> None:  # (the page decides what to show: the reason, until the address is given)
    rows = by_key(make_plan(to_look_up=300, due=250, lost_asks=700, asks=[("A", "B")], contact=False))

    assert [(rows[key]["available"], rows[key]["questions"], rows[key]["minutes"]) for key in ("tags", "songalbums", "years", "tracklists")] == [
        (False, 300, 6), (False, 700, 14), (False, 1, 1), (False, 250, 5)
    ]


def test_with_the_contact_address_every_step_is_available() -> None:
    assert [row["available"] for row in make_plan(to_look_up=2, due=2, lost_asks=2, asks=[("A", "B")])] == [True] * 6


# ============================================================================================================================== what a step wrote


def log(conn, track: int, batch: str) -> None:
    conn.execute("INSERT INTO tag_edits (batch_id, track_id, before_json, after_json, edited_at) VALUES (?, ?, '{}', '{}', '2026-12-01T00:00:00')", (batch, track))
    conn.commit()


def test_the_mark_is_where_the_log_is_and_zero_when_it_is_empty(conn) -> None:
    assert fixall.mark(conn) == 0

    log(conn, 1, "b1")
    log(conn, 2, "b1")

    assert fixall.mark(conn) == 2


def test_what_was_written_after_the_mark_is_told_by_the_songs_and_the_batches(conn) -> None:
    log(conn, 1, "old")
    since = fixall.mark(conn)
    log(conn, 2, "first")
    log(conn, 3, "first")
    log(conn, 2, "second")

    assert fixall.written_since(conn, since) == (2, ["first", "second"])


def test_nothing_written_after_the_mark_is_no_songs_and_no_batches(conn) -> None:
    log(conn, 1, "old")

    assert fixall.written_since(conn, fixall.mark(conn)) == (0, [])


def test_a_song_written_in_two_batches_is_one_song_and_the_batches_are_in_the_order_they_were_written(conn) -> None:
    since = fixall.mark(conn)
    log(conn, 7, "b")
    log(conn, 7, "a")
    log(conn, 8, "b")

    assert fixall.written_since(conn, since) == (2, ["b", "a"])


# ============================================================================================================================== what a run keeps


def test_a_step_result_says_what_the_step_did() -> None:
    result = fixall.step_result("albums", "partial", songs=4, batches=["x"], detail={"edited": 3}, note="one file is read only")

    assert result == {"key": "albums", "title": "Albums and artists", "status": "partial", "songs": 4, "batches": ["x"], "detail": {"edited": 3}, "note": "one file is read only"}


def test_a_step_result_with_nothing_said_is_empty() -> None:
    assert fixall.step_result("names", "done") == {"key": "names", "title": "Names from file names", "status": "done", "songs": 0, "batches": [], "detail": {}, "note": ""}


def test_a_step_result_is_a_copy_of_what_it_is_given() -> None:
    batches, detail = ["x"], {"edited": 1}

    result = fixall.step_result("names", "done", batches=batches, detail=detail)
    batches.append("y")
    detail["edited"] = 2

    assert result["batches"] == ["x"] and result["detail"] == {"edited": 1}


@pytest.mark.parametrize(("key", "status"), [("other", "done"), ("names", "finished"), ("names", "")])
def test_a_step_that_is_not_one_or_a_status_that_is_not_one_is_refused(key: str, status: str) -> None:
    with pytest.raises(AssertionError):
        fixall.step_result(key, status)


def test_a_run_that_has_begun_has_the_steps_it_will_do_and_none_done() -> None:
    run = fixall.started(["names", "albums"])

    assert run["chosen"] == ["names", "albums"] and run["steps"] == [] and run["finished_at"] is None and run["cancelled"] is False
    assert run["started_at"].endswith("+00:00") and len(run["started_at"]) == len("2026-12-03T22:10:00+00:00")


def test_a_run_that_is_finished_says_when_and_keeps_the_rest() -> None:
    run = fixall.started(["names"])
    run["steps"].append(fixall.step_result("names", "done"))

    done = fixall.finished(run)

    assert done["finished_at"] and done["steps"] == run["steps"] and done["chosen"] == ["names"] and run["finished_at"] is None


def test_there_is_no_last_run_before_there_is_one(conn) -> None:
    assert fixall.recall(conn) is None


def test_the_last_run_is_kept_and_the_next_one_takes_its_place(conn) -> None:
    fixall.remember(conn, {"started_at": "a", "steps": []})
    fixall.remember(conn, {"started_at": "b", "steps": []})

    assert fixall.recall(conn)["started_at"] == "b"
    assert conn.execute("SELECT COUNT(*) FROM kv WHERE key = 'fixall.last'").fetchone()[0] == 1


def test_the_batches_of_the_last_run_that_can_still_be_undone_are_told_with_their_songs(conn) -> None:
    log(conn, 1, "kept")
    log(conn, 2, "kept")
    log(conn, 3, "other")
    run = {"started_at": "a", "steps": [fixall.step_result("names", "done", batches=["kept", "gone"]), fixall.step_result("albums", "done", batches=["other"]), fixall.step_result("years", "done")]}
    fixall.remember(conn, run)

    last = fixall.recall(conn)

    assert [step["batches"] for step in last["steps"]] == [[{"batch_id": "kept", "tracks": 2}], [{"batch_id": "other", "tracks": 1}], []]
    assert [step["key"] for step in last["steps"]] == ["names", "albums", "years"]


def test_an_undone_batch_is_no_longer_one_that_can_be_undone(conn) -> None:
    log(conn, 1, "b")
    fixall.remember(conn, {"steps": [fixall.step_result("names", "done", batches=["b"])]})
    conn.execute("DELETE FROM tag_edits WHERE batch_id = 'b'")
    conn.commit()

    assert fixall.recall(conn)["steps"][0]["batches"] == []


@pytest.mark.parametrize("value", ["not json", "[1, 2]", '"text"', "null", "7"])
def test_a_last_run_that_cannot_be_read_is_no_last_run(conn, value: str) -> None:
    conn.execute("INSERT INTO kv (key, value) VALUES ('fixall.last', ?)", (value,))
    conn.commit()

    assert fixall.recall(conn) is None


def test_a_last_run_with_steps_missing_or_without_batches_is_read_as_far_as_it_goes(conn) -> None:
    conn.execute("INSERT INTO kv (key, value) VALUES ('fixall.last', ?)", (json.dumps({"started_at": "a"}),))
    conn.commit()
    assert fixall.recall(conn) == {"started_at": "a", "steps": []}

    conn.execute("UPDATE kv SET value = ? WHERE key = 'fixall.last'", (json.dumps({"steps": [{"key": "names"}]}),))
    conn.commit()
    assert fixall.recall(conn) == {"steps": [{"key": "names", "batches": []}]}


# ------------------------------------------------------------------------------------------- the albums cut into pieces: a suggestion


class _Cut:
    def __init__(self, artist: str, now: int, after: int) -> None:
        self.artist, self.albums_now, self.albums_after, self.saved = artist, now, after, now - after


def test_the_albums_cut_into_pieces_are_counted_and_the_first_five_artists_named() -> None:
    cut = [_Cut(f"Composer {n}", 20 - n, 2) for n in range(7)]

    found = fixall.pieces(cut)

    assert found["artists"] == 7 and found["saved"] == sum(18 - n for n in range(7))
    assert found["top"] == [{"artist": f"Composer {n}", "albums_now": 20 - n, "albums_after": 2} for n in range(fixall.PIECES_SHOWN)]
    assert fixall.PIECES_SHOWN == 5


def test_no_albums_cut_into_pieces_is_nothing_to_suggest() -> None:
    assert fixall.pieces([]) == {"artists": 0, "saved": 0, "top": []}
