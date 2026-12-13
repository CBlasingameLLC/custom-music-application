"""What a failed browser test keeps when MTK_E2E_DIAGNOSTICS names a folder (CI uploads it): tried with browsers that are stand-ins, so no browser is started."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from tests.e2e import conftest


class Page:
    def __init__(self, url: str, broken: bool = False) -> None:
        self.url, self.broken = url, broken

    def screenshot(self, path: str, full_page: bool, timeout: int) -> None:
        assert full_page and timeout == 5000
        if self.broken:
            raise RuntimeError("the page is closing")
        Path(path).write_bytes(b"PNG")

    def content(self) -> str:
        return f"<html>{self.url}</html>"


def browser(*contexts: list[Page]):
    return SimpleNamespace(contexts=[SimpleNamespace(pages=pages) for pages in contexts], browser_type=SimpleNamespace(name="chromium"))


@pytest.fixture(autouse=True)
def nothing_kept_yet(monkeypatch):
    monkeypatch.setattr(conftest, "_kept", [])


def test_a_failed_test_keeps_a_picture_the_html_and_the_address_of_every_page(tmp_path) -> None:
    where = conftest.keep_failure(tmp_path, "tests/e2e/test_x.py::test_it[dark]", [browser([Page("http://a/#/"), Page("http://a/static/mini.html")]), browser([Page("http://b/")])])

    assert where == tmp_path / "test_it-dark-"
    assert sorted(path.name for path in where.iterdir()) == [
        "browser1-context1-page1.html", "browser1-context1-page1.png", "browser1-context1-page2.html", "browser1-context1-page2.png",
        "browser2-context1-page1.html", "browser2-context1-page1.png", "pages.txt",
    ]
    assert (where / "browser1-context1-page2.html").read_text(encoding="utf-8") == "<html>http://a/static/mini.html</html>"
    assert (where / "pages.txt").read_text(encoding="utf-8").splitlines() == [
        "tests/e2e/test_x.py::test_it[dark]", "browser1-context1-page1: http://a/#/", "browser1-context1-page2: http://a/static/mini.html", "browser2-context1-page1: http://b/",
    ]


def test_a_page_that_cannot_be_pictured_is_said_and_the_others_are_kept(tmp_path) -> None:
    where = conftest.keep_failure(tmp_path, "t::test_two", [browser([Page("http://a/", broken=True), Page("http://b/")])])

    lines = (where / "pages.txt").read_text(encoding="utf-8").splitlines()
    assert lines[2].startswith("browser1-context1-page1: not kept (RuntimeError('the page is closing')")
    assert (where / "browser1-context1-page2.png").is_file() and not (where / "browser1-context1-page1.png").exists()


def test_no_more_than_twenty_five_failed_tests_are_kept(tmp_path) -> None:
    for number in range(30):
        conftest.keep_failure(tmp_path, f"t::test_{number}", [browser([Page("http://a/")])])

    assert len(list(tmp_path.iterdir())) == conftest.MOST_KEPT == 25
