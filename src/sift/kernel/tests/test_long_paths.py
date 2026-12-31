# SPDX-License-Identifier: AGPL-3.0-or-later
"""A path past Windows' limit works whether or not the machine's long-path setting is on.

The trees here are real ones, over 260 characters deep. `short_paths` answers for a Windows with the
setting off, so these fail on any machine when a call is handed the ordinary form."""

from __future__ import annotations

import errno
import os
import stat
from pathlib import Path

import pytest

from sift.kernel import long_paths, paths, redaction, uncached
from sift.kernel.library_write import (
    FOLDER_TOO_LONG,
    LibraryWriteRefused,
    because,
    create_directory,
    move_directory,
)
from sift.kernel.long_paths import (
    listed,
    open_whole,
    plain_path,
    plain_text,
    real_path,
    system_path,
    system_tree,
    tool_path,
)
from sift.kernel.storage_waits import Heard, HeardPath, Waited, digest, digest_past_cache
from sift.testing.short_paths import long_paths_really_off, turn_long_paths_off

windows = pytest.mark.skipif(os.name != "nt", reason="the limit and its cure are Windows' own")

DEEP = "d" * 120


@pytest.fixture
def deep(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A real folder past the limit, on a Windows with long paths off."""
    folder = tmp_path / DEEP / DEEP
    os.makedirs(system_tree(folder))
    assert len(str(folder)) > 260 or os.name != "nt"
    turn_long_paths_off(monkeypatch)
    # The calls alone: that a path past the limit is refused first has tests of its own below.
    monkeypatch.setattr(long_paths, "long_paths_on", lambda: True)
    return folder


# --- the form ---------------------------------------------------------------------------------


@windows
def test_a_path_that_fits_keeps_its_form() -> None:
    assert system_path("C:\\Videos\\a.mp4") == "C:\\Videos\\a.mp4"
    assert system_path("C:\\" + "a" * 244) == "C:\\" + "a" * 244


@windows
def test_the_extended_form_starts_where_the_first_call_would_refuse() -> None:
    folder = "C:\\" + "a" * 245
    assert system_path(folder) == "\\\\?\\" + folder


@windows
def test_a_share_has_a_form_of_its_own() -> None:
    share = "\\\\nas\\media\\" + "a" * 250
    assert system_path(share) == "\\\\?\\UNC\\nas\\media\\" + "a" * 250
    assert plain_path(system_path(share)) == share


@windows
def test_the_path_is_made_whole_and_normal_first() -> None:
    """Windows tidies nothing in an extended path: a `/` or a `..` in one is part of a name."""
    name = "a" * 250
    assert system_path(f"C:/Videos/./Trips/../{name}") == f"\\\\?\\C:\\Videos\\{name}"


@windows
@pytest.mark.parametrize("start", ["\\\\?\\C:\\", "\\\\?\\UNC\\nas\\media\\", "\\\\.\\C:\\"])
def test_a_path_already_as_written_is_left(start: str) -> None:
    assert system_path(start + "a" * 300) == start + "a" * 300
    assert system_tree(start + "a") == start + "a"


@windows
def test_a_length_is_counted_as_windows_counts_it() -> None:
    """A character outside the first plane is two of Windows' own."""
    assert system_path("C:\\" + "\U0001f3b5" * 123).startswith("\\\\?\\")
    assert not system_path("C:\\" + "\u00e9" * 123).startswith("\\\\?\\")


@windows
def test_a_walk_starts_extended_however_short_its_folder() -> None:
    assert system_tree("C:\\Videos") == "\\\\?\\C:\\Videos"


def test_elsewhere_a_path_is_left_alone(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(long_paths, "_WINDOWS", False)
    assert system_path("/srv/" + "a" * 300) == "/srv/" + "a" * 300
    assert system_tree("/srv/media") == "/srv/media"


def test_an_ordinary_path_is_plain_already() -> None:
    assert plain_path("C:\\Videos") == "C:\\Videos"
    assert plain_path("\\\\?\\C:\\Videos") == "C:\\Videos"


def test_a_volume_with_no_letter_has_no_ordinary_form() -> None:
    volume = "\\\\?\\Volume{0f1e}\\Films"
    assert plain_path(volume) == volume


@pytest.mark.parametrize(
    ("said", "plain"),
    [
        ("no file \\\\?\\C:\\Films\\a.mp4 here", "no file C:\\Films\\a.mp4 here"),
        ("\\\\?\\UNC\\nas\\media\\a.mp4", "\\\\nas\\media\\a.mp4"),
        (repr("\\\\?\\C:\\Films"), repr("C:\\Films")),
        (repr("\\\\?\\UNC\\nas\\media"), repr("\\\\nas\\media")),
        (repr(repr("\\\\?\\C:\\Films")), repr(repr("C:\\Films"))),
        ("\\\\?\\Volume{0f1e}\\Films", "\\\\?\\Volume{0f1e}\\Films"),
        ("what? C:\\Films", "what? C:\\Films"),
    ],
)
def test_words_name_a_path_in_its_ordinary_form(said: str, plain: str) -> None:
    assert plain_text(said) == plain


def test_a_name_is_hidden_in_an_extended_path_as_in_an_ordinary_one() -> None:
    """A line logged or a failure kept: the account's name in the path goes, and so does the form."""
    path = "\\\\?\\C:\\Users\\Kate\\Films\\a.mp4"
    refused = str(FileNotFoundError(2, "not there", path))
    for one in (redaction.redact(refused, personal=True), redaction.redact(path, personal=True)):
        assert "Kate" not in one and "?" not in one and "Films" in one
    assert redaction.redact(Path(path), "path", personal=True) == (
        f"C:\\Users\\{redaction.REDACTED}\\Films\\a.mp4"
    )
    assert redaction.redact(refused, personal=False).endswith(
        "'C:\\\\Users\\\\Kate\\\\Films\\\\a.mp4'"
    )


# --- the kernel's calls -----------------------------------------------------------------------


def test_a_path_is_confined_and_answered_in_the_ordinary_form(tmp_path: Path, deep: Path) -> None:
    root = real_path(tmp_path)
    found = paths.confine(tmp_path, deep / "a.mp4")
    assert found == root / DEEP / DEEP / "a.mp4"
    assert not str(found).startswith("\\\\?\\")


def test_a_path_out_of_the_root_is_still_an_escape(tmp_path: Path, deep: Path) -> None:
    with pytest.raises(paths.PathEscape):
        paths.confine(deep, tmp_path / "other" / DEEP / DEEP)


def test_a_deep_folder_answers_what_may_be_done_in_it(tmp_path: Path, deep: Path) -> None:
    assert paths.presence(deep) == "here"
    assert paths.presence(deep / DEEP) == "missing"
    assert paths.writability(deep) == "writable"
    assert paths.writability(deep, making="folder") == "writable"
    assert not paths.mount_is_readonly(deep)
    assert paths.same_filesystem(tmp_path, deep)


def test_a_deep_file_is_read_every_way(deep: Path) -> None:
    file = deep / "a.mp4"
    with HeardPath(file, Waited()).open("xb") as writing:
        writing.write(b"moving picture")
    heard = HeardPath(file, Waited())

    assert heard.stat().st_size == 14
    assert os.stat(heard).st_size == 14
    assert heard.resolve() == real_path(file)
    whole = digest(file, Waited())
    assert digest_past_cache(file, Waited())[:2] == whole
    assert uncached.digest(file)[:2] == whole
    assert uncached.ends(file)[:3] == (14, b"moving picture", b"moving picture")


def test_a_heard_path_is_asked_in_its_own_way(deep: Path) -> None:
    waited = Waited()
    heard = HeardPath(deep, waited)
    assert long_paths.is_folder(heard) and not long_paths.is_file(heard)
    assert waited.moved
    assert real_path(heard) == real_path(deep)


def test_a_deep_scratch_file_is_created_read_and_dropped(deep: Path) -> None:
    folder = long_paths.scratch_folder(deep, "sift-")
    assert folder.parent == deep and folder.name.startswith("sift-")
    file = folder / "a.bin"
    long_paths.write_bytes(file, b"whole")
    assert long_paths.there(file) and long_paths.is_file(file)
    assert long_paths.read_bytes(file) == b"whole"

    long_paths.drop_scratch(file)
    long_paths.drop_scratch(file)
    assert not long_paths.there(file) and not long_paths.is_file(file)


def test_words_with_no_path_in_them_are_left_as_they_are() -> None:
    assert plain_text("Is it a file?") == "Is it a file?"


def test_a_deep_file_is_read_through_the_cache_where_it_must_be(
    deep: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    file = deep / "a.mp4"
    with HeardPath(file, Waited()).open("xb") as writing:
        writing.write(b"moving picture")
    monkeypatch.setattr(uncached, "_uncached", lambda path, buffer: None)
    monkeypatch.setattr(uncached, "_range", lambda path, buffer, offset: None)

    assert uncached.digest(file) == (*digest(file, Waited()), False)
    assert uncached.ends(file) == (14, b"moving picture", b"moving picture", False)


@pytest.mark.anyio
async def test_a_deep_folder_is_created_and_renamed(deep: Path) -> None:
    made = await create_directory(deep, "Trips")
    await move_directory(made, deep / "Travel")

    assert os.listdir(system_path(deep)) == ["Travel"]


@windows
def test_the_unbuffered_read_is_handed_the_extended_form(
    deep: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The system's own call, which `short_paths` does not stand in for."""
    handed: list[str] = []
    real = uncached.kernel32()

    class _Seen:
        def __getattr__(self, name: str) -> object:
            if name != "CreateFileW":
                return getattr(real, name)

            def opened(path: str, *rest: object) -> object:
                handed.append(path)
                return real.CreateFileW(path, *rest)

            return opened

    file = deep / "a.mp4"
    with HeardPath(file, Waited()).open("xb") as writing:
        writing.write(b"moving picture")
    monkeypatch.setattr(uncached, "kernel32", _Seen)

    uncached.digest(file)
    uncached.ends(file)

    assert len(handed) == 3 and all(one == system_path(file) for one in handed)


@windows
def test_what_windows_itself_refuses_is_reached_through_the_seam(tmp_path: Path) -> None:
    folder = tmp_path / DEEP / DEEP
    os.makedirs(system_tree(folder))
    file = folder / "a.mp4"
    before = long_paths.long_paths_on()
    with long_paths_really_off():
        assert not long_paths.long_paths_on()
        with open_whole(file, "xb") as writing:
            writing.write(b"moving picture")
        with pytest.raises(FileNotFoundError):
            file.stat()
        with (
            open_whole(file, "rb") as reading,
            open_whole(HeardPath(file, Waited()), "rb") as heard,
        ):
            assert reading.read() == heard.read() == b"moving picture"
            assert isinstance(getattr(heard, "raw", None), Heard)
        found = [(path, entry.is_file()) for path, entry in listed(folder)]
    assert found == [(file, True)]
    assert long_paths.long_paths_on() is before, "the process reads long paths as it did"
    assert os.stat(system_path(file)).st_size == 14
    assert tool_path(file) == "\\\\?\\" + str(file)
    assert tool_path("C:\\a.mp4") == "C:\\a.mp4"


# --- a path that is too long ------------------------------------------------------------------


@pytest.fixture
def off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(long_paths, "long_paths_on", lambda: False)


@windows
def test_a_path_is_too_long_from_the_first_length_windows_cannot_open(off: None) -> None:
    fits = Path("C:\\", "d" * 120, "a" * 135)
    assert len(str(fits)) == 259
    assert not long_paths.too_long(fits)
    assert long_paths.too_long(Path(str(fits) + "a"))


@windows
def test_a_long_path_is_fine_where_windows_opens_it(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(long_paths, "long_paths_on", lambda: True)
    assert not long_paths.too_long(Path("C:\\", DEEP, DEEP, DEEP))
    assert long_paths.too_long(Path("C:\\", "a" * 256)), "no form of a path takes such a name"


def test_no_path_is_too_long_elsewhere(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(long_paths, "_WINDOWS", False)
    assert not long_paths.too_long(Path("/", DEEP, DEEP, DEEP))


@windows
@pytest.mark.parametrize(("code", "on"), [(2, True), (3, False), (206, False)])
def test_what_windows_says_of_a_long_path_tells_whether_it_reads_one(
    monkeypatch: pytest.MonkeyPatch, code: int, on: bool
) -> None:
    def refused(path: str) -> None:
        assert len(path) > long_paths.LONGEST_PATH
        raise FileNotFoundError(2, "not there", path, code)

    long_paths.long_paths_on.cache_clear()
    monkeypatch.setattr(os, "lstat", refused)
    try:
        assert long_paths.long_paths_on() is on
    finally:
        long_paths.long_paths_on.cache_clear()


@windows
def test_a_refusal_for_length_is_told_as_one() -> None:
    too_long = " because its full path is too long for Windows"
    assert because(OSError(22, "The filename or extension is too long", "x", 206)) == too_long
    assert because(OSError(errno.ENAMETOOLONG, "Filename too long")) == too_long
    assert because(FileNotFoundError(2, "not there", "x", 2)) != too_long


@windows
@pytest.mark.anyio
async def test_a_folder_nothing_could_open_is_not_created(deep: Path, off: None) -> None:
    with pytest.raises(LibraryWriteRefused) as refused:
        await create_directory(deep, "Trips")

    assert str(refused.value) == FOLDER_TOO_LONG
    assert os.listdir(system_path(deep)) == []


@pytest.mark.parametrize(
    ("failure", "raised"),
    [
        (FileNotFoundError(2, "not there"), False),
        (NotADirectoryError(20, "a file on the way"), False),
        (ValueError("embedded null character"), False),
        (PermissionError(13, "Access is denied"), True),
        (OSError(5, "the device answers with an error"), True),
    ],
)
def test_what_is_at_a_path_is_said_as_a_path_itself_says_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: Exception, raised: bool
) -> None:
    """A refused look is no absence: `Path.exists` raises it, and so does this."""
    (tmp_path / "a").write_bytes(b"")
    kept = long_paths.mode_of(tmp_path / "a")
    assert kept is not None and stat.S_ISREG(kept)

    def failing(*_args: object, **_kwargs: object) -> os.stat_result:
        raise failure

    monkeypatch.setattr(os, "stat", failing)
    if raised:
        with pytest.raises(type(failure)):
            tmp_path.exists()
        with pytest.raises(type(failure)):
            long_paths.mode_of(tmp_path)
    else:
        assert not tmp_path.exists()
        assert long_paths.mode_of(tmp_path) is None
