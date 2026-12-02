"""Emptying the trash of a drive: what it takes, what it never touches, what it counts, and what it says when it cannot."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from musictoolkit import emptytrash

linked = pytest.mark.skipif(not hasattr(os, "symlink") or os.name == "nt", reason="links need a Linux file system")


def put(root: Path, name: str, data: bytes | str = b"x") -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data if isinstance(data, bytes) else data.encode())
    return path


def tree(root: Path) -> list[str]:
    return sorted(path.relative_to(root).as_posix() for path in root.rglob("*"))  # (with slashes on any system)


@pytest.fixture
def drive(tmp_path: Path) -> Path:
    mount = tmp_path / "drive"
    mount.mkdir()
    return mount


# ============================================================================================================================== what it takes


def test_what_is_in_the_trash_is_removed_and_counted_and_its_folders_stay(drive: Path) -> None:
    put(drive, ".Trash-999/files/Album.zip", b"z" * 1000)
    put(drive, ".Trash-999/files/Folder/one.mp3", b"m" * 200)
    put(drive, ".Trash-999/files/Folder/deeper/two.mp3", b"m" * 30)
    put(drive, ".Trash-999/info/Album.zip.trashinfo", "[Trash Info]\nPath=/srv/music/library/_new/Album.zip\n")
    put(drive, ".Trash-999/info/Folder.trashinfo", "[Trash Info]")
    put(drive, ".Trash-999/directorysizes", "230 1 Folder\n")
    info_bytes = len("[Trash Info]\nPath=/srv/music/library/_new/Album.zip\n") + len("[Trash Info]") + len("230 1 Folder\n")

    done = emptytrash.empty(str(drive))

    assert (done.freed, done.removed) == (1230 + info_bytes, 6)
    assert (done.problems, done.problems_total) == ([], 0)
    assert tree(drive) == [".Trash-999", ".Trash-999/files", ".Trash-999/info"]


def test_the_trash_of_every_account_is_emptied(drive: Path) -> None:
    put(drive, ".Trash-999/files/a.zip", b"a" * 10)
    put(drive, ".Trash-1000/files/b.zip", b"b" * 20)
    put(drive, ".Trash-1000/info/b.zip.trashinfo", b"i" * 5)

    done = emptytrash.empty(str(drive))

    assert (done.freed, done.removed) == (35, 3)
    assert tree(drive) == [".Trash-1000", ".Trash-1000/files", ".Trash-1000/info", ".Trash-999", ".Trash-999/files"]


def test_a_trash_with_nothing_in_it_and_a_drive_with_no_trash_free_nothing(drive: Path) -> None:
    (drive / ".Trash-999" / "files").mkdir(parents=True)
    calls: list[tuple[int, int]] = []

    first = emptytrash.empty(str(drive), progress=lambda done, total: calls.append((done, total)))
    second = emptytrash.empty(str(drive / "not there"))

    assert (first.freed, first.removed, first.problems_total) == (0, 0, 0) and (second.freed, second.removed) == (0, 0)
    assert calls == [(0, 0)]


def test_what_is_outside_the_trash_folders_is_never_touched(drive: Path) -> None:
    keep = [
        put(drive, "library/song.mp3"), put(drive, "library/_new/Album.zip"), put(drive, ".Trash/files/shared.txt"), put(drive, ".Trash-abc/files/x"), put(drive, ".Trash-/files/x"),
        put(drive, "Trash-999/files/x"), put(drive, ".Trashes/files/x"), put(drive, ".Trash-999x/files/x"), put(drive, "x.Trash-999/files/x"), put(drive, ".Trash-999/other/x"),
        put(drive, ".Trash-999/loose.txt"), put(drive, "sub/.Trash-999/files/x"),
    ]
    put(drive, ".Trash-999/files/gone.zip")

    emptytrash.empty(str(drive))

    assert all(path.exists() for path in keep)
    assert not (drive / ".Trash-999" / "files" / "gone.zip").exists()


def test_a_trash_folder_that_is_a_plain_file_is_left_alone(drive: Path) -> None:
    file = put(drive, ".Trash-5", b"not a folder")

    done = emptytrash.empty(str(drive))

    assert file.read_bytes() == b"not a folder" and (done.freed, done.removed, done.problems_total) == (0, 0, 0)


def test_the_folders_that_the_specification_names_are_the_only_ones_looked_in(drive: Path) -> None:
    assert emptytrash.CONTENTS == ("files", "info")
    other = put(drive, ".Trash-999/expunged/x")

    emptytrash.empty(str(drive))

    assert other.exists()


# ============================================================================================================================== links


@linked
def test_a_link_in_the_trash_is_removed_and_what_it_points_at_is_not(tmp_path: Path, drive: Path) -> None:
    outside = tmp_path / "outside"
    precious = put(outside, "precious.mp3", b"p" * 500)
    (drive / ".Trash-999" / "files").mkdir(parents=True)
    os.symlink(outside, drive / ".Trash-999" / "files" / "to-a-folder")
    os.symlink(precious, drive / ".Trash-999" / "files" / "to-a-file")

    done = emptytrash.empty(str(drive))

    assert precious.read_bytes() == b"p" * 500 and (outside / "precious.mp3").exists()
    assert tree(drive) == [".Trash-999", ".Trash-999/files"] and done.removed == 2
    assert done.freed == len(str(outside)) + len(str(precious))  # (a link is as big as the path it holds: not as big as what it points at)


@linked
def test_a_link_inside_a_folder_of_the_trash_is_removed_with_the_folder_and_not_followed(tmp_path: Path, drive: Path) -> None:
    outside = tmp_path / "outside"
    precious = put(outside, "precious.mp3", b"p" * 500)
    put(drive, ".Trash-999/files/Album/one.mp3", b"m" * 10)
    os.symlink(outside, drive / ".Trash-999" / "files" / "Album" / "link")

    done = emptytrash.empty(str(drive))

    assert precious.exists() and not (drive / ".Trash-999" / "files" / "Album").exists()
    assert done.removed == 2 and done.freed == 10 + len(str(outside))  # (the link is as big as the path it holds, and what it points at is not looked in)


@linked
def test_a_trash_folder_that_is_a_link_is_not_followed(tmp_path: Path, drive: Path) -> None:
    elsewhere = tmp_path / "elsewhere"
    precious = put(elsewhere, "files/precious.mp3", b"p" * 500)
    os.symlink(elsewhere, drive / ".Trash-1000")

    done = emptytrash.empty(str(drive))

    assert precious.exists() and (drive / ".Trash-1000").is_symlink() and (done.freed, done.removed) == (0, 0)


@linked
def test_a_files_folder_that_is_a_link_is_not_followed(tmp_path: Path, drive: Path) -> None:
    elsewhere = tmp_path / "elsewhere"
    precious = put(elsewhere, "precious.mp3", b"p" * 500)
    (drive / ".Trash-999").mkdir()
    os.symlink(elsewhere, drive / ".Trash-999" / "files")

    done = emptytrash.empty(str(drive))

    assert precious.exists() and (done.freed, done.removed) == (0, 0)


@linked
def test_the_directorysizes_that_is_a_link_is_removed_as_a_link(tmp_path: Path, drive: Path) -> None:
    precious = put(tmp_path, "precious.txt", b"p" * 50)
    (drive / ".Trash-999").mkdir()
    os.symlink(precious, drive / ".Trash-999" / "directorysizes")

    emptytrash.empty(str(drive))

    assert precious.exists() and not os.path.lexists(drive / ".Trash-999" / "directorysizes")


# ============================================================================================================================== what cannot be removed


def test_what_cannot_be_removed_is_left_and_told_with_the_reason_and_the_rest_is_removed(drive: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    put(drive, ".Trash-1000/files/theirs.zip", b"t" * 100)
    put(drive, ".Trash-999/files/mine.zip", b"m" * 10)
    real = emptytrash._remove

    def refuse(path: str) -> None:
        if path.endswith("theirs.zip"):
            raise PermissionError(13, "Permission denied")
        real(path)

    monkeypatch.setattr(emptytrash, "_remove", refuse)

    done = emptytrash.empty(str(drive))

    assert (done.freed, done.removed) == (10, 1)
    assert done.problems == [{"name": ".Trash-1000/files/theirs.zip", "error": "Permission denied"}] and done.problems_total == 1
    assert (drive / ".Trash-1000" / "files" / "theirs.zip").exists() and not (drive / ".Trash-999" / "files" / "mine.zip").exists()


def test_a_folder_that_cannot_be_read_is_told_by_its_name(drive: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    put(drive, ".Trash-1000/files/theirs.zip")
    put(drive, ".Trash-999/files/mine.zip")
    real = os.listdir

    def listing(path):
        if Path(path).as_posix().endswith(".Trash-1000/files"):
            raise PermissionError(13, "Permission denied")
        return real(path)

    monkeypatch.setattr(os, "listdir", listing)

    done = emptytrash.empty(str(drive))

    assert done.problems == [{"name": ".Trash-1000/files", "error": "Permission denied"}] and done.removed == 1


def test_an_error_with_no_text_is_told_by_what_python_says(drive: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    put(drive, ".Trash-999/files/x.zip")
    monkeypatch.setattr(emptytrash, "_remove", lambda path: (_ for _ in ()).throw(OSError("it broke")))

    done = emptytrash.empty(str(drive))

    assert done.problems == [{"name": ".Trash-999/files/x.zip", "error": "it broke"}]


def test_only_the_first_problems_are_told_and_all_are_counted(drive: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for number in range(5):
        put(drive, f".Trash-999/files/{number}.zip")
    monkeypatch.setattr(emptytrash, "SHOWN_PROBLEMS", 2)
    monkeypatch.setattr(emptytrash, "_remove", lambda path: (_ for _ in ()).throw(PermissionError(13, "Permission denied")))

    done = emptytrash.empty(str(drive))

    assert [problem["name"] for problem in done.problems] == [".Trash-999/files/0.zip", ".Trash-999/files/1.zip"] and done.problems_total == 5


def test_the_number_of_problems_that_are_told_is_a_hundred() -> None:
    assert emptytrash.SHOWN_PROBLEMS == 100


# ============================================================================================================================== progress and stopping


def test_progress_is_told_before_each_thing_and_at_the_end(drive: Path) -> None:
    put(drive, ".Trash-999/files/a.zip")
    put(drive, ".Trash-999/files/b.zip")
    put(drive, ".Trash-999/info/a.zip.trashinfo")
    put(drive, ".Trash-999/directorysizes")
    calls: list[tuple[int, int]] = []

    emptytrash.empty(str(drive), progress=lambda done, total: calls.append((done, total)))

    assert calls == [(0, 4), (1, 4), (2, 4), (3, 4), (4, 4)]


def test_a_check_that_raises_stops_it_before_the_next_thing(drive: Path) -> None:
    for name in ("a", "b", "c"):
        put(drive, f".Trash-999/files/{name}.zip")
    seen = []

    def check() -> None:
        seen.append(1)
        if len(seen) == 2:
            raise RuntimeError("stopped")

    with pytest.raises(RuntimeError, match="stopped"):
        emptytrash.empty(str(drive), check=check)

    assert [path.name for path in sorted((drive / ".Trash-999" / "files").iterdir())] == ["b.zip", "c.zip"]  # (a was removed, b was being asked about)


def test_the_things_in_a_trash_are_removed_in_the_order_of_their_names(drive: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("c", "a", "b"):
        put(drive, f".Trash-999/files/{name}.zip")
    order: list[str] = []
    real = emptytrash._remove

    def watch(path: str) -> None:
        order.append(os.path.basename(path))
        real(path)

    monkeypatch.setattr(emptytrash, "_remove", watch)
    monkeypatch.setattr(os, "listdir", lambda path: ["c.zip", "a.zip", "b.zip"])  # (a file system lists in any order it likes)

    emptytrash.empty(str(drive))

    assert order == ["a.zip", "b.zip", "c.zip"]


# ============================================================================================================================== which folders are a trash


def test_the_folders_of_a_drive_that_are_a_trash(drive: Path) -> None:
    for name in (".Trash-1001", ".Trash-999", ".Trash-1000", ".Trash", ".Trash-abc", "Trash-1", ".Trash-1x", ".Trashes"):
        (drive / name).mkdir()
    put(drive, ".Trash-7", b"a file")

    assert [os.path.basename(path) for path in emptytrash.folders(str(drive))] == [".Trash-1000", ".Trash-1001", ".Trash-999"]
    assert emptytrash.folders(str(drive / "nothing")) == []


def test_what_is_counted_is_what_a_folder_holds_and_not_the_folder(drive: Path) -> None:
    put(drive, ".Trash-999/files/Album/a.mp3", b"a" * 7)
    put(drive, ".Trash-999/files/Album/sub/b.mp3", b"b" * 8)
    (drive / ".Trash-999" / "files" / "Album" / "empty").mkdir()

    done = emptytrash.empty(str(drive))

    assert (done.freed, done.removed) == (15, 2)


def test_it_says_what_it_did_as_a_plain_dictionary() -> None:
    done = emptytrash.Emptied(removed=2, freed=30, problems=[{"name": "x", "error": "y"}], problems_total=1)

    assert done.to_dict() == {"removed": 2, "freed": 30, "problems": [{"name": "x", "error": "y"}], "problems_total": 1}


@linked
def test_a_directorysizes_that_is_a_link_to_nothing_is_removed_too(drive: Path) -> None:
    (drive / ".Trash-999").mkdir()
    os.symlink(drive / "not-there", drive / ".Trash-999" / "directorysizes")

    emptytrash.empty(str(drive))

    assert not os.path.lexists(drive / ".Trash-999" / "directorysizes")


def test_the_problems_of_a_trash_that_cannot_be_listed_are_told_for_each_of_its_two_folders(drive: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    put(drive, ".Trash-1000/files/x")
    put(drive, ".Trash-1000/info/x.trashinfo")
    monkeypatch.setattr(os, "listdir", lambda path: (_ for _ in ()).throw(PermissionError(13, "Permission denied")))

    done = emptytrash.empty(str(drive))

    assert [problem["name"] for problem in done.problems] == [".Trash-1000/files", ".Trash-1000/info"] and done.removed == 0


def test_a_drive_that_may_not_be_listed_has_no_trash_to_empty(drive: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    put(drive, ".Trash-999/files/x.zip")
    monkeypatch.setattr(os, "scandir", lambda path: (_ for _ in ()).throw(PermissionError(13, "Permission denied")))

    assert emptytrash.folders(str(drive)) == [] and emptytrash.empty(str(drive)).removed == 0


def test_a_thing_that_is_not_there_is_nothing_to_count(drive: Path) -> None:
    assert emptytrash._measure(str(drive / "gone")) == (0, 0)


def test_the_directorysizes_that_cannot_be_removed_is_told_by_its_place(drive: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    put(drive, ".Trash-999/directorysizes", "5 1 x\n")
    real = emptytrash._remove
    monkeypatch.setattr(emptytrash, "_remove", lambda path: (_ for _ in ()).throw(PermissionError(13, "Permission denied")) if path.endswith("directorysizes") else real(path))

    done = emptytrash.empty(str(drive))

    assert done.problems == [{"name": ".Trash-999/directorysizes", "error": "Permission denied"}]
