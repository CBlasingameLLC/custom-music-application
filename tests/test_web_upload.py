"""Importing a Spotify export that a browser sends (POST /api/history/import/upload): the file is taken, read, added and taken away again, and a file that should not be taken is
refused with words and leaves nothing behind. What Uploads does with the disk is in test_uploads.py; the import itself is in test_web_import.py."""

from __future__ import annotations

import asyncio
import errno
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from starlette.requests import ClientDisconnect

from musictoolkit.web import uploads as uploads_module
from musictoolkit.web.routers import history as history_router
from musictoolkit.web.uploads import Incoming, Uploads
from tests.conftest import build_web
from tests.test_spotify_import import SAMPLE_RECORDS, _write_export_zip
from tests.test_web_import import add, plays, read

URL = "/api/history/import/upload"
NAME = "my_spotify_data.zip"


def send(web, data, name: str = NAME, headers: dict | None = None):
    return web.client.post(URL, params={"name": name}, content=data, headers={"Content-Type": "application/octet-stream", **(headers or {})})


def folder_of(web) -> Path:
    return web.ctx.data_dir / "tmp" / "uploads"


@pytest.fixture
def export_bytes(tmp_path: Path) -> bytes:
    return _write_export_zip(tmp_path, SAMPLE_RECORDS).read_bytes()


# ============================================================================================================================== from the browser to the history


def test_a_zip_that_is_sent_is_read_then_added_and_then_taken_away(empty_web, export_bytes: bytes) -> None:
    web = empty_web

    sent = send(web, export_bytes)

    assert sent.status_code == 200
    answer = sent.json()
    path = Path(answer["path"])
    assert answer["name"] == NAME and answer["bytes"] == len(export_bytes) and set(answer) == {"path", "name", "bytes"}
    assert path.parent == folder_of(web) and path.read_bytes() == export_bytes
    preview = read(web, path)
    assert (preview.result["music_rows"], preview.result["podcast_rows_skipped"]) == (2, 1)
    assert path.exists(), "reading it adds nothing and keeps the file until the person has said to add it"
    assert plays(web) == 0

    result = add(web, preview).result

    assert result["inserted"] == 2 and plays(web) == 2
    assert not path.exists() and not folder_of(web).exists(), "added: the file, which holds an address for every play, is taken away"
    assert not list((web.ctx.data_dir / "tmp").iterdir())


def test_a_file_that_was_read_and_not_added_stays_for_the_person_to_come_back_to(empty_web, export_bytes: bytes) -> None:
    path = Path(send(empty_web, export_bytes).json()["path"])
    preview = read(empty_web, path)

    again = read(empty_web, path)

    assert path.exists() and preview.id != again.id and again.result["music_rows"] == 2


def test_a_file_that_is_not_an_export_is_taken_away_when_it_has_been_read(empty_web, tmp_path: Path) -> None:
    other = tmp_path / "my_spotify_data.zip"
    with zipfile.ZipFile(other, "w") as archive:
        archive.writestr("Userdata.json", "{}")  # (the "Account data" ZIP has no history in it)
    path = Path(send(empty_web, other.read_bytes()).json()["path"])
    assert path.exists()

    failed = read(empty_web, path, expect="error")

    assert "Extended streaming history" in failed.error
    assert not path.exists() and not folder_of(empty_web).exists()


def test_a_file_that_the_person_typed_the_path_of_is_never_taken_away(empty_web, tmp_path: Path) -> None:
    export = _write_export_zip(tmp_path, SAMPLE_RECORDS)
    other = tmp_path / "wrong.zip"
    with zipfile.ZipFile(other, "w") as archive:
        archive.writestr("Userdata.json", "{}")

    add(empty_web, read(empty_web, export))
    read(empty_web, other, expect="error")

    assert export.exists() and other.exists()


def test_a_second_export_is_taken_when_the_first_has_been_used(empty_web, export_bytes: bytes) -> None:
    first = Path(send(empty_web, export_bytes).json()["path"])
    add(empty_web, read(empty_web, first))

    second = send(empty_web, export_bytes)

    assert second.status_code == 200 and Path(second.json()["path"]) != first


def test_the_page_is_told_the_most_that_is_taken(empty_web) -> None:
    listing = empty_web.client.get("/api/history/imports").json()

    assert listing["upload_limit"] == 2 * 1024**3 == empty_web.ctx.uploads.limit


# ============================================================================================================================== what is refused


@pytest.mark.parametrize("name", ["", "my_spotify_data.txt", "my_spotify_data.zip.exe"])
def test_a_name_that_is_not_a_zips_is_refused(empty_web, export_bytes: bytes, name: str) -> None:
    sent = send(empty_web, export_bytes, name=name)

    assert sent.status_code == 422 and "ends in .zip" in sent.json()["detail"]
    assert not folder_of(empty_web).exists()


def test_no_name_at_all_is_refused(empty_web, export_bytes: bytes) -> None:
    sent = empty_web.client.post(URL, content=export_bytes)

    assert sent.status_code == 422 and not folder_of(empty_web).exists()


def test_a_file_that_is_not_a_zip_is_refused_and_nothing_is_left(empty_web) -> None:
    sent = send(empty_web, b"this is not a zip file at all" * 100)

    assert sent.status_code == 422 and sent.json()["detail"] == "That is not a ZIP file. Choose the ZIP that Spotify sent you."
    assert not folder_of(empty_web).exists()


def test_an_empty_file_is_refused(empty_web) -> None:
    sent = send(empty_web, b"")

    assert sent.status_code == 422 and sent.json()["detail"] == "That file is empty." and not folder_of(empty_web).exists()


def test_a_file_that_says_it_is_too_big_is_refused_without_being_written(empty_web, export_bytes: bytes) -> None:
    empty_web.ctx.uploads.limit = len(export_bytes) - 1

    sent = send(empty_web, export_bytes)

    assert sent.status_code == 413 and "more than a Spotify export can be" in sent.json()["detail"]
    assert not folder_of(empty_web).exists()


def test_a_file_that_does_not_say_how_big_it_is_is_stopped_when_it_is_too_big(empty_web, export_bytes: bytes) -> None:
    empty_web.ctx.uploads.limit = len(export_bytes) - 1
    pieces = iter([export_bytes[:50], export_bytes[50:]])  # (no Content-Length: it goes in chunks)

    sent = send(empty_web, pieces)

    assert sent.status_code == 413 and "bigger than" in sent.json()["detail"]
    assert not folder_of(empty_web).exists()


def test_a_file_that_does_not_say_how_big_it_is_is_taken_when_it_is_not_too_big(empty_web, export_bytes: bytes) -> None:
    sent = send(empty_web, iter([export_bytes[:50], export_bytes[50:]]))

    assert sent.status_code == 200 and sent.json()["bytes"] == len(export_bytes)


def test_not_enough_room_is_refused_and_says_how_much_is_needed(empty_web, export_bytes: bytes) -> None:
    empty_web.ctx.uploads._free = lambda _path: 1024

    sent = send(empty_web, export_bytes)

    assert sent.status_code == 507 and "There is not enough room on the server" in sent.json()["detail"]
    assert not folder_of(empty_web).exists()


def test_a_disk_that_fills_up_while_the_file_is_written_is_told_in_words_and_nothing_is_left(empty_web, export_bytes: bytes, monkeypatch: pytest.MonkeyPatch) -> None:
    def full(self, chunk):
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(Incoming, "write", full)

    sent = send(empty_web, export_bytes)

    assert sent.status_code == 507 and sent.json()["detail"] == "The file could not be written on the server (No space left on device)."
    assert not folder_of(empty_web).exists()


def test_a_second_file_while_one_is_being_sent_is_refused(empty_web, export_bytes: bytes) -> None:
    with empty_web.ctx.uploads.receive(NAME, None):
        sent = send(empty_web, export_bytes)

    assert sent.status_code == 409 and sent.json()["detail"] == "Another file is being sent. Wait for it to finish."


def test_it_needs_the_token_like_everything_else(tmp_path: Path, export_bytes: bytes) -> None:
    web = build_web(tmp_path, None, token="secret")

    without = send(web, export_bytes)
    with_token = send(web, export_bytes, headers={"x-mtk-token": "secret"})

    assert without.status_code == 401 and with_token.status_code == 200
    assert Path(with_token.json()["path"]).exists()


# ============================================================================================================================== the route itself


def run_route(web, pieces, name: str = NAME, headers: dict | None = None):
    async def stream():
        for piece in pieces:
            if isinstance(piece, BaseException):
                raise piece
            yield piece

    request = SimpleNamespace(headers=headers or {}, stream=stream)
    return asyncio.run(history_router.import_upload(request, name, web.ctx))


def test_the_pieces_of_a_request_are_written_a_megabyte_at_a_time_not_one_by_one(empty_web, export_bytes: bytes, monkeypatch: pytest.MonkeyPatch) -> None:
    written: list[int] = []
    real = Incoming.write
    monkeypatch.setattr(Incoming, "write", lambda self, chunk: (written.append(len(chunk)), real(self, chunk))[1])
    monkeypatch.setattr(history_router, "UPLOAD_PIECE", 100)
    pieces = [export_bytes[start:start + 50] for start in range(0, len(export_bytes), 50)]

    answer = run_route(empty_web, pieces)

    assert sum(written) == len(export_bytes) and answer["bytes"] == len(export_bytes)
    assert all(size >= 100 for size in written[:-1]) and written[0] == 100, written  # (the second piece makes exactly 100: that is enough)


def test_a_piece_is_a_megabyte() -> None:
    assert history_router.UPLOAD_PIECE == 2**20


def test_a_request_that_ends_with_less_than_a_piece_still_writes_the_rest(empty_web, export_bytes: bytes) -> None:
    answer = run_route(empty_web, [export_bytes])

    assert Path(answer["path"]).read_bytes() == export_bytes


def test_a_browser_that_goes_away_part_way_leaves_nothing_and_the_next_file_is_taken(empty_web, export_bytes: bytes) -> None:
    with pytest.raises(HTTPException) as caught:
        run_route(empty_web, [export_bytes[:30], ClientDisconnect()])

    assert caught.value.status_code == 400 and caught.value.detail == "The upload was stopped before the whole file arrived."
    assert not folder_of(empty_web).exists()
    assert run_route(empty_web, [export_bytes])["bytes"] == len(export_bytes)


def test_a_size_that_is_not_a_number_is_a_size_that_was_not_said(empty_web, export_bytes: bytes) -> None:
    for said in ("", "-5", "5.0", "abc", "²", " 12"):
        assert history_router._declared_size(SimpleNamespace(headers={"content-length": said})) is None, said
    assert history_router._declared_size(SimpleNamespace(headers={"content-length": "0"})) == 0
    assert history_router._declared_size(SimpleNamespace(headers={"content-length": "1234"})) == 1234
    assert history_router._declared_size(SimpleNamespace(headers={})) is None


def test_the_name_that_is_told_back_has_no_folder_and_no_control_characters(empty_web, export_bytes: bytes) -> None:
    answer = run_route(empty_web, [export_bytes], name="C:\\Users\\me\\Downloads\\da\x00ta.zip")

    assert answer["name"] == "data.zip"


def test_the_app_makes_the_store_in_its_own_folder_of_the_data_folder(empty_web) -> None:
    assert isinstance(empty_web.ctx.uploads, Uploads)
    assert empty_web.ctx.uploads.folder == empty_web.ctx.data_dir / "tmp" / "uploads"
    assert uploads_module.MAX_BYTES == empty_web.ctx.uploads.limit


def test_what_an_earlier_run_left_is_gone_when_the_app_starts(tmp_path: Path) -> None:
    folder = tmp_path / "tmp" / "uploads"
    folder.mkdir(parents=True)
    (folder / "upload-0123456789abcdef.zip").write_bytes(b"PK")

    web = build_web(tmp_path, None)

    assert not folder.exists() and web.ctx.uploads.folder == folder
