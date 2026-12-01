"""The ZIP that a browser sends to be imported (musictoolkit/web/uploads.py): what is taken, what is refused and why, and that nothing is left behind by a file that was not."""

from __future__ import annotations

import io
import os
import re
import time
import zipfile
from pathlib import Path

import pytest

from musictoolkit.web.uploads import FILE_NAME, MAX_BYTES, ROOM, STALE, Incoming, UploadRefused, Uploads, leaf, shown_name, size_words

GB = 1024**3
MB = 1024**2
NAME = "my_spotify_data.zip"


def a_zip(entries: dict[str, bytes] | None = None) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, data in (entries or {"Spotify Extended Streaming History/Streaming_History_Audio_2024_0.json": b"[]"}).items():
            archive.writestr(name, data)
    return buffer.getvalue()


class Clock:
    """The time the store goes by: now, as the files it just wrote say it is, and then whatever a test makes of it."""

    def __init__(self) -> None:
        self.now = time.time()

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    return tmp_path / "tmp" / "uploads"


def make(folder: Path, free: int = 10 * GB, **options) -> Uploads:
    return Uploads(folder, free=lambda _path: free, **options)


def send(store: Uploads, data: bytes, name: str = NAME, declared: int | None = -1, piece: int = 7) -> Path:
    """What the route does: every piece, then the end."""
    with store.receive(name, len(data) if declared == -1 else declared) as incoming:
        for start in range(0, len(data), piece):
            incoming.write(data[start:start + piece])
        return incoming.finish()


def refused(call) -> UploadRefused:
    with pytest.raises(UploadRefused) as caught:
        call()
    return caught.value


def left(folder: Path) -> list[str]:
    return sorted(entry.name for entry in folder.iterdir()) if folder.exists() else []


# ============================================================================================================================== a file that is taken


def test_a_zip_is_kept_whole_under_a_name_of_the_programs_own_in_its_own_folder(folder: Path) -> None:
    store = make(folder)
    data = a_zip()

    path = send(store, data)

    assert path.parent == folder and FILE_NAME.fullmatch(path.name) and path.name != NAME
    assert path.read_bytes() == data
    assert left(folder) == [path.name], "no half-written file is left beside it"
    assert store.is_upload(path)


@pytest.mark.skipif(os.name == "nt", reason="Windows has no such modes")
def test_only_the_account_that_runs_the_server_can_read_it(folder: Path) -> None:
    path = send(make(folder), a_zip())

    assert (path.stat().st_mode & 0o777) == 0o600


def test_two_files_have_two_names(folder: Path) -> None:
    store = make(folder)

    first, second = send(store, a_zip()), send(store, a_zip())

    assert first != second and sorted(left(folder)) == sorted([first.name, second.name])


def test_a_file_while_it_is_written_is_a_partial_one_and_the_folder_is_not_there_before_it_is_needed(folder: Path) -> None:
    store = make(folder)
    assert not folder.exists()

    with store.receive(NAME, None) as incoming:
        incoming.write(b"PK")
        (name,) = left(folder)
        assert re.fullmatch(r"upload-[0-9a-f]{16}\.zip\.partial", name)


@pytest.mark.parametrize("name", ["export.ZIP", "C:\\Users\\me\\Downloads\\my_spotify_data.zip", "/home/me/my_spotify_data.zip", "my data (1).zip", "x.zip"])
def test_a_name_that_ends_in_zip_in_any_case_and_with_any_folder_before_it_is_taken(folder: Path, name: str) -> None:
    assert send(make(folder), a_zip(), name=name).exists()


def test_a_long_name_that_ends_in_zip_is_taken_though_it_is_told_back_shorter(folder: Path) -> None:
    name = "a" * 200 + ".zip"

    assert send(make(folder), a_zip(), name=name).exists()
    assert len(shown_name(name)) == 80 and shown_name(name) == "a" * 80


def test_a_size_that_was_not_said_is_taken_and_so_is_the_exact_size_that_was_said(folder: Path) -> None:
    store = make(folder)
    data = a_zip()

    assert send(store, data, declared=None).exists()
    assert send(store, data, declared=len(data)).exists()


# ============================================================================================================================== a file that is refused


@pytest.mark.parametrize("name", ["", "export.txt", "export.zip.exe", "zip", "export.zip/", ".zip.", "export.zi"])
def test_a_name_that_does_not_say_zip_is_refused_before_anything_is_written(folder: Path, name: str) -> None:
    problem = refused(lambda: send(make(folder), a_zip(), name=name))

    assert problem.status == 422 and "ends in .zip" in problem.message
    assert not folder.exists()


def test_a_name_that_is_a_zip_only_by_its_folder_is_not_one(folder: Path) -> None:
    assert refused(lambda: send(make(folder), a_zip(), name="a.zip/readme")).status == 422


def test_a_file_that_says_it_is_too_big_is_refused_before_anything_is_written_and_exactly_the_limit_is_not_too_big(folder: Path) -> None:
    store = make(folder, free=100 * GB)

    problem = refused(lambda: store.receive(NAME, 3 * GB).__enter__())

    assert problem.status == 413
    assert problem.message == "That file is 3.0 GB, which is more than a Spotify export can be (the most that is taken is 2.0 GB). Is it the right file?"
    assert not folder.exists()
    assert refused(lambda: store.receive(NAME, 2 * GB + 1).__enter__()).status == 413
    with store.receive(NAME, 2 * GB) as incoming:  # (the limit itself is let in)
        assert isinstance(incoming, Incoming)


def test_a_file_that_turns_out_bigger_than_the_limit_is_stopped_at_the_byte_and_nothing_is_left(folder: Path) -> None:
    store = make(folder, limit=3 * MB)

    def too_much():
        with store.receive(NAME, None) as incoming:
            incoming.write(b"x" * (3 * MB))  # (exactly the limit is fine)
            incoming.write(b"y")

    problem = refused(too_much)

    assert problem.status == 413
    assert problem.message == "That file is bigger than 3 MB, which is more than a Spotify export can be. Is it the right file?"
    assert left(folder) == []


def test_a_file_that_is_all_there_is_to_the_limit_is_taken(folder: Path) -> None:
    store = make(folder, limit=len(a_zip()))

    assert send(store, a_zip()).exists()


def test_the_limit_is_what_the_import_reads_at_most() -> None:
    from musictoolkit.history import spotify_import

    assert MAX_BYTES == spotify_import.MAX_EXPORT_BYTES == 2 * GB


def test_a_file_that_is_not_a_zip_is_refused_when_it_is_whole_and_nothing_is_left(folder: Path) -> None:
    problem = refused(lambda: send(make(folder), b"this is not a zip file at all"))

    assert problem.status == 422 and problem.message == "That is not a ZIP file. Choose the ZIP that Spotify sent you."
    assert left(folder) == []


def test_an_empty_file_is_refused_and_nothing_is_left(folder: Path) -> None:
    problem = refused(lambda: send(make(folder), b""))

    assert problem.status == 422 and problem.message == "That file is empty."
    assert left(folder) == []


def test_not_enough_room_is_refused_with_how_much_there_is_and_how_much_is_needed(folder: Path) -> None:
    store = make(folder, free=100 * MB)

    problem = refused(lambda: store.receive(NAME, 100 * MB).__enter__())

    assert problem.status == 507
    assert problem.message == "There is not enough room on the server for that file: it needs 356 MB free and there is 100 MB."
    assert left(folder) == []


def test_one_byte_less_than_the_room_that_is_needed_is_not_enough_and_exactly_it_is(folder: Path) -> None:
    assert refused(lambda: make(folder, free=100 * MB + ROOM - 1).receive(NAME, 100 * MB).__enter__()).status == 507
    with make(folder, free=100 * MB + ROOM).receive(NAME, 100 * MB) as incoming:
        assert isinstance(incoming, Incoming)


def test_when_the_size_was_not_said_the_room_that_stays_free_is_what_is_asked_for(folder: Path) -> None:
    assert refused(lambda: make(folder, free=ROOM - 1).receive(NAME, None).__enter__()).status == 507
    with make(folder, free=ROOM).receive(NAME, None) as incoming:
        assert isinstance(incoming, Incoming)


def test_the_room_is_asked_about_the_folder_that_is_written_in(folder: Path) -> None:
    asked: list[Path] = []
    store = Uploads(folder, free=lambda path: asked.append(path) or 10 * GB)

    send(store, a_zip())

    assert asked == [folder]


# ============================================================================================================================== one at a time


def test_a_second_file_while_one_is_being_sent_is_refused_and_the_first_goes_on(folder: Path) -> None:
    store = make(folder)

    with store.receive(NAME, None) as first:
        first.write(a_zip())
        problem = refused(lambda: store.receive("other.zip", None).__enter__())
        assert problem.status == 409 and problem.message == "Another file is being sent. Wait for it to finish."
        assert refused(lambda: store.receive("not a zip", None).__enter__()).status == 422
        assert refused(lambda: store.receive("other.zip", None).__enter__()).status == 409, "a refusal does not let the next one in"
        path = first.finish()

    assert path.exists() and send(store, a_zip()).exists(), "the next one is taken when the first has ended"


def test_a_file_that_failed_lets_the_next_one_in(folder: Path) -> None:
    store = make(folder)
    refused(lambda: send(store, b"not a zip"))

    assert send(store, a_zip()).exists()


def test_a_refusal_for_lack_of_room_lets_the_next_one_in(folder: Path) -> None:
    store = Uploads(folder, free=lambda _path: 0)
    refused(lambda: store.receive(NAME, None).__enter__())
    store._free = lambda _path: 10 * GB

    assert send(store, a_zip()).exists()


def test_an_error_while_a_file_is_written_takes_the_partial_away_and_lets_the_next_one_in(folder: Path) -> None:
    store = make(folder)

    with pytest.raises(OSError):
        with store.receive(NAME, None) as incoming:
            incoming.write(b"PK")
            raise OSError(28, "No space left on device")

    assert left(folder) == [] and not folder.exists()
    assert send(store, a_zip()).exists()


def test_a_file_that_is_given_up_part_way_leaves_nothing(folder: Path) -> None:
    store = make(folder)

    with pytest.raises(KeyboardInterrupt):
        with store.receive(NAME, None) as incoming:
            incoming.write(b"PK")
            raise KeyboardInterrupt

    assert left(folder) == []
    assert send(store, a_zip()).exists()


# ============================================================================================================================== what is kept and what is taken away


def test_what_an_earlier_run_left_is_taken_away_when_the_server_starts(folder: Path) -> None:
    folder.mkdir(parents=True)
    (folder / "upload-0123456789abcdef.zip").write_bytes(a_zip())
    (folder / "upload-fedcba9876543210.zip.partial").write_bytes(b"PK")
    (folder / "anything-else").write_bytes(b"x")

    make(folder)

    assert not folder.exists()


def test_starting_with_no_folder_is_fine(folder: Path) -> None:
    make(folder)

    assert not folder.exists()


def test_an_upload_nobody_used_is_taken_away_when_a_later_one_comes_more_than_a_few_hours_after(folder: Path) -> None:
    clock = Clock()
    store = make(folder, now=clock)
    old, recent = send(store, a_zip()), send(store, a_zip())
    os.utime(old, (clock.now - STALE - 1, clock.now - STALE - 1))
    os.utime(recent, (clock.now - STALE + 60, clock.now - STALE + 60))

    new = send(store, a_zip())

    assert not old.exists() and recent.exists() and new.exists()


def test_exactly_the_stale_time_is_not_yet_stale(folder: Path) -> None:
    clock = Clock()
    store = make(folder, now=clock)
    edge = send(store, a_zip())
    os.utime(edge, (clock.now - STALE, clock.now - STALE))

    send(store, a_zip())

    assert edge.exists()


def test_the_stale_time_is_a_few_hours() -> None:
    assert STALE == 6 * 3600


def test_a_stale_file_makes_room_before_the_room_is_looked_at(folder: Path) -> None:
    clock = Clock()
    seen: list[bool] = []
    old = folder / "upload-0123456789abcdef.zip"
    store = Uploads(folder, now=clock, free=lambda _path: seen.append(old.exists()) or 10 * GB)
    folder.mkdir(parents=True)
    old.write_bytes(a_zip())
    os.utime(old, (clock.now - STALE - 1, clock.now - STALE - 1))

    send(store, a_zip())

    assert seen == [False]


def test_a_used_upload_is_discarded_and_the_folder_goes_with_the_last_of_them(folder: Path) -> None:
    store = make(folder)
    first, second = send(store, a_zip()), send(store, a_zip())

    store.discard(first)
    assert not first.exists() and second.exists() and folder.is_dir()

    store.discard(second)
    assert not second.exists() and not folder.exists()


def test_discarding_what_is_already_gone_is_not_an_error(folder: Path) -> None:
    store = make(folder)
    path = send(store, a_zip())
    store.discard(path)

    store.discard(path)


def test_only_a_file_of_the_programs_own_making_in_its_own_folder_is_ever_deleted(tmp_path: Path, folder: Path) -> None:
    store = make(folder)
    kept = send(store, a_zip())
    outside = tmp_path / "upload-0123456789abcdef.zip"  # (the right kind of name, the wrong folder)
    outside.write_bytes(a_zip())
    elsewhere = folder / "notes.zip"  # (the right folder, the wrong kind of name)
    elsewhere.write_bytes(a_zip())
    sneaky = folder / ".." / "uploads" / kept.name  # (the right file, reached the long way: it is the same file)
    longer = folder / "upload-0123456789abcdef.zip.partial"
    longer.write_bytes(b"PK")
    padded = folder / "upload-0123456789abcdef0.zip"
    padded.write_bytes(b"PK")

    for path in (outside, elsewhere, folder, longer, padded, tmp_path / "export.zip"):
        store.discard(path)
        assert not store.is_upload(path)

    assert outside.exists() and elsewhere.exists() and longer.exists() and padded.exists() and kept.exists() and folder.is_dir()
    assert store.is_upload(sneaky)


def test_a_name_must_match_whole_to_be_one_of_the_programs() -> None:
    assert FILE_NAME.fullmatch("upload-0123456789abcdef.zip")
    for name in ("upload-0123456789abcde.zip", "upload-0123456789abcdef0.zip", "upload-0123456789ABCDEF.zip", "upload-0123456789abcdeg.zip", "xupload-0123456789abcdef.zip", "upload-0123456789abcdef.zip.partial", "upload-0123456789abcdef.ZIP", "upload-0123456789abcdef.zipx"):
        assert not FILE_NAME.fullmatch(name), name


def test_the_name_that_is_made_is_one_that_is_recognised_as_its_own(folder: Path) -> None:
    for _ in range(5):
        assert re.fullmatch(r"upload-[0-9a-f]{16}\.zip", send(make(folder), a_zip()).name)


# ============================================================================================================================== words


def test_a_name_is_told_back_without_its_folder_or_anything_that_is_not_text() -> None:
    assert leaf("C:\\Users\\me\\Downloads\\my_spotify_data.zip") == "my_spotify_data.zip"
    assert leaf("/home/me/../you/data.zip") == "data.zip"
    assert leaf("a\\b/c\\d.zip") == "d.zip"
    assert leaf("da\x00ta\x1b[31m.zip\n") == "data[31m.zip"
    assert leaf("  spaced name.zip  ") == "spaced name.zip"
    assert leaf("évènement ♪.zip") == "évènement ♪.zip"
    assert shown_name("x" * 80) == "x" * 80 and shown_name("x" * 81) == "x" * 80


def test_sizes_are_told_in_megabytes_until_a_gigabyte_and_then_in_gigabytes() -> None:
    assert size_words(0) == "0 MB" and size_words(1.4 * MB) == "1 MB" and size_words(1.6 * MB) == "2 MB"
    assert size_words(GB - 1) == "1,024 MB" and size_words(GB) == "1.0 GB" and size_words(2.5 * GB) == "2.5 GB"
    assert size_words(1500 * GB) == "1,500.0 GB"


def test_the_limits_are_what_the_page_is_told() -> None:
    assert (MAX_BYTES, ROOM) == (2 * GB, 256 * MB)
