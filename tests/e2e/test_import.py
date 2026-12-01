"""Importing a Spotify export in the browser: choose it (it is sent to the server), see what is in it, add it, send it on, undo it."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest
from playwright.sync_api import expect

from musictoolkit.history import spotify_import
from tests.e2e.conftest import api, signed_in_page
from tests.e2e.test_accessibility import settled, violations
from tests.test_spotify_import import SAMPLE_RECORDS, _write_export_zip

expect.set_options(timeout=15_000)


def open_import(page) -> None:
    page.get_by_role("link", name="Listening history", exact=True).click()
    expect(page.get_by_role("heading", name="Listening history", exact=True)).to_be_visible()
    page.locator(".page-actions").get_by_role("button", name="Import Spotify history").click()
    expect(page.get_by_role("heading", name="Import Spotify history", exact=True)).to_be_visible()


def choose_zip(page, path: Path) -> None:
    with page.expect_file_chooser() as chooser:  # (a browser sends the file to the server: it has no native window of the desktop app's kind)
        page.get_by_role("button", name="Choose the ZIP file…").click()
    chooser.value.set_files(str(path))


def uploads_of(live) -> Path:
    return live.ctx.data_dir / "tmp" / "uploads"


def test_choose_look_add_see_and_undo(page, live, tmp_path):
    open_import(page)
    choose_zip(page, _write_export_zip(tmp_path, SAMPLE_RECORDS))

    expect(page.locator(".stat", has_text="plays of music").locator("strong")).to_have_text("2")
    expect(page.locator(".stat", has_text="podcast rows left out").locator("strong")).to_have_text("1")
    expect(page.locator(".bar-row", has_text="Artist A")).to_contain_text("2")
    assert api(page, "/history/imports")["items"] == [], "looking at an export adds nothing"
    (kept,) = uploads_of(live).iterdir()
    assert kept.name.startswith("upload-") and kept.suffix == ".zip", "the file that was sent is kept on the server until the plays have been added"

    page.get_by_role("button", name="Add 2 plays to my history").click()
    expect(page.locator(".callout", has_text="Added 2 plays")).to_be_visible()
    assert not uploads_of(live).exists(), "added: the file, which holds an address for every play, is taken away"
    expect(page.locator(".batch-row")).to_have_count(1)
    expect(page.locator(".batch-row")).to_contain_text("2 plays")
    expect(page.get_by_text("Add your ListenBrainz token in")).to_be_visible()

    page.get_by_role("link", name="See your listening history").click()
    expect(page.locator(".bar-row", has_text="Artist A")).to_be_visible()
    expect(page.locator(".recent-row", has_text="Song One")).to_be_visible()

    open_import(page)
    page.get_by_role("button", name="Undo").click()
    dialog = page.locator(".modal")
    expect(dialog).to_contain_text("Remove 2 imported plays?")
    dialog.get_by_role("button", name="Remove them").click()
    expect(page.get_by_text("Removed 2 plays.")).to_be_visible()
    expect(page.locator(".batch-row")).to_have_count(0)


def test_imported_history_goes_to_listenbrainz_when_asked(page, live, tmp_path, monkeypatch):
    sent: list[list[dict]] = []
    monkeypatch.setattr(spotify_import.listenbrainz_client, "submit_listens", lambda token, listens, listen_type="import": sent.append(listens))
    api(page, "/settings", "PUT", {"listenbrainz": {"user_token": "tok-1"}})
    open_import(page)
    choose_zip(page, _write_export_zip(tmp_path, SAMPLE_RECORDS))
    page.get_by_role("button", name="Add 2 plays to my history").click()
    expect(page.locator(".callout", has_text="Added 2 plays")).to_be_visible()

    page.get_by_role("button", name="Send 2 plays to ListenBrainz").click()

    expect(page.get_by_text("Sent 2 plays to ListenBrainz.")).to_be_visible()
    expect(page.get_by_text("Everything you imported has been sent.")).to_be_visible()
    assert [l["track_metadata"]["track_name"] for l in sent[0]] == ["Song One", "Song Two"]
    expect(page.locator(".batch-row")).to_contain_text("2 sent to ListenBrainz")


def test_the_wrong_download_is_explained(page, live, tmp_path):
    account_data = tmp_path / "my_spotify_data.zip"  # "Account data" rather than the extended streaming history
    with zipfile.ZipFile(account_data, "w") as archive:
        archive.writestr("Userdata.json", "{}")
    open_import(page)

    choose_zip(page, account_data)

    expect(page.locator(".callout.warn")).to_contain_text("Extended streaming history")
    expect(page.get_by_role("button", name="Choose the ZIP file…")).to_be_enabled()
    assert not uploads_of(live).exists(), "a file that is no export is not kept"


# ============================================================================================================================== sending the file


def test_the_page_says_where_the_file_goes_and_how_much_is_taken(page, live):
    open_import(page)

    expect(page.get_by_text("The file is sent to the computer that runs Music Toolkit (up to 2.0 GB), read once, and deleted when the plays have been added.")).to_be_visible()
    expect(page.get_by_role("button", name="It is already on the server: give its path")).to_be_visible()
    expect(page.get_by_role("button", name="Choose the unzipped folder…")).to_have_count(0)


def test_a_file_that_is_not_a_zip_is_refused_in_words(page, live, tmp_path):
    page.allowed_statuses.add(422)
    fake = tmp_path / "my_spotify_data.zip"
    fake.write_bytes(b"this is not a zip file" * 50)
    open_import(page)

    choose_zip(page, fake)

    expect(page.locator(".callout.warn")).to_contain_text("That is not a ZIP file. Choose the ZIP that Spotify sent you.")
    expect(page.get_by_role("button", name="Choose the ZIP file…")).to_be_enabled()
    assert not uploads_of(live).exists()


def test_a_file_whose_name_does_not_end_in_zip_is_refused_in_words(page, live, tmp_path):
    page.allowed_statuses.add(422)
    notes = tmp_path / "notes.txt"
    notes.write_bytes(b"not a zip")
    open_import(page)

    choose_zip(page, notes)

    expect(page.locator(".callout.warn")).to_contain_text("Choose the ZIP file that Spotify sent you (its name ends in .zip).")
    assert not uploads_of(live).exists()


def test_a_file_that_is_more_than_the_server_takes_is_refused_before_a_byte_is_sent(page, live, tmp_path):
    live.ctx.uploads.limit = 100  # (bytes: the page asks the server how much it takes, and says so itself)
    sent: list[str] = []
    page.on("request", lambda request: sent.append(request.url) if "/import/upload" in request.url else None)
    open_import(page)
    expect(page.get_by_text("(up to 100 B)")).to_be_visible()

    export = _write_export_zip(tmp_path, SAMPLE_RECORDS)
    choose_zip(page, export)

    expect(page.locator(".callout.warn")).to_contain_text("is more than a Spotify export can be (the most that is taken is 100 B). Is it the right file?")
    page.wait_for_timeout(300)
    assert sent == [], "nothing was sent"

    live.ctx.uploads.limit = export.stat().st_size  # (exactly as big as the server takes: that is taken, by the page and by the server)
    page.reload()
    expect(page.get_by_role("heading", name="Import Spotify history", exact=True)).to_be_visible()
    choose_zip(page, export)
    expect(page.locator(".stat", has_text="plays of music").locator("strong")).to_have_text("2")
    assert len(sent) == 1


def test_what_the_server_says_when_it_refuses_a_file_is_what_the_page_says(page, live, tmp_path):
    page.allowed_statuses.add(507)
    page.route("**/api/history/import/upload**", lambda route: route.fulfill(status=507, content_type="application/json", body=json.dumps({"detail": "There is not enough room on the server for that file: it needs 356 MB free and there is 100 MB."})))
    open_import(page)

    choose_zip(page, _write_export_zip(tmp_path, SAMPLE_RECORDS))

    expect(page.locator(".callout.warn")).to_contain_text("There is not enough room on the server for that file: it needs 356 MB free and there is 100 MB.")
    expect(page.get_by_role("button", name="Choose the ZIP file…")).to_be_enabled()


def test_an_answer_that_is_not_the_servers_is_told_by_its_status(page, live, tmp_path):
    page.allowed_statuses.add(502)
    page.route("**/api/history/import/upload**", lambda route: route.fulfill(status=502, content_type="text/html", body="<html>bad gateway</html>"))
    open_import(page)

    choose_zip(page, _write_export_zip(tmp_path, SAMPLE_RECORDS))

    expect(page.locator(".callout.warn")).to_contain_text("Bad Gateway")


def test_a_file_that_is_on_its_way_can_be_stopped_and_nothing_is_kept(page, live, tmp_path):
    held: list = []
    page.route("**/api/history/import/upload**", lambda route: held.append(route))  # (the server never gets it: the page is left waiting for an answer)
    open_import(page)

    choose_zip(page, _write_export_zip(tmp_path, SAMPLE_RECORDS))

    line = page.locator(".send-line")
    expect(line).to_contain_text("export.zip")
    expect(page.get_by_role("progressbar", name="How much of the file has been sent")).to_be_visible()
    expect(page.get_by_role("button", name="Choose the ZIP file…")).to_be_disabled()
    line.get_by_role("button", name="Stop").click()

    expect(page.locator(".toast")).to_contain_text("Stopped. Nothing was kept on the server.")
    expect(page.locator(".send-line")).to_have_count(0)
    expect(page.get_by_role("button", name="Choose the ZIP file…")).to_be_enabled()
    expect(page.locator(".callout.warn")).to_have_count(0)
    assert not uploads_of(live).exists()


def test_the_page_shows_where_a_sent_file_has_got_to_and_then_that_it_is_being_looked_at(page, live, tmp_path):
    """The bytes of the request go to the server a piece at a time, so that the line can say how far it has got: it is stood in for here by a request that is held."""
    held: list = []
    page.route("**/api/history/import/upload**", lambda route: held.append(route))
    open_import(page)

    choose_zip(page, _write_export_zip(tmp_path, SAMPLE_RECORDS))

    expect(page.locator(".send-line")).to_contain_text("export.zip")
    bar = page.get_by_role("progressbar", name="How much of the file has been sent")
    expect(bar).to_have_attribute("aria-valuemin", "0")
    size = (tmp_path / "export.zip").stat().st_size
    expect(bar).to_have_attribute("aria-valuemax", str(size))
    assert 0 <= int(bar.get_attribute("aria-valuenow")) <= size


def test_the_path_can_still_be_typed_for_a_file_that_is_already_on_the_server(page, live, tmp_path):
    export = _write_export_zip(tmp_path, SAMPLE_RECORDS)
    open_import(page)

    page.get_by_role("button", name="It is already on the server: give its path").click()
    page.get_by_label("File or folder path").fill(str(export))
    page.get_by_role("button", name="Choose", exact=True).click()

    expect(page.locator(".stat", has_text="plays of music").locator("strong")).to_have_text("2")
    page.get_by_role("button", name="Add 2 plays to my history").click()
    expect(page.locator(".callout", has_text="Added 2 plays")).to_be_visible()
    assert export.exists(), "a file that is not one the page sent is never taken away"
    assert not uploads_of(live).exists()


def test_a_path_that_is_not_on_the_server_says_where_paths_are_looked_for(page, live):
    page.allowed_statuses.add(422)
    open_import(page)

    page.get_by_role("button", name="It is already on the server: give its path").click()
    page.get_by_label("File or folder path").fill("C:\\Users\\you\\Downloads\\my_spotify_data.zip")
    page.get_by_role("button", name="Choose", exact=True).click()

    expect(page.locator(".toast")).to_contain_text("A path is looked for on the computer that runs Music Toolkit, not on the device you are using.")
    expect(page.get_by_role("button", name="Choose the ZIP file…")).to_be_enabled()


def test_the_desktop_app_picks_the_file_with_its_own_window_and_sends_nothing(browser, live, tmp_path):
    export = _write_export_zip(tmp_path, SAMPLE_RECORDS)
    shell = """
    (() => {
      window.__asked = [];
      window.mtk = {
        selectFile: async (options) => { window.__asked.push(['file', options.filters]); return %(zip)s; },
        selectFolder: async () => { window.__asked.push(['folder']); return null; },
        takeOpenFiles: async () => [], onOpenFiles: () => () => {}, pathForFile: () => null, setNowPlaying: async () => null, setCloseAction: async () => null,
        desktopInfo: async () => ({ tray: false, closeAction: 'tray_if_playing', hidden: false }), quit: async () => null,
        mediaKeys: async () => ({ playpause: true, next: true, previous: true, stop: true }), onMediaKey: () => () => {},
      };
    })();
    """ % {"zip": json.dumps(str(export))}
    sent: list[str] = []
    generator = signed_in_page(browser, live, shell)
    page = next(generator)
    try:
        page.on("request", lambda request: sent.append(request.url) if "/import/upload" in request.url else None)
        page.evaluate("location.hash = '#/history/import'")
        expect(page.get_by_role("heading", name="Import Spotify history", exact=True)).to_be_visible()
        expect(page.get_by_role("button", name="Choose the unzipped folder…")).to_be_visible()
        assert page.locator("input[type=file]").count() == 0 and page.get_by_role("button", name="It is already on the server: give its path").count() == 0
        assert page.get_by_text("The file is sent to the computer that runs Music Toolkit").count() == 0

        page.get_by_role("button", name="Choose the ZIP file…").click()

        expect(page.locator(".stat", has_text="plays of music").locator("strong")).to_have_text("2")
        assert page.evaluate("window.__asked") == [["file", [{"name": "Spotify export", "extensions": ["zip"]}]]]
        assert sent == [] and not uploads_of(live).exists()
    finally:
        for _ in generator:
            pass


def test_leaving_the_page_while_a_file_is_on_its_way_stops_it(page, live, tmp_path):
    held: list = []
    failed: list[str] = []
    page.on("requestfailed", lambda request: failed.append(request.url))  # (a request that the page itself gave up is a failed one, as the browser counts)
    page.route("**/api/history/import/upload**", lambda route: held.append(route))
    open_import(page)
    choose_zip(page, _write_export_zip(tmp_path, SAMPLE_RECORDS))
    expect(page.locator(".send-line")).to_be_visible()

    page.evaluate("location.hash = '#/songs'")
    page.evaluate("location.hash = '#/history/import'")

    expect(page.get_by_role("heading", name="Import Spotify history", exact=True)).to_be_visible()
    expect(page.locator(".send-line")).to_have_count(0)
    expect(page.get_by_role("button", name="Choose the ZIP file…")).to_be_enabled()
    for _ in range(50):
        if any("/import/upload" in url for url in failed):
            break
        page.wait_for_timeout(100)
    assert any("/import/upload" in url for url in failed), "the request was given up when the page was left"


# ============================================================================================================================== both themes


@pytest.mark.parametrize("theme", ["dark", "light"])
@pytest.mark.parametrize("state", ["sending", "refused", "preview"])
def test_every_state_of_sending_the_file_passes_axe_in_both_themes(page, live, tmp_path, state: str, theme: str):
    page.emulate_media(reduced_motion="reduce")
    page.allowed_statuses.add(422)
    held: list = []
    if state == "sending":
        page.route("**/api/history/import/upload**", lambda route: held.append(route))
    page.evaluate("(theme) => import('/static/js/state.js').then((s) => s.setTheme(theme))", theme)
    open_import(page)
    if state == "sending":
        choose_zip(page, _write_export_zip(tmp_path, SAMPLE_RECORDS))
        expect(page.locator(".send-line")).to_be_visible()
    elif state == "refused":
        fake = tmp_path / "my_spotify_data.zip"
        fake.write_bytes(b"this is not a zip file" * 50)
        choose_zip(page, fake)
        expect(page.locator(".callout.warn")).to_be_visible()
    else:
        choose_zip(page, _write_export_zip(tmp_path, SAMPLE_RECORDS))
        expect(page.locator(".stat", has_text="plays of music")).to_be_visible()
    settled(page)

    assert violations(page) == []
