"""Add music: the album zips that a store gave you are unpacked inside the library folder (ingest/unpack.py).

A zip is somebody else's file, so most of this is what must not happen: nothing is written outside the folder it goes into, no link is made, no program is kept,
nothing is written over what is there, and a zip that cannot be unpacked whole is not unpacked at all (and is left where it was, with the reason)."""

from __future__ import annotations

import errno
import io
import os
import random
import stat
import zipfile
from pathlib import Path

import pytest

from musictoolkit.ingest import unpack
from musictoolkit.ingest.unpack import Refused, look, make_folder, size_in_words, unpack_folder

SONG = bytes(range(251)) * 40  # about 10 KB that does not shrink to nothing


def make_zip(path: Path, files: dict[str, bytes | None], *, method: int = zipfile.ZIP_STORED) -> Path:
    """A zip with these members (a name that ends in a slash, or a value of None, is a folder)."""
    with zipfile.ZipFile(path, "w", method) as archive:
        for name, data in files.items():
            if data is None or name.endswith("/"):
                archive.writestr(zipfile.ZipInfo(name if name.endswith("/") else name + "/"), b"")
            else:
                archive.writestr(zipfile.ZipInfo(name), data, method)
    return path


def album(folder: Path, name: str = "Aurora Vale - Northern Lights.zip", **more: bytes) -> Path:
    return make_zip(folder / name, {"01 Glacier.flac": SONG, "02 Aurora.flac": SONG + b"2", "cover.jpg": b"\xff\xd8jpeg", "notes.txt": b"hello", **more})


class Trash:
    """What the trash was asked to take."""

    def __init__(self, fail: bool = False) -> None:
        self.taken: list[str] = []
        self.fail = fail

    def __call__(self, path: Path) -> None:
        if self.fail:
            raise OSError("no trash on this drive")
        self.taken.append(path.name)
        path.unlink()


def unpack_here(folder: Path, **options):
    options.setdefault("reserve", 0)
    options.setdefault("trash", Trash())
    return unpack_folder(folder, **options)


def tree(folder: Path) -> list[str]:
    return sorted(str(p.relative_to(folder)).replace("\\", "/") for p in folder.rglob("*"))


# ---------------------------------------------------------------------------------------------------------------- looking


def test_the_folder_of_a_zip_is_named_after_it_and_cut_short_when_the_name_is_long_and_never_empty(tmp_path: Path) -> None:
    album(tmp_path, "x" * 140 + ".zip")  # (not longer: Windows does not open a path of more than 260 characters, and the folder of a temporary test is already a hundred)

    result = unpack_here(tmp_path)

    assert result.unpacked[0].folder == "x" * 120
    assert unpack._free_name(tmp_path, "   .zip") == tmp_path / "Album" and unpack._free_name(tmp_path, "Song: One?.zip") == tmp_path / "Song_ One_"


def test_a_folder_that_is_not_there_is_said_not_to_be(tmp_path: Path) -> None:
    found = look(tmp_path / "_new")
    assert found.exists is False and found.zips == [] and found.folders == [] and found.free is None


def test_it_tells_zips_from_album_folders_from_other_files_and_leaves_out_what_is_not_finished_or_hidden(tmp_path: Path) -> None:
    album(tmp_path, "B.ZIP")
    album(tmp_path, "a.zip")
    (tmp_path / "Some Album").mkdir()
    (tmp_path / "loose.flac").write_bytes(SONG)
    for unfinished in ("c.zip.part", "d.crdownload", "e.zip.tmp", "f.download"):
        (tmp_path / unfinished).write_bytes(b"half")
    (tmp_path / ".hidden").write_bytes(b"x")
    (tmp_path / "Thumbs.db").write_bytes(b"x")

    found = look(tmp_path)

    assert found.exists and [z.name for z in found.zips] == ["a.zip", "B.ZIP"]  # (by name, whatever the capitals)
    assert found.zips[0].size == (tmp_path / "a.zip").stat().st_size
    assert found.folders == ["Some Album"] and found.files == 1 and found.unfinished == 4
    assert found.free is not None and found.total is not None and found.free <= found.total
    assert found.to_dict()["zips"][0]["name"] == "a.zip"


def test_the_folder_for_new_music_is_made_open_to_the_group_that_copies_music_over(tmp_path: Path) -> None:
    made = make_folder(tmp_path / "library" / "_new")
    assert made.is_dir() and make_folder(made) == made  # (twice is no trouble)
    if os.name == "posix":
        assert stat.S_IMODE(made.stat().st_mode) & 0o775 == 0o775  # (the group can write; whether the drive keeps the "new files belong to the group" bit is up to it)


# ---------------------------------------------------------------------------------------------------------------- unpacking


def test_an_album_zip_is_unpacked_into_a_folder_of_its_name_and_the_zip_goes_to_the_trash(tmp_path: Path) -> None:
    album(tmp_path)
    trash = Trash()

    result = unpack_here(tmp_path, trash=trash)

    assert [u.zip for u in result.unpacked] == ["Aurora Vale - Northern Lights.zip"] and result.problems == []
    got = result.unpacked[0]
    assert got.folder == "Aurora Vale - Northern Lights" and got.files == 4 and got.skipped == 0 and got.zip_was == "trashed" and got.note == ""
    base = tmp_path / "Aurora Vale - Northern Lights"
    assert (base / "01 Glacier.flac").read_bytes() == SONG and (base / "02 Aurora.flac").read_bytes() == SONG + b"2"
    assert (base / "cover.jpg").read_bytes() == b"\xff\xd8jpeg" and (base / "notes.txt").read_bytes() == b"hello"
    assert trash.taken == ["Aurora Vale - Northern Lights.zip"] and not (tmp_path / "Aurora Vale - Northern Lights.zip").exists()
    assert result.to_dict()["files"] == 4 and result.to_dict()["bytes"] == got.bytes == len(SONG) * 2 + 1 + 6 + 5


def test_folders_inside_a_zip_are_kept_a_disc_per_folder(tmp_path: Path) -> None:
    make_zip(tmp_path / "Box.zip", {"Disc 1/": None, "Disc 1/01 A.flac": SONG, "Disc 2/01 B.flac": SONG, "Empty/": None})

    unpack_here(tmp_path)

    assert tree(tmp_path / "Box") == ["Disc 1", "Disc 1/01 A.flac", "Disc 2", "Disc 2/01 B.flac", "Empty"]


def test_what_is_not_music_a_picture_lyrics_a_cue_sheet_a_booklet_or_text_is_left_out_and_counted(tmp_path: Path) -> None:
    files = {"a.flac": SONG, "a.lrc": b"[00:01.00]hi", "a.cue": b"FILE", "booklet.pdf": b"%PDF", "setup.exe": b"MZ", "run.bat": b"x", "page.html": b"<b>", "readme.url": b"x", "no extension": b"x", "inner.zip": b"PK"}
    make_zip(tmp_path / "Mix.zip", files)

    result = unpack_here(tmp_path)

    assert tree(tmp_path / "Mix") == ["a.cue", "a.flac", "a.lrc", "booklet.pdf"]
    assert result.unpacked[0].files == 4 and result.unpacked[0].skipped == 6


def test_what_a_mac_puts_in_a_zip_is_left_out_so_that_what_is_not_a_song_is_not_added_as_one(tmp_path: Path) -> None:
    make_zip(tmp_path / "Mac.zip", {
        "__MACOSX/": None, "__MACOSX/Album/._01 Glacier.flac": b"\x00\x05\x16\x07", "Album/01 Glacier.flac": SONG, "Album/._02 Aurora.flac": b"x",
        ".DS_Store": b"x", "Album/.hidden/03 Drift.flac": SONG, ".git/": None,
    })

    result = unpack_here(tmp_path)

    assert tree(tmp_path / "Mac") == ["Album", "Album/01 Glacier.flac"] and result.unpacked[0].files == 1 and result.unpacked[0].skipped == 4


def test_a_link_in_a_zip_is_never_made(tmp_path: Path) -> None:
    with zipfile.ZipFile(tmp_path / "L.zip", "w") as archive:
        archive.writestr(zipfile.ZipInfo("a.flac"), SONG)
        link = zipfile.ZipInfo("secret.flac")
        link.external_attr = 0o120777 << 16  # a symbolic link, to wherever it says
        archive.writestr(link, "/etc/passwd")

    result = unpack_here(tmp_path)

    assert tree(tmp_path / "L") == ["a.flac"] and result.unpacked[0].skipped == 1 and not (tmp_path / "L" / "secret.flac").is_symlink()


def test_names_that_are_not_allowed_on_every_drive_are_written_as_organize_files_writes_them(tmp_path: Path) -> None:
    make_zip(tmp_path / "N.zip", {
        "Song: Remix?.flac": SONG, "CON.txt": b"x", "Disc\\01 Track.flac": SONG, "Why? Not!.flac": SONG, "Ends with a dot..flac": SONG,
        "Best Of.../02 Other.flac": SONG, " Padded /03 x.flac": SONG, "..../04 y.flac": SONG, "Star*Bar|Pipe<Less>.flac": SONG,
    })

    unpack_here(tmp_path)

    names = tree(tmp_path / "N")
    assert "Song_ Remix_.flac" in names and "Why_ Not!.flac" in names and "_CON.txt" in names
    assert "Disc" in names and "Disc/01 Track.flac" in names  # (a backslash is a folder, as Windows made the zip)
    assert "Ends with a dot..flac" in names  # (a dot in the middle of a name is not touched)
    assert "Best Of/02 Other.flac" in names and "Padded/03 x.flac" in names  # (a folder cannot end in a dot or a space on Windows: they are not written)
    assert "_/04 y.flac" in names  # (a name that is nothing once cleaned is still a name)
    assert "Star_Bar_Pipe_Less_.flac" in names


def test_two_names_that_come_to_one_do_not_write_one_file_over_the_other(tmp_path: Path) -> None:
    make_zip(tmp_path / "Dup.zip", {"a_b.flac": SONG, "a:b.flac": SONG + b"2", "A_B.flac": SONG + b"3"})

    result = unpack_here(tmp_path)

    assert tree(tmp_path / "Dup") == ["A_B (3).flac", "a_b (2).flac", "a_b.flac"] and result.unpacked[0].files == 3
    assert (tmp_path / "Dup" / "a_b.flac").read_bytes() == SONG


def test_nothing_is_written_over_what_is_there_a_taken_name_gets_a_number(tmp_path: Path) -> None:
    (tmp_path / "Aurora Vale - Northern Lights").mkdir()
    (tmp_path / "Aurora Vale - Northern Lights" / "01 Glacier.flac").write_bytes(b"MINE")
    album(tmp_path)

    result = unpack_here(tmp_path)

    assert result.unpacked[0].folder == "Aurora Vale - Northern Lights (2)"
    assert (tmp_path / "Aurora Vale - Northern Lights" / "01 Glacier.flac").read_bytes() == b"MINE"
    assert (tmp_path / "Aurora Vale - Northern Lights (2)" / "01 Glacier.flac").read_bytes() == SONG


def test_a_zip_of_the_same_name_unpacked_again_gets_the_next_number(tmp_path: Path) -> None:
    for _ in range(3):
        album(tmp_path)
        unpack_here(tmp_path)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["Aurora Vale - Northern Lights", "Aurora Vale - Northern Lights (2)", "Aurora Vale - Northern Lights (3)"]


def test_only_the_zips_in_the_folder_itself_are_unpacked_and_not_what_is_unfinished_or_hidden(tmp_path: Path) -> None:
    album(tmp_path, "Top.zip")
    album(tmp_path, "alpha.zip")
    album(tmp_path, "Loud.ZIP")
    (tmp_path / "Inside").mkdir()
    album(tmp_path / "Inside", "Deep.zip")
    (tmp_path / "Half.zip.part").write_bytes(b"PK half")
    (tmp_path / ".Hidden.zip").write_bytes(b"x")

    result = unpack_here(tmp_path)

    assert [u.zip for u in result.unpacked] == ["alpha.zip", "Loud.ZIP", "Top.zip"] and result.problems == []  # (in the order of the names, whatever the capitals, and whatever capitals ".zip" is written in)
    assert (tmp_path / "Inside" / "Deep.zip").exists() and (tmp_path / "Half.zip.part").exists() and (tmp_path / ".Hidden.zip").exists()


@pytest.mark.skipif(os.name != "posix", reason="modes are a Linux matter")
def test_what_is_made_is_open_to_the_group_as_the_guide_sets_the_library_up(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    asked: dict[str, int] = {}
    real_chmod = os.chmod
    monkeypatch.setattr(os, "chmod", lambda path, mode, *a, **k: (asked.__setitem__(Path(path).name, mode), real_chmod(path, mode, *a, **k))[1])
    make_zip(tmp_path / "P.zip", {"Disc 1/Part A/01 A.flac": SONG})
    old = os.umask(0o077)  # (a service that would otherwise make everything private)
    try:
        unpack_here(tmp_path)
    finally:
        os.umask(old)

    for folder in ("P", "Disc 1", "Part A"):  # (every folder it made, however deep in the zip)
        assert asked[folder] == 0o2775  # (the group's, and what is made in it is the group's too)
        assert stat.S_IMODE((tmp_path / "P" / "Disc 1" / "Part A" if folder == "Part A" else tmp_path / "P" / "Disc 1" if folder == "Disc 1" else tmp_path / "P").stat().st_mode) & 0o775 == 0o775
    assert asked["01 A.flac"] == 0o664 and stat.S_IMODE((tmp_path / "P" / "Disc 1" / "Part A" / "01 A.flac").stat().st_mode) & 0o664 == 0o664


@pytest.mark.skipif(os.name != "posix", reason="modes are a Linux matter")
def test_a_service_that_may_not_set_the_setgid_bit_still_gives_the_group_the_folders(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The guide's service has RestrictSUIDSGID=yes: a chmod that sets the setgid bit is refused. The folder is then given 775 without it."""
    real_chmod = os.chmod

    def refuses_setgid(path, mode, *args, **kwargs):
        if mode & (stat.S_ISUID | stat.S_ISGID):
            raise PermissionError(errno.EPERM, "Operation not permitted")
        return real_chmod(path, mode, *args, **kwargs)

    monkeypatch.setattr(os, "chmod", refuses_setgid)
    make_zip(tmp_path / "S.zip", {"Disc 1/01 A.flac": SONG})
    old = os.umask(0o077)  # (stricter than the guide's 0002: without the fallback the folders would stay closed to the group)
    try:
        unpack_here(tmp_path)
        made = make_folder(tmp_path / "library" / "_new")
    finally:
        os.umask(old)

    for folder in (tmp_path / "S", tmp_path / "S" / "Disc 1", made):
        assert stat.S_IMODE(folder.stat().st_mode) & 0o775 == 0o775, folder
    assert stat.S_IMODE((tmp_path / "S" / "Disc 1" / "01 A.flac").stat().st_mode) & 0o664 == 0o664


def test_the_progress_goes_up_to_the_whole_and_says_which_zip(tmp_path: Path) -> None:
    album(tmp_path, "A.zip")  # 20,092 bytes
    album(tmp_path, "B.zip", **{"setup.exe": b"MZ" * 50})  # (a file that is left out is still part of what the zip holds: 100 bytes the bar must still get past)
    (tmp_path / "C.zip").write_bytes(b"not a zip")  # (refused, and nothing to count)
    make_zip(tmp_path / "D.zip", {"readme.txt": b"hello"})  # (refused after it was looked into: its 5 bytes are over as far as the bar goes)
    album(tmp_path, "E.zip")
    seen: list[tuple[int, int, str]] = []

    unpack_here(tmp_path, progress=lambda done, total, message: seen.append((done, total, message)))

    whole = 20_092 + 20_192 + 5 + 20_092
    assert {t for _d, t, _m in seen} == {whole}
    dones = [d for d, _t, _m in seen]
    assert dones == sorted(dones) and seen[-1] == (whole, whole, "Done")
    first = {name: next(d for d, _t, m in seen if m == f"Unpacking {name}") for name in ("A.zip", "B.zip", "C.zip", "D.zip", "E.zip")}
    assert first == {"A.zip": 0, "B.zip": 20_092, "C.zip": 40_284, "D.zip": 40_284, "E.zip": 40_289}  # (each starts where the ones before it ended, whatever became of them)


# ---------------------------------------------------------------------------------------------------------------- what is refused


def refused(folder: Path, name: str) -> str:
    """Unpack the folder and return the reason that the named zip was left alone; the zip is still there and nothing was made for it."""
    before = {p.name for p in folder.iterdir()}
    result = unpack_here(folder)
    reasons = [p.reason for p in result.problems if p.zip == name]
    assert len(reasons) == 1, (result.problems, result.unpacked)
    assert (folder / name).exists(), "the zip was taken away"
    assert {p.name for p in folder.iterdir()} == before, "something was made for a zip that was refused"
    return reasons[0]


@pytest.mark.parametrize("name", ["../evil.flac", "a/../../evil.flac", "/abs/evil.flac", "C:\\evil.flac", "C:/evil.flac", "..\\evil.flac", "ok/../../../evil.flac"])
def test_a_name_that_points_outside_the_folder_is_a_reason_to_refuse_the_whole_zip(tmp_path: Path, name: str) -> None:
    inside = tmp_path / "_new"
    inside.mkdir()
    make_zip(inside / "Evil.zip", {"01 Fine.flac": SONG, name: SONG})

    assert "points outside the folder" in refused(inside, "Evil.zip")
    assert not (tmp_path / "evil.flac").exists() and not list(tmp_path.rglob("evil.flac"))


def test_a_folder_in_a_zip_that_the_drive_would_not_take_is_a_reason_to_refuse_it_and_nothing_is_left(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    make_zip(tmp_path / "Odd.zip", {"Disc 1/": None, "Disc 1/01 A.flac": SONG})

    def refuse(root, parts):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(unpack, "_ensure_dir", refuse)

    assert refused(tmp_path, "Odd.zip") == "The drive would not take a folder in it (Permission denied)."


def test_a_zip_that_needs_a_password_is_refused(tmp_path: Path) -> None:
    path = album(tmp_path, "Locked.zip")
    data = bytearray(path.read_bytes())
    at = data.index(b"PK\x01\x02")  # the first entry in the central directory: its flags are 8 bytes in
    data[at + 8] |= 0x01
    path.write_bytes(bytes(data))

    assert refused(tmp_path, "Locked.zip") == "It needs a password."


def test_a_zip_with_any_file_that_needs_a_password_is_refused_even_when_that_file_is_not_music(tmp_path: Path) -> None:
    path = make_zip(tmp_path / "Mixed.zip", {"01 Song.flac": SONG, "bonus.exe": b"MZ" * 10})
    data = bytearray(path.read_bytes())
    first = data.index(b"PK\x01\x02")
    second = data.index(b"PK\x01\x02", first + 4)  # (the central directory's entry for the second file: the one that would be left out)
    data[second + 8] |= 0x01
    path.write_bytes(bytes(data))

    assert refused(tmp_path, "Mixed.zip") == "It needs a password."


def test_something_that_is_not_a_zip_or_is_cut_short_is_refused_and_the_others_are_done(tmp_path: Path) -> None:
    (tmp_path / "Text.zip").write_text("not a zip at all")
    whole = album(tmp_path, "Whole.zip").read_bytes()
    (tmp_path / "Whole.zip").unlink()  # (it was only made to be cut: it is not one of the zips to unpack)
    (tmp_path / "Cut.zip").write_bytes(whole[: len(whole) // 2])
    album(tmp_path, "Good.zip")

    result = unpack_here(tmp_path)

    assert [u.zip for u in result.unpacked] == ["Good.zip"]
    reasons = {p.zip: p.reason for p in result.problems}
    assert set(reasons) == {"Text.zip", "Cut.zip"} and all("not a whole zip file" in r for r in reasons.values())
    assert (tmp_path / "Text.zip").exists() and (tmp_path / "Cut.zip").exists() and not (tmp_path / "Text").exists() and not (tmp_path / "Cut").exists()


def test_a_damaged_song_makes_the_whole_zip_be_left_alone_and_what_was_written_for_it_is_taken_away(tmp_path: Path) -> None:
    path = make_zip(tmp_path / "Bad.zip", {"01 Fine.flac": SONG, "02 Broken.flac": SONG[::-1]})
    data = bytearray(path.read_bytes())
    at = data.index(SONG[::-1])
    data[at + 100] ^= 0xFF  # one byte of the second song is wrong: the checksum says so only when it has been read
    path.write_bytes(bytes(data))

    reason = refused(tmp_path, "Bad.zip")

    assert "damaged" in reason and "02 Broken.flac" in reason
    assert not list(tmp_path.rglob("*.part")) and not (tmp_path / "Bad").exists()  # (the first song, which was fine, is not left behind either)


def test_a_zip_with_no_music_in_it_is_refused_whatever_else_it_holds(tmp_path: Path) -> None:
    make_zip(tmp_path / "Soft.zip", {"setup.exe": b"MZ", "readme.txt": b"hello", "cover.jpg": b"x"})

    assert refused(tmp_path, "Soft.zip") == "There is no music in it (3 files, and not one is a song)."


def test_a_zip_with_far_more_files_than_an_album_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(unpack, "MAX_MEMBERS", 3)
    make_zip(tmp_path / "Many.zip", {f"{n:02d}.flac": SONG for n in range(4)})

    assert "far more than an album" in refused(tmp_path, "Many.zip")


def test_a_zip_with_exactly_the_most_files_an_album_may_have_is_unpacked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(unpack, "MAX_MEMBERS", 3)
    make_zip(tmp_path / "Full.zip", {f"{n:02d}.flac": SONG for n in range(3)})

    assert unpack_here(tmp_path).unpacked[0].files == 3


def test_a_zip_that_would_not_fit_on_the_drive_is_refused_with_the_figures(tmp_path: Path) -> None:
    album(tmp_path, "Big.zip")
    need = len(SONG) * 2 + 1 + 6 + 5  # 20,092 bytes

    short = unpack_folder(tmp_path, reserve=1000, free=lambda _where: 5_000 + 1000, trash=Trash())
    assert [p.reason for p in short.problems] == ["It needs 20.1 KB and the drive has 5.0 KB to spare."] and short.unpacked == []
    assert (tmp_path / "Big.zip").exists() and not (tmp_path / "Big").exists()

    one_short = unpack_folder(tmp_path, reserve=1000, free=lambda _where: need + 999, trash=Trash())  # (a byte short of what it needs and the reserve)
    assert one_short.unpacked == [] and len(one_short.problems) == 1 and (tmp_path / "Big.zip").exists()

    exact = unpack_folder(tmp_path, reserve=1000, free=lambda _where: need + 1000, trash=Trash())  # (exactly enough, with the reserve kept)
    assert [u.zip for u in exact.unpacked] == ["Big.zip"] and exact.problems == []

    gone = unpack_folder(tmp_path, free=lambda _where: (_ for _ in ()).throw(OSError(5, "Input/output error")), trash=Trash())  # (a drive that cannot say)
    assert gone.problems == [] and gone.unpacked == []  # (nothing is left to unpack: the zip was done above)


def test_a_file_that_was_shrunk_far_more_than_music_can_be_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(unpack, "BOMB_MIN", 10_000)
    monkeypatch.setattr(unpack, "BOMB_RATIO", 50)
    make_zip(tmp_path / "Bomb.zip", {"01 Silence.flac": bytes(2_000_000)}, method=zipfile.ZIP_DEFLATED)  # two million zeros take about two kilobytes

    assert "shrunk far more than music can be" in refused(tmp_path, "Bomb.zip")


def test_a_small_file_that_shrinks_a_lot_is_not_a_bomb_lyrics_and_text_do(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(unpack, "BOMB_MIN", 10_000)
    monkeypatch.setattr(unpack, "BOMB_RATIO", 50)
    song = random.Random(7).randbytes(12_000)  # (music that does not shrink)
    make_zip(tmp_path / "Lyrics.zip", {"01 Song.flac": song, "lyrics.txt": b"la " * 3000}, method=zipfile.ZIP_DEFLATED)  # (9,000 bytes of text come to about 40: far more than 50 times, but small)

    result = unpack_here(tmp_path)

    assert result.problems == [] and result.unpacked[0].files == 2 and (tmp_path / "Lyrics" / "lyrics.txt").read_bytes() == b"la " * 3000


def test_a_kind_of_compression_this_program_cannot_open_is_said_so(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    album(tmp_path, "Odd.zip")

    def cannot(self, name, mode="r", pwd=None, *, force_zip64=False):
        raise NotImplementedError("That compression method is not supported")

    monkeypatch.setattr(zipfile.ZipFile, "open", cannot)

    assert refused(tmp_path, "Odd.zip") == "It uses a kind of compression that this program cannot open."


def test_a_drive_that_fills_up_stops_that_zip_with_the_reason_and_takes_back_what_it_wrote(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    album(tmp_path, "Full.zip")
    real_open = open
    calls = {"n": 0}

    class Full(io.RawIOBase):
        def writable(self) -> bool:
            return True

        def write(self, data) -> int:
            raise OSError(errno.ENOSPC, "No space left on device")

    def open_it(file, mode="r", *args, **kwargs):
        if str(file).endswith(".part"):
            calls["n"] += 1
            if calls["n"] == 2:  # (the second song: the first is already on the drive)
                return Full()
        return real_open(file, mode, *args, **kwargs)

    monkeypatch.setattr(unpack, "open", open_it, raising=False)

    assert refused(tmp_path, "Full.zip") == "There is not enough room on the drive."
    assert not list(tmp_path.rglob("*.part")) and not (tmp_path / "Full").exists()


def test_a_file_that_comes_out_bigger_than_the_zip_says_is_refused(tmp_path: Path) -> None:
    class Lying:
        def open(self, info):
            return io.BytesIO(b"x" * 10)

    member = unpack.Member(zipfile.ZipInfo("a.flac"), ("a.flac",))
    member.info.file_size = 5

    with pytest.raises(Refused, match="bigger than the zip says"):
        unpack._copy_member(Lying(), member, tmp_path, lambda n: None)  # type: ignore[arg-type]
    assert list(tmp_path.iterdir()) == []  # (and what was started is not left)


def test_a_file_that_comes_out_smaller_than_the_zip_says_is_damaged(tmp_path: Path) -> None:
    class Short:
        def open(self, info):
            return io.BytesIO(b"x" * 3)

    member = unpack.Member(zipfile.ZipInfo("a.flac"), ("a.flac",))
    member.info.file_size = 5

    with pytest.raises(Refused, match=r"damaged \(a\.flac\)"):
        unpack._copy_member(Short(), member, tmp_path, lambda n: None)  # type: ignore[arg-type]
    assert list(tmp_path.iterdir()) == []


# ---------------------------------------------------------------------------------------------------------------- the zip itself, and stopping


def test_a_zip_can_be_deleted_for_good_once_it_is_unpacked_which_gives_the_room_back(tmp_path: Path) -> None:
    album(tmp_path, "Gone.zip")
    trash = Trash()

    result = unpack_here(tmp_path, after="delete", trash=trash)

    assert result.unpacked[0].zip_was == "deleted" and not (tmp_path / "Gone.zip").exists() and trash.taken == []  # (not through the trash)
    assert (tmp_path / "Gone" / "01 Glacier.flac").exists()


def test_a_zip_can_be_kept_in_a_folder_of_its_own_and_is_not_unpacked_a_second_time(tmp_path: Path) -> None:
    album(tmp_path, "Keep.zip")
    trash = Trash()

    first = unpack_here(tmp_path, after="keep", trash=trash)

    assert first.unpacked[0].zip_was == "kept" and trash.taken == []
    assert not (tmp_path / "Keep.zip").exists() and zipfile.is_zipfile(tmp_path / "_unpacked" / "Keep.zip")
    assert unpack_here(tmp_path, after="keep").unpacked == []  # (the next time there is nothing to do: what was kept is not one of the zips waiting)
    album(tmp_path, "Keep.zip")  # (the same name again: what was kept is not written over)
    unpack_here(tmp_path, after="keep")
    assert sorted(p.name for p in (tmp_path / "_unpacked").iterdir()) == ["Keep (2).zip", "Keep.zip"]
    assert look(tmp_path).folders == ["Keep", "Keep (2)"]  # (the folder of kept zips is not an album that is waiting)


def test_a_zip_that_cannot_be_dealt_with_is_left_where_it_is_and_the_music_is_unpacked_all_the_same(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    album(tmp_path, "Stuck.zip")

    stuck = unpack_here(tmp_path, trash=Trash(fail=True))
    got = stuck.unpacked[0]
    assert got.zip_was == "stuck" and "could not be put in the trash" in got.note and "no trash on this drive" in got.note and "still where it was" in got.note
    assert (tmp_path / "Stuck.zip").exists() and (tmp_path / "Stuck" / "01 Glacier.flac").exists()  # (unpacked, and the zip is there: nothing is lost)

    real_unlink = Path.unlink

    def unlink(self: Path, missing_ok: bool = False) -> None:
        if self.suffix == ".zip":  # (a file that is held open by something else, or that this account may not delete)
            raise PermissionError(13, "Permission denied")
        real_unlink(self, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", unlink)
    again = unpack_here(tmp_path, after="delete")
    assert again.unpacked[0].zip_was == "stuck" and "could not be deleted" in again.unpacked[0].note and (tmp_path / "Stuck.zip").exists()


def test_what_becomes_of_a_zip_is_one_of_three_things(tmp_path: Path) -> None:
    album(tmp_path)
    with pytest.raises(ValueError, match="after must be one of trash, delete, keep"):
        unpack_here(tmp_path, after="burn")
    assert (tmp_path / "Aurora Vale - Northern Lights.zip").exists() and tree(tmp_path) == ["Aurora Vale - Northern Lights.zip"]  # (asked before anything was done)
    assert unpack.NEW_FOLDER == "_new" and unpack.new_folder(tmp_path) == tmp_path / "_new"  # (the name the guide and the tidying both know it by, inside a library folder)


def test_a_zip_is_trashed_only_when_all_of_it_is_unpacked(tmp_path: Path) -> None:
    album(tmp_path, "Fine.zip")
    path = make_zip(tmp_path / "Damaged.zip", {"a.flac": SONG, "b.flac": SONG[::-1]})
    data = bytearray(path.read_bytes())
    data[data.index(SONG[::-1]) + 50] ^= 0xFF
    path.write_bytes(bytes(data))
    trash = Trash()

    unpack_here(tmp_path, trash=trash)

    assert trash.taken == ["Fine.zip"] and (tmp_path / "Damaged.zip").exists()


def test_a_stop_takes_away_the_zip_it_was_in_and_keeps_the_ones_that_were_done(tmp_path: Path) -> None:
    album(tmp_path, "A.zip")
    album(tmp_path, "B.zip")

    class Stop(Exception):
        pass

    calls = {"n": 0}

    def check() -> None:
        calls["n"] += 1
        if calls["n"] == 9:  # (1: before A; 2-5: A's four files; 6: before B; 7 and 8: B's first two files; 9: its third, which is not yet written: B is half done)
            raise Stop

    with pytest.raises(Stop):
        unpack_here(tmp_path, check=check)

    assert (tmp_path / "A").is_dir() and not (tmp_path / "A.zip").exists()  # (done, and its zip in the trash)
    assert (tmp_path / "B.zip").exists() and not (tmp_path / "B").exists() and not list(tmp_path.rglob("*.part"))


def test_a_folder_does_not_keep_the_mark_of_an_unpacking_once_it_is_whole(tmp_path: Path) -> None:
    album(tmp_path)

    unpack_here(tmp_path)

    assert tree(tmp_path / "Aurora Vale - Northern Lights") == ["01 Glacier.flac", "02 Aurora.flac", "cover.jpg", "notes.txt"]  # (no .unpacking among them)


def test_an_unpacking_that_was_cut_short_by_the_power_is_taken_away_and_made_again_under_the_same_name(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    album(tmp_path)

    class PowerCut(BaseException):
        pass

    def dies(*args, **kwargs):
        raise PowerCut

    with monkeypatch.context() as died:
        died.setattr(unpack, "_copy_member", dies)
        died.setattr(unpack.shutil, "rmtree", lambda *args, **kwargs: None)  # (there was no time to take it away)
        with pytest.raises(PowerCut):
            unpack_here(tmp_path)
    left = tmp_path / "Aurora Vale - Northern Lights"
    assert (left / ".unpacking").exists() and (tmp_path / "Aurora Vale - Northern Lights.zip").exists()  # (what the power cut left: a folder with its mark, and the zip, untouched)
    (tmp_path / "Mine").mkdir()  # (a folder that is somebody's, and has no mark: not touched)
    (tmp_path / "Mine" / "keep.flac").write_bytes(SONG)
    for other in ("b left", "C left"):  # (two more that were cut short, to see the order they are said in: by name, whatever the capitals)
        (tmp_path / other).mkdir()
        (tmp_path / other / ".unpacking").touch()

    again = unpack_here(tmp_path)

    assert again.cleaned == ["Aurora Vale - Northern Lights", "b left", "C left"] and [u.folder for u in again.unpacked] == ["Aurora Vale - Northern Lights"]  # (the name is free again: not "(2)")
    assert (left / "01 Glacier.flac").exists() and not (left / ".unpacking").exists() and (tmp_path / "Mine" / "keep.flac").exists()
    assert again.to_dict()["cleaned"] == ["Aurora Vale - Northern Lights", "b left", "C left"] and unpack_here(tmp_path).cleaned == []


def test_a_folder_that_cannot_be_taken_away_is_not_said_to_have_been(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "Left").mkdir()
    (tmp_path / "Left" / ".unpacking").touch()
    monkeypatch.setattr(unpack.shutil, "rmtree", lambda *args, **kwargs: None)  # (the drive would not let it go)

    assert unpack.remove_unfinished(tmp_path) == [] and (tmp_path / "Left").is_dir()


def test_a_mark_that_cannot_be_taken_off_is_a_reason_to_leave_the_zip_alone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    album(tmp_path)
    real_unlink = Path.unlink

    def unlink(self: Path, missing_ok: bool = False) -> None:
        if self.name == ".unpacking":
            raise PermissionError(13, "Permission denied")
        real_unlink(self, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", unlink)

    assert refused(tmp_path, "Aurora Vale - Northern Lights.zip") == "The drive would not take a folder in it (Permission denied)."  # (a folder that still had its mark would be taken away next time, and the zip would be gone)


def test_an_empty_folder_is_nothing_to_do(tmp_path: Path) -> None:
    result = unpack_here(tmp_path)
    assert result.unpacked == [] and result.problems == [] and result.to_dict() == {"unpacked": [], "problems": [], "cleaned": [], "files": 0, "bytes": 0}


def test_sizes_are_said_in_words() -> None:
    assert [size_in_words(n) for n in (0, 999, 1000, 1_500_000, 2_000_000_000, 3_000_000_000_000, 5_000_000_000_000_000)] == [
        "0 bytes", "999 bytes", "1.0 KB", "1.5 MB", "2.0 GB", "3.0 TB", "5,000.0 TB",
    ]


def test_tidying_removes_the_folders_it_emptied_but_never_the_folder_for_new_music(tmp_path: Path) -> None:
    from musictoolkit.ingest import moves

    root = tmp_path / "library"
    for deep in ("_new/Album", "Artist/_new/Album"):
        (root / deep).mkdir(parents=True)
    other = tmp_path / "library2"
    (other / "_NEW" / "Album").mkdir(parents=True)

    assert moves.prune_empty_folders(root / "_new" / "Album", root, allow_art=False) == 1
    assert (root / "_new").is_dir() and not (root / "_new" / "Album").exists()  # (the album folder goes, the folder it was in does not: the share and the next zips need it)
    assert moves.prune_empty_folders(other / "_NEW" / "Album", other, allow_art=False) == 1 and (other / "_NEW").is_dir()  # (the Windows way of writing it too)
    assert moves.prune_empty_folders(root / "Artist" / "_new" / "Album", root, allow_art=False) == 3 and not (root / "Artist").exists()  # (a folder of that name anywhere else is only a folder)
    assert root.is_dir()
