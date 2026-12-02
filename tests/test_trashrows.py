"""What Add music says about the trash (static/js/trashrows.js, run under node: it has no imports)."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from musictoolkit.web.app import STATIC_DIR

NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="node is not installed")

HARNESS = r"""
import fs from 'node:fs';
const source = fs.readFileSync(process.argv[2], 'utf8');
const m = await import('data:text/javascript,' + encodeURIComponent(source));
const bytes = (n) => `${n} B`;
const trash = (more = {}) => ({ folders: ['.Trash-999'], bytes: 1250, files: 2, partial: false, ...more });
const out = {};
out.worth = [null, undefined, {}, trash({ bytes: 0 }), trash({ bytes: 1 }), trash()].map(m.worthTelling);
out.line = [trash(), trash({ files: 1 }), trash({ partial: true, files: 50000, bytes: 123456789 }), trash({ files: 1500 })].map((t) => m.trashLine(t, bytes));
out.confirm = [trash(), trash({ partial: true })].map((t) => m.confirmText(t, bytes));
const done = (more) => m.doneLine({ removed: 3, freed: 1262, problems: [], problems_total: 0, ...more }, bytes);
out.done = [done({}), done({ removed: 1 }), done({ problems_total: 1 }), done({ problems_total: 4 }), done({ removed: 0, freed: 0 }), done({ removed: 0, freed: 0, problems_total: 2 }), done({ removed: 1500 })];
out.problem = m.problemLine({ name: '.Trash-1000/files/x.zip', error: 'Permission denied' });
out.task = [{ freed: 1262, problems_total: 0 }, { freed: 1262, problems_total: 1 }, { freed: 0, problems_total: 3 }, {}].map((r) => m.taskLine(r, bytes));
console.log(JSON.stringify(out));
"""


@pytest.fixture(scope="module")
def said(tmp_path_factory: pytest.TempPathFactory) -> dict:
    harness = tmp_path_factory.mktemp("trashrows") / "harness.mjs"
    harness.write_text(HARNESS, encoding="utf-8")
    done = subprocess.run([NODE or "node", str(harness), str(STATIC_DIR / "js" / "trashrows.js")], capture_output=True, encoding="utf-8", timeout=60, check=False)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_a_trash_is_worth_a_line_only_when_it_holds_something(said: dict) -> None:
    assert said["worth"] == [False, False, False, False, True, True]


def test_the_page_says_what_the_trash_holds_and_that_it_takes_that_room(said: dict) -> None:
    line = said["line"]
    tail = "A zip that was unpacked and moved there keeps taking that room until the trash is emptied."
    assert line[0] == f"The trash of this drive holds 1250 B in 2 files. {tail}"
    assert line[1] == f"The trash of this drive holds 1250 B in 1 file. {tail}"
    assert line[2] == f"The trash of this drive holds 123456789 B or more in 50,000 files. {tail}"
    assert line[3] == f"The trash of this drive holds 1250 B in 1,500 files. {tail}"


def test_the_question_before_it_is_emptied_says_it_is_for_good_and_that_the_music_is_not_touched(said: dict) -> None:
    one, more = said["confirm"]
    assert one == {
        "title": "Empty the trash?",
        "message": "Everything in the trash of this drive (1250 B in 2 files) is deleted for good: it cannot be got back. Your music folders are not touched.",
        "confirm": "Empty the trash",
    }
    assert "(1250 B or more in 2 files)" in more["message"]


def test_what_was_done_is_said_in_a_line(said: dict) -> None:
    done = said["done"]
    assert done[0] == "Emptied the trash: 1262 B given back (3 files)."
    assert done[1] == "Emptied the trash: 1262 B given back (1 file)."
    assert done[2] == "Emptied the trash: 1262 B given back (3 files). 1 thing could not be removed."
    assert done[3] == "Emptied the trash: 1262 B given back (3 files). 4 things could not be removed."
    assert done[4] == "The trash was already empty."
    assert done[5] == "Emptied the trash: 0 B given back (0 files). 2 things could not be removed."
    assert done[6] == "Emptied the trash: 1262 B given back (1,500 files)."


def test_a_thing_that_could_not_be_removed_is_told_with_its_reason(said: dict) -> None:
    assert said["problem"] == ".Trash-1000/files/x.zip: Permission denied"


def test_the_task_list_says_how_much_was_given_back(said: dict) -> None:
    assert said["task"] == ["1262 B given back", "1262 B given back · 1 thing could not be removed", "0 B given back · 3 things could not be removed", "0 B given back"]


def test_the_file_has_no_imports_so_that_node_can_run_it() -> None:
    source = Path(STATIC_DIR / "js" / "trashrows.js").read_text(encoding="utf-8")

    assert "import " not in source.split("export", 1)[0].replace("// ", "")
