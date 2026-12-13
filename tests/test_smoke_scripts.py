"""The pure helpers inside the Windows-only smoke scripts, so a slip in them fails here and not after a 10-minute build."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"


def load(name: str):
    spec = importlib.util.spec_from_file_location(f"{name}_under_test", SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def smoke_update():
    return load("smoke_update")


@pytest.fixture(scope="module")
def smoke_desktop():
    return load("smoke_desktop")


@pytest.mark.parametrize(
    ("stamped", "expected"),
    [
        ("0.3.0.0\r\n", "0.3.0"),  # Windows writes four parts; the app and latest.yml say three
        ("0.0.1.0", "0.0.1"),
        ("0.3.0", "0.3.0"),
        ("12.40.7.3", "12.40.7"),
        ("", ""),  # the exe is missing or PowerShell failed: report nothing, don't crash
    ],
)
def test_the_stamped_file_version_is_compared_as_semver(smoke_update, monkeypatch, stamped, expected) -> None:
    monkeypatch.setattr(smoke_update.subprocess, "run", lambda *a, **k: SimpleNamespace(stdout=stamped))
    assert smoke_update.installed_version(Path("Music Toolkit.exe")) == expected


def test_the_app_is_running_when_tasklist_lists_its_image(smoke_update, monkeypatch) -> None:
    listing = '"Music Toolkit.exe","1234","Console","1","90,000 K"\r\n'
    monkeypatch.setattr(smoke_update.subprocess, "run", lambda *a, **k: SimpleNamespace(stdout=listing))
    assert smoke_update.running("Music Toolkit.exe") is True
    monkeypatch.setattr(
        smoke_update.subprocess, "run",
        lambda *a, **k: SimpleNamespace(stdout="INFO: No tasks are running which match the specified criteria.\r\n"),
    )
    assert smoke_update.running("Music Toolkit.exe") is False


class Clock:
    """A clock that moves only when something waits on it, so that a wait of half a minute takes no time here."""

    def __init__(self) -> None:
        self.now = 1000.0
        self.slept: list[float] = []

    def time(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds


def test_a_wait_answers_with_the_first_true_answer_and_looks_again_after_each_pause(smoke_desktop, monkeypatch) -> None:
    clock = Clock()
    monkeypatch.setattr(smoke_desktop, "time", clock)
    answers = iter([0, "", None, "found", "too late"])
    assert smoke_desktop.wait_for(lambda: next(answers), 5) == "found"
    assert clock.slept == [0.25, 0.25, 0.25]
    answers = iter([False, "at the second look"])
    assert smoke_desktop.wait_for(lambda: next(answers), 5, 0.1) == "at the second look"
    assert clock.slept[3:] == [0.1]


def test_a_wait_gives_up_with_none_when_the_time_has_passed(smoke_desktop, monkeypatch) -> None:
    clock = Clock()
    monkeypatch.setattr(smoke_desktop, "time", clock)
    looks: list[int] = []
    assert smoke_desktop.wait_for(lambda: looks.append(1), 1) is None
    assert len(looks) == 4 and clock.slept == [0.25] * 4  # (looked at 0, 0.25, 0.5 and 0.75 s: not at 1 s, when the time was up)


def test_a_wait_with_a_page_waits_by_that_pages_own_calls_so_that_the_windows_it_opens_are_heard_of(smoke_desktop, monkeypatch) -> None:
    clock = Clock()
    monkeypatch.setattr(smoke_desktop, "time", clock)
    waits: list[int] = []

    def wait_for_timeout(milliseconds: int) -> None:
        waits.append(milliseconds)
        clock.now += milliseconds / 1000

    pump = SimpleNamespace(wait_for_timeout=wait_for_timeout)
    answers = iter([None, None, "the window"])
    assert smoke_desktop.wait_for(lambda: next(answers), 5, pump=pump) == "the window"
    assert waits == [250, 250]
    assert clock.slept == []  # (a plain sleep would leave the browser unheard: that was the first failure of the installer's smoke test)
    waits.clear()
    assert smoke_desktop.wait_for(lambda: None, 1, 0.1, pump=pump) is None
    assert waits == [100] * 10


class Songs:
    """A page that lists songs (the titles it is given), and notes what a script does to it. A double click starts the song it lands on, unless it is one of the first `swallowed`
    clicks (a list drawn again under the pointer); the page's own clock moves on with each wait, so a wait for a row that never comes takes no time."""

    def __init__(self, titles: list[str], swallowed: int = 0) -> None:
        self.titles = titles
        self.done: list[tuple] = []
        self.playing = ""
        self.swallowed = swallowed
        self.clock = 1000.0

    def time(self) -> float:
        return self.clock

    def wait_for_timeout(self, ms: int) -> None:
        self.clock += ms / 1000

    def evaluate(self, script: str) -> str | None:
        if "player.js" in script:
            return self.playing
        self.done.append(("evaluate", script))
        return None

    def wait_for_selector(self, selector: str, timeout: int) -> None:
        self.done.append(("wait for", selector, timeout))

    def double_click(self, title: str) -> None:
        self.done.append(("double click", ".t1", title))
        if self.swallowed:
            self.swallowed -= 1
        else:
            self.playing = title

    def locator(self, selector: str, has_text: str | None = None):
        assert selector == ".trow"
        shown = [title for title in self.titles if has_text is None or has_text in title]
        page = self

        class Rows:
            first = SimpleNamespace(locator=lambda inner: SimpleNamespace(dblclick=lambda: page.double_click(shown[0])))

            @staticmethod
            def count() -> int:
                return len(shown)

        return Rows


@pytest.fixture
def clocked(smoke_desktop, monkeypatch):
    """A page of songs whose clock is the one the script's waits read."""

    def make(titles: list[str], swallowed: int = 0) -> Songs:
        page = Songs(titles, swallowed)
        monkeypatch.setattr(smoke_desktop.time, "time", page.time)
        return page

    return make


def test_the_long_tone_is_started_from_the_list_of_songs_by_a_double_click_on_its_title(smoke_desktop, clocked) -> None:
    page = clocked(["Fixture Title", "Smoke One", "Smoke Tone"])
    smoke_desktop.play_the_tone(page)
    assert page.done == [
        ("evaluate", "location.hash = '#/songs'"),
        ("wait for", ".trow:not(.skeleton)", 20000),
        ("double click", ".t1", "Smoke Tone"),
    ]
    assert page.playing == "Smoke Tone"


def test_a_double_click_that_the_list_swallowed_is_made_again_until_the_tone_plays(smoke_desktop, clocked) -> None:
    page = clocked(["Fixture Title", "Smoke Tone"], swallowed=2)
    smoke_desktop.play_the_tone(page)
    assert [step for step in page.done if step[0] == "double click"] == [("double click", ".t1", "Smoke Tone")] * 3
    assert page.playing == "Smoke Tone"


def test_three_double_clicks_at_the_most(smoke_desktop, clocked) -> None:
    page = clocked(["Fixture Title", "Smoke Tone"], swallowed=5)
    smoke_desktop.play_the_tone(page)
    assert len([step for step in page.done if step[0] == "double click"]) == 3


def test_the_first_song_is_started_when_the_list_has_no_long_tone(smoke_desktop, clocked) -> None:
    page = clocked(["Fixture Title", "Smoke One"])
    smoke_desktop.play_the_tone(page)
    assert page.done[-1] == ("double click", ".t1", "Fixture Title")
    assert page.clock - 1000 >= 20, "the tone's row was waited for first"


class Window:
    """A window that shows the titles it is given, one at each look (the last one for good), and notes what it was asked."""

    def __init__(self, titles: list[str | None]) -> None:
        self.titles = list(titles)
        self.asked: list[str] = []

    def evaluate(self, expression: str) -> str | None:
        self.asked.append(expression)
        return self.titles.pop(0) if len(self.titles) > 1 else self.titles[0]


def test_the_smoke_test_names_the_song_where_the_two_pages_are_drawn_with_it(smoke_desktop) -> None:
    """A page that is renamed in the app would leave the smoke test looking at nothing, and it would say so after a 10-minute build."""
    static = SCRIPTS.parent / "src" / "musictoolkit" / "web" / "static" / "js"
    shell, mini = (static / "views" / "shell.js").read_text(), (static / "miniview.js").read_text()  # (what mini.html draws is in miniview.js)
    assert smoke_desktop.MAIN_TITLE == ".pb-text .t1" and 'class="pb-text"' in shell and 'class="t1"' in shell
    assert smoke_desktop.MINI_TITLE == ".mw-title" and 'class="mw-title"' in mini


def test_the_title_a_window_shows_is_read_at_once_and_is_empty_when_it_shows_none(smoke_desktop) -> None:
    shows = Window(["Smoke Tone"])
    assert smoke_desktop.title_shown(shows, ".pb-text .t1") == "Smoke Tone"
    assert '".pb-text .t1"' in shows.asked[0]  # (the selector is put in as a string, quotes and all)
    assert smoke_desktop.title_shown(Window([None]), ".mw-title") == ""  # (a window with no title answers null: not an error, not a wait)


def test_the_two_windows_are_waited_for_until_they_show_the_same_other_song(smoke_desktop, monkeypatch) -> None:
    """The sequence that failed on the build after the merge: the windows seen apart, each one ahead of the other in turn, then together."""
    clock = Clock()
    monkeypatch.setattr(smoke_desktop, "time", clock)
    main = Window(["Fixture Title", "Fixture Title", "Smoke Tone", "Smoke Tone"])
    mini = Window(["Smoke Tone", "Fixture Title", "Fixture Title", "Smoke Tone"])
    assert smoke_desktop.wait_for_both_to_show_another_song(main, mini, "Fixture Title", 15) == "Smoke Tone"
    assert len(main.asked) == len(mini.asked) == 4 and clock.slept == [0.25] * 3
    assert smoke_desktop.MAIN_TITLE in main.asked[0] and smoke_desktop.MINI_TITLE in mini.asked[0]  # (each window is asked for its own title)


def test_the_windows_are_not_taken_to_agree_while_they_show_the_song_they_started_with(smoke_desktop, monkeypatch) -> None:
    """A double click that did nothing leaves both windows on the song they had: that is not the mini player showing what began after it opened."""
    monkeypatch.setattr(smoke_desktop, "time", Clock())
    assert smoke_desktop.wait_for_both_to_show_another_song(Window(["Fixture Title"]), Window(["Fixture Title"]), "Fixture Title", 1) is None


@pytest.mark.parametrize(
    ("main", "mini"),
    [
        (["Smoke Tone"], ["Fixture Title"]),  # apart for good
        (["Smoke Tone"], [""]),  # the mini player shows no song
        (["Smoke Tone"], [None]),
        ([""], ["Smoke Tone"]),  # the main window shows none
        ([""], [""]),  # neither does
        ([None], [None]),
    ],
)
def test_windows_that_do_not_show_the_same_song_never_agree(smoke_desktop, monkeypatch, main, mini) -> None:
    monkeypatch.setattr(smoke_desktop, "time", Clock())
    assert smoke_desktop.wait_for_both_to_show_another_song(Window(main), Window(mini), "Fixture Title", 1) is None


def test_the_song_they_agree_on_may_be_any_song_but_the_one_before(smoke_desktop, monkeypatch) -> None:
    monkeypatch.setattr(smoke_desktop, "time", Clock())
    assert smoke_desktop.wait_for_both_to_show_another_song(Window(["Another"]), Window(["Another"]), "Fixture Title", 1) == "Another"
    assert smoke_desktop.wait_for_both_to_show_another_song(Window(["Another"]), Window(["Another"]), "", 1) == "Another"  # (nothing was showing before)


# ------------------------------------------------------------------------------------------- what a failed run keeps


class AppWindow:
    """A window of the app as the diagnostics see it: an address, a title, what its player has, and a picture of it (or a failure at any of those)."""

    def __init__(self, url: str, player, broken: bool = False) -> None:
        self.url, self.player, self.broken = url, player, broken

    def title(self) -> str:
        return f"title of {self.url}"

    def evaluate(self, script: str):
        assert "player.js" in script
        if self.broken:
            raise RuntimeError("the window is gone")
        return self.player

    def screenshot(self, path: str, timeout: int) -> None:
        assert timeout == 5000
        Path(path).write_bytes(b"PNG")


def test_a_failed_check_keeps_a_picture_of_every_window_and_what_each_showed(smoke_desktop, tmp_path) -> None:
    import json

    kept = smoke_desktop.Diagnostics(tmp_path / "diag")
    kept.pages = lambda: [AppWindow("http://app/#/songs", {"title": "Smoke Tone", "playing": True}), AppWindow("http://app/static/mini.html", "")]
    kept.step = "the mini player"

    kept.snapshot("it shows what the main window plays: 'A' and 'B'")

    note = json.loads((tmp_path / "diag" / "01-it-shows-what-the-main-window-plays-a-and-b.json").read_text(encoding="utf-8"))
    assert note["failed"] == "it shows what the main window plays: 'A' and 'B'" and note["step"] == "the mini player"
    assert [window["url"] for window in note["windows"]] == ["http://app/#/songs", "http://app/static/mini.html"]
    assert note["windows"][0]["player"] == {"title": "Smoke Tone", "playing": True} and note["windows"][0]["title"] == "title of http://app/#/songs"
    assert note["windows"][1]["picture"] == "01-it-shows-what-the-main-window-plays-a-and-b-window2.png"
    assert (tmp_path / "diag" / note["windows"][1]["picture"]).read_bytes() == b"PNG"


def test_a_window_that_does_not_answer_does_not_lose_the_others(smoke_desktop, tmp_path) -> None:
    import json

    kept = smoke_desktop.Diagnostics(tmp_path)
    kept.pages = lambda: [AppWindow("http://app/a", None, broken=True), AppWindow("http://app/b", {"title": "B"})]

    kept.snapshot("x")

    windows = json.loads((tmp_path / "01-x.json").read_text(encoding="utf-8"))["windows"]
    assert "the window is gone" in windows[0]["error"] and "picture" not in windows[0]
    assert windows[1]["picture"] == "01-x-window2.png"


def test_a_browser_that_is_gone_is_said_and_the_failure_kept(smoke_desktop, tmp_path) -> None:
    import json

    kept = smoke_desktop.Diagnostics(tmp_path)

    def gone():
        raise RuntimeError("closed")

    kept.pages = gone
    kept.snapshot("the backend is gone")

    windows = json.loads((tmp_path / "01-the-backend-is-gone.json").read_text(encoding="utf-8"))["windows"]
    assert windows == [{"error": "the windows could not be listed: RuntimeError('closed')"}]


def test_only_the_first_ten_failures_are_kept_and_none_without_a_folder(smoke_desktop, tmp_path) -> None:
    kept = smoke_desktop.Diagnostics(tmp_path)
    for number in range(12):
        kept.snapshot(f"failure {number}")
    assert len(list(tmp_path.glob("*.json"))) == smoke_desktop.MAX_SNAPSHOTS == 10

    nowhere = smoke_desktop.Diagnostics(None)
    nowhere.snapshot("x")
    nowhere.keep_logs([tmp_path / "01-failure-0.json"])  # (nothing is written anywhere: there is no folder)


def test_the_logs_that_exist_are_kept(smoke_desktop, tmp_path) -> None:
    (tmp_path / "desktop.log").write_text("started", encoding="utf-8")
    kept = smoke_desktop.Diagnostics(tmp_path / "diag")

    kept.keep_logs([tmp_path / "desktop.log", tmp_path / "backend.log"])

    assert [path.name for path in (tmp_path / "diag").iterdir()] == ["desktop.log"]
    assert (tmp_path / "diag" / "desktop.log").read_text(encoding="utf-8") == "started"


def test_a_failed_check_is_kept_and_a_step_names_it(smoke_desktop, tmp_path, monkeypatch) -> None:
    import json

    monkeypatch.setattr(smoke_desktop, "diagnostics", smoke_desktop.Diagnostics(tmp_path))
    monkeypatch.setattr(smoke_desktop, "failures", [])
    smoke_desktop.step("launch")
    smoke_desktop.check(True, "this one passed")
    smoke_desktop.check(False, "this one did not")

    assert [path.name for path in tmp_path.glob("*.json")] == ["01-this-one-did-not.json"]
    assert json.loads((tmp_path / "01-this-one-did-not.json").read_text(encoding="utf-8"))["step"] == "launch"


@pytest.mark.parametrize(("text", "expected"), [("It shows: 'A' & 'B'", "it-shows-a-b"), ("!!!", "check"), ("x" * 80, "x" * 50)])
def test_a_message_is_made_a_short_name_for_a_file(smoke_desktop, text: str, expected: str) -> None:
    assert smoke_desktop.slug(text) == expected


class Blank(AppWindow):
    """A window whose interface never appears."""

    def wait_for_selector(self, selector: str, timeout: int) -> None:
        assert selector == ".sidebar"
        raise TimeoutError(f"Timeout {timeout}ms exceeded")


def test_an_interface_that_never_appears_is_kept_with_what_the_page_said(smoke_desktop, tmp_path, monkeypatch, capsys) -> None:
    import json

    window = Blank("http://app/", "")
    kept = smoke_desktop.Diagnostics(tmp_path)
    kept.pages = lambda: [window]
    monkeypatch.setattr(smoke_desktop, "diagnostics", kept)
    monkeypatch.setattr(smoke_desktop, "failures", [])

    with pytest.raises(TimeoutError):
        smoke_desktop.wait_for_interface(window, ["first", "a", "b", "c", "d", "TypeError: x is undefined"], timeout_ms=30000)

    said = "a; b; c; d; TypeError: x is undefined"
    message = f"the interface did not render within 30 s (the page said: {said})"
    assert smoke_desktop.failures == [message]
    assert f"FAIL  {message}" in capsys.readouterr().out
    [note] = [json.loads(p.read_text(encoding="utf-8")) for p in tmp_path.glob("*.json")]
    assert note["failed"] == message and note["windows"][0]["url"] == "http://app/"


def test_a_quiet_page_that_never_appears_says_so(smoke_desktop, tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(smoke_desktop, "diagnostics", smoke_desktop.Diagnostics(None))
    monkeypatch.setattr(smoke_desktop, "failures", [])

    with pytest.raises(TimeoutError):
        smoke_desktop.wait_for_interface(Blank("http://app/", ""), [], timeout_ms=45000)

    assert smoke_desktop.failures == ["the interface did not render within 45 s (the page said: nothing on its console)"]


def test_an_interface_that_appears_is_waited_for_and_nothing_is_kept(smoke_desktop, tmp_path, monkeypatch) -> None:
    class Drawn(AppWindow):
        def wait_for_selector(self, selector: str, timeout: int) -> None:
            assert (selector, timeout) == (".sidebar", 30000)

    monkeypatch.setattr(smoke_desktop, "failures", [])
    smoke_desktop.wait_for_interface(Drawn("http://app/", ""), ["something earlier"])

    assert smoke_desktop.failures == []
