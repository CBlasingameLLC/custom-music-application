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
    """A page that lists songs (the titles it is given), and notes what a script does to it."""

    def __init__(self, titles: list[str]) -> None:
        self.titles = titles
        self.done: list[tuple] = []

    def evaluate(self, script: str) -> None:
        self.done.append(("evaluate", script))

    def wait_for_selector(self, selector: str, timeout: int) -> None:
        self.done.append(("wait for", selector, timeout))

    def locator(self, selector: str, has_text: str | None = None):
        assert selector == ".trow"
        shown = [title for title in self.titles if has_text is None or has_text in title]
        page = self

        class Rows:
            first = SimpleNamespace(locator=lambda inner: SimpleNamespace(dblclick=lambda: page.done.append(("double click", inner, shown[0]))))

            @staticmethod
            def count() -> int:
                return len(shown)

        return Rows


def test_the_long_tone_is_started_from_the_list_of_songs_by_a_double_click_on_its_title(smoke_desktop) -> None:
    page = Songs(["Fixture Title", "Smoke One", "Smoke Tone"])
    smoke_desktop.play_the_tone(page)
    assert page.done == [
        ("evaluate", "location.hash = '#/songs'"),
        ("wait for", ".trow:not(.skeleton)", 20000),
        ("double click", ".t1", "Smoke Tone"),
    ]


def test_the_first_song_is_started_when_the_list_has_no_long_tone(smoke_desktop) -> None:
    page = Songs(["Fixture Title", "Smoke One"])
    smoke_desktop.play_the_tone(page)
    assert page.done[-1] == ("double click", ".t1", "Fixture Title")
