"""What Settings, Update says (static/js/updaterows.js, run under node: it has no imports): the card made from what the app knows and what the page has done, one case for each
thing it can say, and the commands it shows for putting the updater on a server (which are the guide's)."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from musictoolkit import __version__
from musictoolkit.web.app import STATIC_DIR

NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="node is not installed")

HARNESS = r"""
import fs from 'node:fs';
const source = fs.readFileSync(process.argv[2], 'utf8');
const { ago, setupCommands, updateCard, FRESH_FOR, WAITING_FOR, STARTING_FOR } = await import('data:text/javascript,' + encodeURIComponent(source));
const NOW = 1800000000;
const latest = { tag: 'v0.24.0', version: '0.24.0', published: new Date((NOW - 2 * 86400) * 1000).toISOString().replace(/\.\d+Z$/, 'Z'), url: 'https://github.com/x/y/releases/tag/v0.24.0' };
const base = { version: '0.23.0', supported: true, installed: true, latest, newer: true, looked: NOW - 600, looking: false, problem: null, pending: null, report: null, busy: null, now: NOW };
const report = (state, more = {}) => ({ state, tag: 'v0.24.0', from: '0.23.0', to: '0.24.0', step: null, message: null, reason: null, detail: [], notes: [], step_number: null, steps: null, started: NOW - 120, finished: NOW - 60, updated: NOW - 60, ...more });
const out = {};

out.ago = Object.fromEntries([0, 89, 90, 3599, 3600, 86399, 86400, 172799, 172800, 400000].map((s) => [s, ago(s)]));
out.constants = { FRESH_FOR, WAITING_FOR, STARTING_FOR };
out.setup = setupCommands('0.23.0');
out.guide_setup = setupCommands(process.argv[3]);  // (for the version of this program: the guide has to say it)

out.none = updateCard(null);
out.unsupported = updateCard({ ...base, supported: false, installed: false });

out.not_installed = updateCard({ ...base, installed: false });
out.not_installed_looking = updateCard({ ...base, installed: false, latest: null, newer: false, looking: true });
out.not_installed_looking_known = updateCard({ ...base, installed: false, looking: true });
out.not_installed_current = updateCard({ ...base, installed: false, newer: false, latest: { ...latest, version: '0.23.0' } });

out.pending_young = updateCard({ ...base, pending: NOW - 5 });
out.pending_29 = updateCard({ ...base, pending: NOW - 29 });
out.pending_30 = updateCard({ ...base, pending: NOW - 30 });
out.pending_no_latest = updateCard({ ...base, pending: NOW - 5, latest: null, newer: false });

const running = (more, page) => updateCard({ ...base, report: report('running', { step: 'Installing version 0.24.0', step_number: 7, steps: 8, ...more }) }, page);
out.running = running();
out.running_restarting = running({}, { restarting: true });
out.running_no_step = running({ step_number: null, steps: null, step: null, to: null });
out.running_step_one = running({ step_number: 1, steps: 8, step: 'Checking' });
out.running_no_steps_count = running({ steps: null });

out.silent = updateCard({ ...base, report: report('silent', { step: 'Installing version 0.24.0' }) });
out.silent_nothing = updateCard({ ...base, report: report('silent', { step: null }) });

out.asked_just = updateCard(base, { asked: NOW - 3 });
out.asked_19 = updateCard(base, { asked: NOW - 19 });
out.asked_20 = updateCard(base, { asked: NOW - 20 });
out.asked_old_report = updateCard({ ...base, report: report('done', { started: NOW - 5000, finished: NOW - 4000 }) }, { asked: NOW - 3 });
out.asked_report_after = updateCard({ ...base, version: '0.24.0', report: report('done', { started: NOW - 2, finished: NOW - 1 }) }, { asked: NOW - 3 });
out.asked_report_at_asked = updateCard({ ...base, version: '0.24.0', report: report('done', { started: NOW - 3, finished: NOW - 1 }) }, { asked: NOW - 3 });

const done = { ...base, version: '0.24.0', newer: false, latest: { ...latest }, report: report('done', { from: '0.23.0', to: '0.24.0', finished: NOW - 3000, notes: ['musictoolkit-update could not be refreshed (Permission denied).'] }) };
out.done = updateCard(done);
out.done_saw = updateCard(done, { saw: true });
out.done_asked = updateCard({ ...done, report: { ...done.report, started: NOW - 100 } }, { asked: NOW - 150 });
out.done_just = updateCard({ ...done, report: { ...done.report, finished: NOW - 10 } });
out.done_no_from_said = updateCard({ ...done, report: { ...done.report, from: null } });
out.done_other_version = updateCard({ ...done, version: '0.25.0' });
out.done_old = updateCard({ ...done, report: { ...done.report, finished: NOW - FRESH_FOR } });
out.done_just_fresh = updateCard({ ...done, report: { ...done.report, finished: NOW - FRESH_FOR + 1 } });
out.done_no_from = updateCard({ ...done, report: { ...done.report, from: null, finished: null, updated: null } , });
out.done_only_updated = updateCard({ ...done, report: { ...done.report, finished: null, updated: NOW - 100 } });

const failed = (state, more = {}) => ({ ...base, report: report(state, { message: 'Version 0.24.0 could not be installed.', detail: ['ERROR: no space', 'left on device'], notes: ['a note'], ...more }) });
out.refused = updateCard(failed('refused'));
out.rolled_back = updateCard(failed('rolled-back'));
out.broken = updateCard(failed('broken'));
out.refused_old = updateCard(failed('refused', { finished: NOW - FRESH_FOR - 1 }));
out.refused_mine_old = updateCard(failed('refused', { started: NOW - 10, finished: NOW - FRESH_FOR - 1 }), { asked: NOW - 20 });
out.unknown = updateCard({ ...base, report: { state: 'unknown', message: 'What the updater said could not be read.' } });
out.unknown_asked = updateCard({ ...base, report: { state: 'unknown', message: 'What the updater said could not be read.' } }, { asked: NOW - 100 });

out.looking = updateCard({ ...base, latest: null, newer: false, looked: null, looking: true });
out.looking_with_latest = updateCard({ ...base, looking: true });
out.problem = updateCard({ ...base, latest: null, newer: false, looked: NOW - 5, problem: 'GitHub is busy right now. Try again in a little while.' });
out.never = updateCard({ ...base, latest: null, newer: false, looked: null });
out.available = updateCard(base);
out.available_busy = updateCard({ ...base, busy: 'A Jam is running.' });
out.available_problem = updateCard({ ...base, problem: 'GitHub is busy right now.' });
out.available_no_date = updateCard({ ...base, latest: { ...latest, published: null } });
out.available_future = updateCard({ ...base, latest: { ...latest, published: new Date((NOW + 500) * 1000).toISOString() } });
out.current = updateCard({ ...base, newer: false, latest: { ...latest, version: '0.23.0' } });
out.current_problem = updateCard({ ...base, newer: false, problem: 'GitHub is busy right now.' });
out.current_not_looked = updateCard({ ...base, newer: false, looked: null });

console.log(JSON.stringify(out));
"""


@pytest.fixture(scope="module")
def card(tmp_path_factory: pytest.TempPathFactory) -> dict:
    harness = tmp_path_factory.mktemp("updaterows") / "harness.mjs"
    harness.write_text(HARNESS, encoding="utf-8")
    done = subprocess.run([NODE or "node", str(harness), str(STATIC_DIR / "js" / "updaterows.js"), __version__], capture_output=True, encoding="utf-8", timeout=60, check=False)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def says(card: dict) -> list[str]:
    """Every word of a card: its headlines and lines."""
    return [text for block in card["blocks"] for text in [block["headline"], *block["lines"]]]


def tones(card: dict) -> list[str]:
    return [block["tone"] for block in card["blocks"]]


# ============================================================================================================================== the pieces


def test_a_time_ago_is_said_in_the_biggest_unit_that_fits(card: dict) -> None:
    assert card["ago"] == {
        "0": "just now", "89": "just now", "90": "1 min ago", "3599": "59 min ago", "3600": "1 h ago", "86399": "23 h ago", "86400": "1 day ago", "172799": "1 day ago",
        "172800": "2 days ago", "400000": "4 days ago",
    }


def test_the_times_of_the_card_are_the_ones_the_server_checks_with(card: dict) -> None:
    assert card["constants"] == {"FRESH_FOR": 21600, "WAITING_FOR": 30, "STARTING_FOR": 20}


def test_the_commands_for_the_updater_are_the_guides_for_the_version_this_server_is(card: dict) -> None:
    guide = (Path(__file__).resolve().parent.parent / "packaging" / "linux" / "README.md").read_text(encoding="utf-8")

    assert card["guide_setup"] in guide
    assert f"git checkout v{__version__}\n" in card["guide_setup"] and "git checkout v0.23.0\n" in card["setup"] and "sudo systemctl daemon-reload && sudo systemctl enable --now musictoolkit-update.path" in card["setup"]
    assert card["setup"].count("sudo") == 4 and card["guide_setup"].count("sudo") == 4  # (two installs, the reload, the enable)


def test_the_commands_in_the_guide_are_for_the_version_of_the_program_that_has_them() -> None:
    guide = (Path(__file__).resolve().parent.parent / "packaging" / "linux" / "README.md").read_text(encoding="utf-8")
    block = guide.split("## Update from the app (0.23.0)\n", 1)[1].split("```bash\n", 1)[1].split("\n```", 1)[0]

    assert f"git checkout v{__version__}\n" in block and block.splitlines()[0].startswith("cd ~/custom-music-application")


# ============================================================================================================================== no card, and the card of a server with no updater


def test_a_server_that_cannot_update_itself_has_no_card_and_neither_has_a_page_that_has_not_been_told_yet(card: dict) -> None:
    for name in ("none", "unsupported"):
        assert card[name]["show"] is False and card[name]["blocks"] == [] and card[name]["button"] is None and card[name]["active"] is False and card[name]["check"] is False


def test_a_server_without_the_updater_says_so_and_how_to_get_it_and_has_no_button(card: dict) -> None:
    shown = card["not_installed"]

    assert shown["show"] is True and tones(shown) == ["info"] and shown["button"] is None and shown["check"] is True and shown["active"] is False
    assert shown["blocks"][0]["headline"] == "This server cannot update itself yet."
    assert shown["blocks"][0]["lines"][0] == "Version 0.24.0 is out (this server has 0.23.0)."
    assert "installed once with the commands below" in shown["blocks"][0]["lines"][1] and "puts the old version back" in shown["blocks"][0]["lines"][1]
    assert shown["setup"] == card["setup"]


def test_a_server_without_the_updater_goes_on_asking_while_it_looks_for_a_new_version_and_stops_when_it_knows(card: dict) -> None:
    assert card["not_installed_looking"]["active"] is True
    assert card["not_installed_looking_known"]["active"] is False and card["not_installed"]["active"] is False


def test_a_server_without_the_updater_that_has_the_latest_version_does_not_say_one_is_out(card: dict) -> None:
    assert card["not_installed_current"]["blocks"][0]["lines"][0].startswith("It needs a small program")


# ============================================================================================================================== a request that waits


def test_a_request_that_waits_says_what_was_asked_and_asks_again_quickly(card: dict) -> None:
    shown = card["pending_young"]

    assert tones(shown) == ["busy"] and shown["active"] is True and shown["button"] is None and shown["withdraw"] is False and shown["check"] is False
    assert says(shown) == ["Asked the server to update to 0.24.0. Waiting for the updater to start…"]


def test_a_request_that_has_waited_half_a_minute_says_the_updater_has_not_started_and_can_be_taken_back(card: dict) -> None:
    assert card["pending_29"]["withdraw"] is False and len(says(card["pending_29"])) == 1
    shown = card["pending_30"]
    assert shown["withdraw"] is True and shown["active"] is True
    assert "The updater has not started." in says(shown)[1] and "systemctl status musictoolkit-update.path" in says(shown)[1]


def test_a_request_is_told_without_a_version_when_none_is_known(card: dict) -> None:
    assert says(card["pending_no_latest"]) == ["Asked the server to update. Waiting for the updater to start…"]


# ============================================================================================================================== an update that is going on


def test_an_update_that_is_going_on_says_which_step_and_shows_how_far_and_that_the_computer_must_stay_on(card: dict) -> None:
    shown = card["running"]

    assert tones(shown) == ["busy"] and shown["active"] is True and shown["button"] is None and shown["check"] is False and shown["withdraw"] is False
    assert says(shown) == ["Updating to 0.24.0: step 7 of 8", "Installing version 0.24.0", "The music stops for about a minute. Do not switch the computer off."]
    assert shown["progress"] == {"done": 6.5, "total": 8}


def test_the_first_step_has_a_bar_that_has_begun_and_the_last_one_a_bar_that_is_not_full(card: dict) -> None:
    assert card["running_step_one"]["progress"] == {"done": 0.5, "total": 8}
    assert card["running"]["progress"]["done"] < card["running"]["progress"]["total"]


def test_a_server_that_does_not_answer_while_it_updates_is_said_to_be_restarting_and_the_page_goes_on_asking(card: dict) -> None:
    shown = card["running_restarting"]

    assert tones(shown) == ["busy"] and shown["active"] is True
    assert says(shown) == [
        "Updating to 0.24.0: the server is restarting", "This page asks again every few seconds, and shows how it ended as soon as the server answers.", "Do not switch the computer off.",
    ]
    assert shown["progress"] == {"done": 6.5, "total": 8}


def test_a_run_that_has_said_no_step_is_still_an_update_that_is_going_on(card: dict) -> None:
    shown = card["running_no_step"]

    assert says(shown) == ["Updating", "The music stops for about a minute. Do not switch the computer off."] and shown["progress"] is None and shown["active"] is True


def test_a_run_that_does_not_say_how_many_steps_there_are_is_told_as_of_eight(card: dict) -> None:
    assert card["running_no_steps_count"]["blocks"][0]["headline"] == "Updating to 0.24.0: step 7 of 8" and card["running_no_steps_count"]["progress"] is None


def test_a_run_that_has_gone_silent_is_said_to_have_and_says_where_to_look(card: dict) -> None:
    shown = card["silent"]

    assert tones(shown) == ["bad"] and shown["active"] is False and shown["check"] is True and shown["button"] is None
    assert says(shown)[0] == "The updater has said nothing for a long time."
    assert says(shown)[1] == "The last thing it said: Installing version 0.24.0."
    assert "switched off in the middle of an update" in says(shown)[2] and "journalctl -u musictoolkit-update" in says(shown)[2]
    assert "The last thing it said: nothing." in says(card["silent_nothing"])


# ============================================================================================================================== a request that was taken


def test_a_request_that_was_just_made_says_the_updater_is_starting(card: dict) -> None:
    for name in ("asked_just", "asked_19"):
        shown = card[name]
        assert tones(shown) == ["busy"] and shown["active"] is True and says(shown) == ["Asked the server to update to 0.24.0. The updater is starting…"], name
    assert card["asked_old_report"]["blocks"][0]["tone"] == "busy"  # (what an update before this one said is not what this one says)


def test_a_request_that_was_taken_and_has_not_been_answered_in_twenty_seconds_says_so_and_where_to_look(card: dict) -> None:
    shown = card["asked_20"]

    assert tones(shown)[0] == "bad" and shown["active"] is False
    assert says(shown)[:2] == ["The updater took the request and has not said anything.", "On the server, `journalctl -u musictoolkit-update` says what it did (Linux guide, When something is wrong)."]
    assert shown["button"] is not None and shown["check"] is True  # (and the page goes on to say what there is to update to)


def test_a_report_that_began_after_the_request_is_the_answer_to_it(card: dict) -> None:
    for name in ("asked_report_after", "asked_report_at_asked"):
        shown = card[name]
        assert tones(shown)[0] == "ok" and shown["blocks"][0]["headline"].startswith("Updated from 0.23.0 to 0.24.0"), name


# ============================================================================================================================== how an update ended


def test_an_update_that_worked_says_from_where_to_where_and_how_long_ago_and_what_could_not_be_refreshed(card: dict) -> None:
    shown = card["done"]

    assert tones(shown) == ["ok", "ok"] and shown["blocks"][0]["headline"] == "Updated from 0.23.0 to 0.24.0 (50 min ago)."
    assert shown["blocks"][0]["lines"] == ["musictoolkit-update could not be refreshed (Permission denied)."]
    assert card["done_just"]["blocks"][0]["headline"] == "Updated from 0.23.0 to 0.24.0 (just now)."


def test_an_update_that_worked_is_a_reason_to_load_the_page_again_only_when_this_page_waited_for_it(card: dict) -> None:
    assert card["done"]["reload"] is False  # (opened later: it already is the new page)
    assert card["done_saw"]["reload"] is True  # (it saw the update going on)
    assert card["done_asked"]["reload"] is True  # (it asked for it)


def test_an_update_from_a_version_that_is_not_said_is_told_from_the_version_before(card: dict) -> None:
    assert card["done_no_from_said"]["blocks"][0]["headline"] == "Updated from the version before to 0.24.0 (50 min ago)."


def test_an_update_to_another_version_than_the_one_that_runs_is_not_said(card: dict) -> None:
    assert says(card["done_other_version"]) == ["This server has the latest version (0.25.0). Looked 10 min ago."]
    assert card["done_other_version"]["reload"] is False


def test_how_an_update_ended_is_said_for_six_hours_and_not_longer(card: dict) -> None:
    assert not any(block["headline"].startswith("Updated") for block in card["done_old"]["blocks"])
    assert card["done_just_fresh"]["blocks"][0]["headline"].startswith("Updated from 0.23.0 to 0.24.0 (5 h ago)")


def test_an_update_that_has_no_end_time_is_dated_by_its_last_word_and_one_with_no_time_at_all_is_not_said(card: dict) -> None:
    assert card["done_only_updated"]["blocks"][0]["headline"] == "Updated from 0.23.0 to 0.24.0 (1 min ago)."
    assert not any(block["headline"].startswith("Updated") for block in card["done_no_from"]["blocks"])


def test_an_update_that_did_not_happen_says_why_in_the_words_of_the_updater_and_what_it_said(card: dict) -> None:
    shown = card["refused"]

    assert tones(shown)[0] == "bad" and shown["blocks"][0]["headline"] == "The update did not happen."
    assert shown["blocks"][0]["lines"] == ["Version 0.24.0 could not be installed.", "ERROR: no space", "left on device"]
    assert shown["button"] is not None and shown["button"]["version"] == "0.24.0"  # (and it can be tried again)


def test_an_update_that_did_not_work_says_the_old_version_was_put_back_and_what_there_is_to_say(card: dict) -> None:
    shown = card["rolled_back"]

    assert tones(shown)[0] == "bad" and shown["blocks"][0]["headline"] == "The update did not work, and the old version was put back."
    assert shown["blocks"][0]["lines"] == ["Version 0.24.0 could not be installed.", "ERROR: no space", "left on device", "a note"]


def test_an_update_that_left_the_server_broken_says_so_and_does_not_offer_what_the_notes_would(card: dict) -> None:
    shown = card["broken"]

    assert tones(shown)[0] == "bad" and shown["blocks"][0]["headline"] == "The update failed, and the server may not be running."
    assert shown["blocks"][0]["lines"] == ["Version 0.24.0 could not be installed.", "ERROR: no space", "left on device"]


def test_an_old_failure_is_not_said_and_one_that_was_asked_for_by_this_page_is_said_whatever_its_age(card: dict) -> None:
    assert not any(block["headline"] == "The update did not happen." for block in card["refused_old"]["blocks"])
    assert card["refused_mine_old"]["blocks"][0]["headline"] == "The update did not happen."


def test_a_report_that_could_not_be_read_is_said_only_to_the_page_that_asked(card: dict) -> None:
    assert not any(block["headline"].startswith("The updater's last report") for block in card["unknown"]["blocks"])
    assert card["unknown_asked"]["blocks"][0]["tone"] != "ok"


# ============================================================================================================================== nothing going on


def test_a_look_that_is_going_on_is_said_and_asked_after(card: dict) -> None:
    shown = card["looking"]

    assert says(shown) == ["Looking for a new version…"] and shown["active"] is True and shown["check"] is True and shown["button"] is None
    assert card["looking_with_latest"]["active"] is False  # (there is something to show already)


def test_a_look_that_failed_with_nothing_known_says_why(card: dict) -> None:
    shown = card["problem"]

    assert tones(shown) == ["info"] and says(shown) == ["Could not look for a new version.", "GitHub is busy right now. Try again in a little while."] and shown["button"] is None


def test_before_anything_has_been_looked_for_the_card_says_so(card: dict) -> None:
    assert says(card["never"]) == ["Not looked for a new version yet."] and card["never"]["check"] is True


def test_a_newer_version_is_offered_with_what_it_is_and_what_the_update_does_and_a_link_to_it(card: dict) -> None:
    shown = card["available"]

    assert tones(shown) == ["info"] and shown["check"] is True and shown["active"] is False and shown["link"] == "https://github.com/x/y/releases/tag/v0.24.0"
    assert says(shown) == [
        "Version 0.24.0 is available (this server has 0.23.0).", "Released 2 days ago.",
        "The music stops for about a minute while it updates. The database is copied first, and the old version is put back if the new one does not start.",
    ]
    assert shown["button"] == {"version": "0.24.0", "label": "Update to 0.24.0", "disabled": None}


def test_the_button_is_off_while_the_app_is_busy_and_says_why(card: dict) -> None:
    assert card["available_busy"]["button"] == {"version": "0.24.0", "label": "Update to 0.24.0", "disabled": "A Jam is running."}


def test_a_release_with_no_date_or_a_date_in_the_future_has_no_line_about_when(card: dict) -> None:
    for name in ("available_no_date", "available_future"):
        assert not any(line.startswith("Released") for line in says(card[name])), name


def test_a_failed_look_is_told_beside_what_was_known_and_does_not_hide_it(card: dict) -> None:
    assert says(card["available_problem"])[-1] == "The last look for a new version did not work: GitHub is busy right now." and card["available_problem"]["button"] is not None
    assert says(card["current_problem"])[-1] == "The last look for a new version did not work: GitHub is busy right now." and card["current_problem"]["button"] is None


def test_a_server_that_has_the_latest_version_says_so_and_when_it_looked(card: dict) -> None:
    shown = card["current"]

    assert tones(shown) == ["ok"] and says(shown) == ["This server has the latest version (0.23.0). Looked 10 min ago."] and shown["button"] is None and shown["link"] is None
    assert says(card["current_not_looked"]) == ["This server has the latest version (0.23.0)."]
