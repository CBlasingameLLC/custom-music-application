"""What Import Spotify history says while a file is on its way to the server (static/js/sendrows.js, run under node: it has no imports)."""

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
const { sendingLine, sendingShare } = await import('data:text/javascript,' + encodeURIComponent(source));
const bytes = (n) => `${n} B`;
const out = {};
const line = (done, total) => sendingLine('my_spotify_data.zip', done, total, bytes);
out.line = Object.fromEntries([
  [0, 1000], [1, 1000], [10, 1000], [500, 1000], [990, 1000], [999, 1000], [9999, 10000], [1000, 1000], [1500, 1000], [0, 0], [5, 0], [-5, 100], [5, undefined], [5, null], [5, NaN], [1, 3],
].map(([done, total]) => [`${done}/${total}`, line(done, total)]));
out.named = sendingLine('a b (1).zip', 50, 100, bytes);
out.share = Object.fromEntries([[0, 100], [50, 100], [100, 100], [150, 100], [-5, 100], [5, 0], [5, undefined], [5, null], [1, 3], [1, 1000]].map(([done, total]) => [`${done}/${total}`, sendingShare(done, total)]));
console.log(JSON.stringify(out));
"""


@pytest.fixture(scope="module")
def said(tmp_path_factory: pytest.TempPathFactory) -> dict:
    harness = tmp_path_factory.mktemp("sendrows") / "harness.mjs"
    harness.write_text(HARNESS, encoding="utf-8")
    done = subprocess.run([NODE or "node", str(harness), str(STATIC_DIR / "js" / "sendrows.js")], capture_output=True, encoding="utf-8", timeout=60, check=False)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_a_file_on_its_way_says_how_far_it_has_got_in_whole_percent_never_more_than_ninety_nine(said: dict) -> None:
    line = said["line"]

    assert line["0/1000"] == "Sending my_spotify_data.zip: 0% (0 B of 1000 B)"
    assert line["1/1000"] == "Sending my_spotify_data.zip: 0% (1 B of 1000 B)"
    assert line["10/1000"] == "Sending my_spotify_data.zip: 1% (10 B of 1000 B)"
    assert line["500/1000"] == "Sending my_spotify_data.zip: 50% (500 B of 1000 B)"
    assert line["990/1000"] == "Sending my_spotify_data.zip: 99% (990 B of 1000 B)"
    assert line["999/1000"] == "Sending my_spotify_data.zip: 99% (999 B of 1000 B)"
    assert line["9999/10000"] == "Sending my_spotify_data.zip: 99% (9999 B of 10000 B)"
    assert line["1/3"] == "Sending my_spotify_data.zip: 33% (1 B of 3 B)"


def test_a_file_that_has_all_been_sent_is_being_looked_at_by_the_server_and_says_so_not_one_hundred_percent(said: dict) -> None:
    line = said["line"]

    assert line["1000/1000"] == "Checking my_spotify_data.zip…"
    assert line["1500/1000"] == "Checking my_spotify_data.zip…"


def test_a_size_that_is_not_known_is_not_a_percent(said: dict) -> None:
    line = said["line"]

    for key in ("0/0", "5/0", "5/undefined", "5/null", "5/NaN"):
        assert line[key] == "Checking my_spotify_data.zip…", key
    assert line["-5/100"] == "Sending my_spotify_data.zip: 0% (-5 B of 100 B)"


def test_the_name_is_told_as_it_is(said: dict) -> None:
    assert said["named"] == "Sending a b (1).zip: 50% (50 B of 100 B)"


def test_the_bar_is_as_full_as_what_has_been_sent_and_never_outside_the_bar(said: dict) -> None:
    share = said["share"]

    assert share["0/100"] == 0 and share["50/100"] == 50 and share["100/100"] == 100
    assert share["150/100"] == 100 and share["-5/100"] == 0
    assert share["5/0"] == 0 and share["5/undefined"] == 0 and share["5/null"] == 0
    assert abs(share["1/3"] - 100 / 3) < 1e-9 and share["1/1000"] == 0.1


def test_the_file_has_no_imports_so_that_node_can_run_it() -> None:
    source = Path(STATIC_DIR / "js" / "sendrows.js").read_text(encoding="utf-8")

    assert "import " not in source.replace("// ", "").split("export", 1)[0]
