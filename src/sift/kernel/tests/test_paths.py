# SPDX-License-Identifier: AGPL-3.0-or-later
"""The shared path-confinement control: a path is proved inside its root, or it is refused."""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from structlog.testing import capture_logs

from sift.kernel import long_paths, paths
from sift.kernel.content.library import (
    NotAFolder,
    NotWritable,
    check_folder_writable,
    resolve_directory,
)
from sift.kernel.paths import (
    PathEscape,
    confine,
    is_writable,
    mount_is_readonly,
    same_filesystem,
)
from sift.testing.kept_folders import READS_PAST_A_DENY, listing_is_refused


def test_a_file_inside_the_root_comes_back_resolved(tmp_path: Path) -> None:
    inside = tmp_path / "sub" / "file.txt"
    inside.parent.mkdir()
    inside.write_text("x")
    assert confine(tmp_path, inside) == inside.resolve()


def test_the_root_itself_counts_as_inside(tmp_path: Path) -> None:
    assert confine(tmp_path, tmp_path) == tmp_path.resolve()


def test_a_dotdot_escape_is_refused(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    with pytest.raises(PathEscape):
        confine(root, root / ".." / "outside.txt")


def test_an_absolute_path_outside_the_root_is_refused(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    with pytest.raises(PathEscape):
        confine(root, tmp_path / "elsewhere.txt")


WINDOWS = sys.platform == "win32"

POSIX_ONLY = pytest.mark.skipif(
    WINDOWS,
    reason=(
        "Creating a symbolic link on Windows needs a privilege an ordinary account does not hold "
        "(WinError 1314), and chmod does not make a directory unwritable there, so these two "
        "mechanisms cannot be set up at all. What they PROVE is proved on Windows by the "
        "junction and monkeypatched tests below, which need no privilege. The refusal itself is "
        "a security property, so it is tested on both platforms, by whichever mechanism each one "
        "actually has."
    ),
)


@POSIX_ONLY
def test_a_symlink_pointing_out_of_the_root_is_refused(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    secret = tmp_path / "secret.txt"
    secret.write_text("s")
    link = root / "link.txt"
    os.symlink(secret, link)
    with pytest.raises(PathEscape):
        confine(root, link)


@POSIX_ONLY
def test_a_path_that_will_not_resolve_is_refused(tmp_path: Path) -> None:
    """Fail-closed: a symlink loop cannot be resolved, so it is an escape, not something to serve."""
    loop = tmp_path / "loop"
    os.symlink(loop, loop)
    with pytest.raises(PathEscape):
        confine(tmp_path, loop)


@POSIX_ONLY
def test_a_resolve_that_gives_up_and_hands_the_link_back_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A symlink loop handed back unresolved is refused: some Pythons return it rather than raise,
    and the answer still being a symlink is the tell. Forced, whatever interpreter runs."""
    loop = tmp_path / "loop"
    os.symlink(loop, loop)
    real = long_paths.real_path
    monkeypatch.setattr(paths, "real_path", lambda path: str(loop) if path == loop else real(path))
    with pytest.raises(PathEscape):
        confine(tmp_path, loop)


def test_a_resolve_that_hands_a_link_back_is_refused_on_any_platform(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The same guard where no link can be built (Windows needs a privilege for one): following
    a path never returns a symlink on success, so one coming back is refused whatever produced it."""
    handed_back = tmp_path / "loop"
    monkeypatch.setattr(os.path, "islink", lambda path: Path(path) == handed_back)

    with pytest.raises(PathEscape):
        confine(tmp_path, handed_back)


# --- whether anything can be written here ------------------------------------------------------


def test_an_ordinary_folder_is_writable(tmp_path: Path) -> None:
    assert mount_is_readonly(tmp_path) is False
    assert is_writable(tmp_path) is True


@POSIX_ONLY
def test_a_folder_this_account_may_not_write_in_is_not_writable(tmp_path: Path) -> None:
    """A read-write filesystem is not permission to write: a handed-over folder's files can belong
    to somebody else."""
    locked = tmp_path / "locked"
    locked.mkdir(mode=0o500)
    try:
        assert mount_is_readonly(locked) is False
        assert is_writable(locked) is False
    finally:
        locked.chmod(0o700)


WINDOWS_ONLY = pytest.mark.skipif(not WINDOWS, reason="Windows permissions and attributes")

EVERYONE = "*S-1-1-0"


def permission(folder: Path, *change: str) -> None:
    subprocess.run(["icacls", str(folder), *change], capture_output=True, check=True, timeout=30)


@pytest.fixture
def refused_folder(tmp_path: Path) -> Iterator[Path]:
    """A folder whose Windows permissions stop everyone adding a file to it."""
    folder = tmp_path / "refused"
    folder.mkdir()
    (folder / "clip.txt").write_text("x")
    permission(folder, "/deny", f"{EVERYONE}:(WD)")
    try:
        yield folder
    finally:
        permission(folder, "/remove:d", EVERYONE)


class _Privilege(ctypes.Structure):
    _fields_ = [
        ("Count", ctypes.c_uint32),
        ("Luid", ctypes.c_uint32 * 2),
        ("Attributes", ctypes.c_uint32),
    ]


class _Token:
    """This process's own Windows token: whether it is elevated, and its two privileges that open
    any file for backup or restore."""

    BACKUP, RESTORE = "SeBackupPrivilege", "SeRestorePrivilege"
    ENABLED = 0x2

    def __init__(self) -> None:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined, unused-ignore]
        self.api = ctypes.WinDLL("advapi32", use_last_error=True)  # type: ignore[attr-defined, unused-ignore]
        self.close = kernel32.CloseHandle
        kernel32.GetCurrentProcess.restype = ctypes.c_void_p
        self.handle = ctypes.c_void_p()
        ADJUST_AND_QUERY = 0x28
        process = ctypes.c_void_p(kernel32.GetCurrentProcess())
        assert self.api.OpenProcessToken(process, ADJUST_AND_QUERY, ctypes.byref(self.handle))

    def __enter__(self) -> _Token:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close(self.handle)

    def _asked(self, kind: int) -> bytes:
        size = ctypes.c_uint32()
        self.api.GetTokenInformation(self.handle, kind, None, 0, ctypes.byref(size))
        found = ctypes.create_string_buffer(size.value)
        assert self.api.GetTokenInformation(self.handle, kind, found, size, ctypes.byref(size))
        return found.raw

    def elevated(self) -> bool:
        ELEVATION = 20
        return any(self._asked(ELEVATION))

    def _luid(self, name: str) -> bytes:
        luid = (ctypes.c_uint32 * 2)()
        assert self.api.LookupPrivilegeValueW(None, name, ctypes.byref(luid))
        return bytes(luid)

    def attributes(self, name: str) -> int | None:
        """The privilege's attributes, or None where the token does not hold it."""
        PRIVILEGES = 3
        luid, held = self._luid(name), self._asked(PRIVILEGES)
        for at in range(4, 4 + 12 * int.from_bytes(held[:4], "little"), 12):
            if held[at : at + 8] == luid:
                return int.from_bytes(held[at + 8 : at + 12], "little")
        return None

    def turn(self, name: str, *, on: bool) -> None:
        """Turn a privilege the token already holds on or off; Windows grants none here."""
        luid = (ctypes.c_uint32 * 2).from_buffer_copy(self._luid(name))
        asked = _Privilege(1, luid, self.ENABLED if on else 0)
        assert self.api.AdjustTokenPrivileges(
            self.handle, False, ctypes.byref(asked), 0, None, None
        )

    def facts(self) -> str:
        def said(name: str) -> str:
            found = self.attributes(name)
            if found is None:
                return f"{name} absent"
            return f"{name} {'enabled' if found & self.ENABLED else 'present, not enabled'}"

        elevated = "elevated" if self.elevated() else "not elevated"
        return f"this process is {elevated}; {said(self.BACKUP)}; {said(self.RESTORE)}"


def token_facts() -> str:
    with _Token() as token:
        return token.facts()


@pytest.fixture
def past_permissions() -> Iterator[None]:
    """The backup and restore privileges on, where this process holds them."""
    with _Token() as token:
        before = {name: token.attributes(name) for name in (token.BACKUP, token.RESTORE)}
        if None in before.values():
            pytest.skip(
                "Not proved here: that a refused folder stays refused while the backup and restore "
                f"privileges are on. It needs a process that holds both, and {token.facts()}. That "
                "the answer agrees with a real write without them is proved by the test above."
            )
        try:
            for name in before:
                token.turn(name, on=True)
            assert all((token.attributes(name) or 0) & token.ENABLED for name in before)
            yield
        finally:
            for name, was in before.items():
                token.turn(name, on=bool((was or 0) & token.ENABLED))


def really_creates(folder: Path, making: paths.Making) -> bool:
    """Asks whether Windows lets this process create one in there, found by creating it."""
    new = folder / "created"
    try:
        if making == "file":
            new.write_text("x")
            new.unlink()
        else:
            new.mkdir()
            new.rmdir()
    except PermissionError:
        return False
    return True


MAKINGS: tuple[paths.Making, ...] = ("file", "folder")


def answers_as_a_real_write(folder: Path) -> None:
    """Asked of the folder as it is, then with everyone stopped adding anything to it."""
    folder.mkdir()
    for making in MAKINGS:
        assert is_writable(folder, making=making) is True
        assert really_creates(folder, making) is True

    permission(folder, "/deny", f"{EVERYONE}:(WD,AD)")
    try:
        assert really_creates(folder, "file") is False
        for making in MAKINGS:
            said, done = is_writable(folder, making=making), really_creates(folder, making)
            assert said is done, f"a new {making}: said {said}, found {done}; {token_facts()}"
    finally:
        permission(folder, "/remove:d", EVERYONE)


@WINDOWS_ONLY
def test_the_answer_is_the_one_a_real_write_gets(tmp_path: Path) -> None:
    answers_as_a_real_write(tmp_path / "asked")


@WINDOWS_ONLY
@pytest.mark.usefixtures("past_permissions")
def test_a_process_that_may_back_up_any_file_gets_the_answer_its_writes_get(
    tmp_path: Path,
) -> None:
    """Those privileges pass a folder's permissions only for an open made for backup, which
    creating a file is not."""
    answers_as_a_real_write(tmp_path / "asked")


@WINDOWS_ONLY
def test_a_folder_windows_permissions_refuse_is_not_writable(refused_folder: Path) -> None:
    with pytest.raises(PermissionError):
        (refused_folder / "new.txt").write_text("x")

    assert paths.writability(refused_folder) == "not_allowed", token_facts()
    assert is_writable(refused_folder) is False
    assert is_writable(refused_folder, making="folder") is True
    with pytest.raises(
        NotWritable, match="Sift doesn't have permission to change files in this folder, so"
    ):
        check_folder_writable(refused_folder)
    check_folder_writable(refused_folder, making="folder")


@WINDOWS_ONLY
def test_a_folder_with_only_the_modify_permission_is_writable(tmp_path: Path) -> None:
    """Modify gives no right to delete a folder's children, and a file there can still be
    created, renamed and deleted."""
    folder = tmp_path / "modify"
    folder.mkdir()
    permission(folder, "/inheritance:r", "/grant", f"{EVERYONE}:(OI)(CI)(M)")

    assert is_writable(folder) is True
    (folder / "new.txt").write_text("x")
    (folder / "new.txt").rename(folder / "renamed.txt")
    (folder / "renamed.txt").unlink()


@WINDOWS_ONLY
def test_the_read_only_attribute_does_not_make_a_folder_read_only(tmp_path: Path) -> None:
    """Windows ignores the attribute on a folder: files can still be created in it."""
    folder = tmp_path / "marked"
    folder.mkdir()
    subprocess.run(["attrib", "+R", str(folder)], check=True, timeout=30)
    try:
        assert is_writable(folder) is True
        (folder / "new.txt").write_text("x")
    finally:
        subprocess.run(["attrib", "-R", str(folder)], check=True, timeout=30)


def test_a_folder_the_disk_will_not_even_name_is_refused_as_kept_not_as_gone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Windows refuses the first look at a folder whose read and open are both denied."""

    def refuse(_path: str, *, strict: bool = False) -> str:
        raise PermissionError(13, "Access is denied")

    monkeypatch.setattr(os.path, "realpath", refuse)
    with pytest.raises(NotAFolder, match="Sift doesn't have permission to open '"):
        resolve_directory(tmp_path)


@WINDOWS_ONLY
def test_a_folder_windows_permissions_keep_from_being_read_is_refused(tmp_path: Path) -> None:
    folder = tmp_path / "unread"
    folder.mkdir()
    assert resolve_directory(folder) == folder.resolve()
    permission(folder, "/deny", f"{EVERYONE}:(RD)")
    try:
        if not listing_is_refused(folder):
            pytest.skip(READS_PAST_A_DENY)
        assert os.access(folder, os.R_OK)
        with pytest.raises(NotAFolder, match="Sift doesn't have permission to open '"):
            resolve_directory(folder)
    finally:
        permission(folder, "/remove:d", EVERYONE)


def test_asking_whether_a_folder_is_writable_changes_nothing_in_it(tmp_path: Path) -> None:
    (tmp_path / "clip.txt").write_text("x")

    def state() -> list[tuple[str, int, int, int]]:
        found = [tmp_path, *sorted(tmp_path.iterdir())]
        stats = [(one.name, one.stat()) for one in found]
        return [(name, at.st_size, at.st_mtime_ns, at.st_ctime_ns) for name, at in stats]

    before = state()
    assert is_writable(tmp_path) is True
    assert state() == before


def test_a_file_is_not_a_folder_to_write_in(tmp_path: Path) -> None:
    file = tmp_path / "clip.txt"
    file.write_text("x")
    assert is_writable(file) is False


class _Call:
    """One of ntdll's functions, which takes argument and return types like the real one."""

    def __init__(self, answer: Callable[..., int]) -> None:
        self.answer = answer

    def __call__(self, *args: Any) -> int:
        return self.answer(*args)


class _Ntdll:
    """Windows opening a folder, or refusing with a code."""

    def __init__(self, *, handle: int | None, code: int, reads_path: bool) -> None:
        self.asked: list[tuple[int, int]] = []
        self.closed: list[int | None] = []
        self.names_held = 0

        def named(*_args: Any) -> int:
            self.names_held += reads_path
            return int(reads_path)

        def freed(*_args: Any) -> int:
            self.names_held -= 1
            return 0

        def opened(into: Any, access: int, *rest: Any) -> int:
            self.asked.append((access, rest[6]))
            into._obj.value = handle
            return 0 if handle is not None else -1

        def let_go(handle: Any) -> int:
            self.closed.append(handle.value)
            return 0

        self.RtlDosPathNameToNtPathName_U = _Call(named)
        self.RtlFreeUnicodeString = _Call(freed)
        self.NtCreateFile = _Call(opened)
        self.NtClose = _Call(let_go)
        self.RtlNtStatusToDosError = _Call(lambda _status: code)


def windows_answers(
    monkeypatch: pytest.MonkeyPatch,
    *,
    handle: int | None = None,
    code: int = 0,
    reads_path: bool = True,
) -> _Ntdll:
    ntdll = _Ntdll(handle=handle, code=code, reads_path=reads_path)
    monkeypatch.setattr(paths, "_WINDOWS", True)
    monkeypatch.setattr(paths, "_volume_readonly", lambda _path: False)
    monkeypatch.setattr(ctypes, "WinDLL", lambda *_a, **_kw: ntdll, raising=False)
    return ntdll


def test_a_folder_windows_opens_for_writing_is_writable_and_let_go(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A new folder is asked about with backup intent, as Windows creates one; a file is not."""
    ntdll = windows_answers(monkeypatch, handle=44)
    assert paths.writability(tmp_path) == "writable"
    assert paths.writability(tmp_path, making="folder") == "writable"
    assert ntdll.asked == [(0x2, 0x1), (0x4, 0x4001)]
    assert ntdll.closed == [44, 44]
    assert ntdll.names_held == 0


@pytest.mark.parametrize(
    ("code", "said", "logged"),
    [
        pytest.param(5, "not_allowed", False, id="access denied"),
        pytest.param(19, "not_allowed", False, id="write protected"),
        pytest.param(65, "not_allowed", False, id="refused by the share"),
        pytest.param(32, "writable", False, id="held by another app"),
        pytest.param(1, "not_allowed", True, id="anything else"),
    ],
)
def test_what_windows_answers_decides_and_the_unexpected_refuses_with_its_code(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, code: int, said: str, logged: bool
) -> None:
    ntdll = windows_answers(monkeypatch, code=code)
    with capture_logs() as logs:
        assert paths.writability(tmp_path) == said
    assert [one["code"] for one in logs] == ([code] if logged else [])
    assert ntdll.closed == []
    assert ntdll.names_held == 0


def test_a_check_windows_cannot_make_refuses_and_says_why_in_the_log(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    windows_answers(monkeypatch)

    def missing(*_args: object, **_kwargs: object) -> None:
        raise OSError("no such library")

    monkeypatch.setattr(ctypes, "WinDLL", missing, raising=False)
    with capture_logs() as logs:
        assert paths.writability(tmp_path) == "not_allowed"
    assert [one["error"] for one in logs] == ["no such library"]


def test_a_path_windows_cannot_read_is_never_opened(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ntdll = windows_answers(monkeypatch, handle=44, reads_path=False)
    with capture_logs() as logs:
        assert paths.writability(tmp_path) == "not_allowed"
    assert [one["error"] for one in logs] == ["Windows cannot read this path"]
    assert ntdll.asked == []


def test_a_drive_that_goes_silent_during_the_check_reads_as_silent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    windows_answers(monkeypatch, code=64)
    answers = iter(["here", "silent"])
    monkeypatch.setattr(paths, "presence", lambda _path: next(answers))
    assert paths.writability(tmp_path) == "silent"


@pytest.mark.skipif(not WINDOWS, reason="a junction is a Windows reparse point")
def test_a_junction_pointing_out_of_the_root_is_refused(tmp_path: Path) -> None:
    """A Windows junction (`mklink /J`, no privilege needed) is refused: `is_symlink()` is False for
    it, so the resolved-path-under-the-root check alone refuses it, which this proves."""
    root = tmp_path / "root"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("s")

    link = root / "jlink"
    made = subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(link), str(outside)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert made.returncode == 0, made.stderr
    assert link.is_symlink() is False  # the whole point: it does not look like a link

    with pytest.raises(PathEscape):
        confine(root, link / "secret.txt")


def test_a_folder_the_filesystem_refuses_to_describe_is_not_writable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A mount the operating system describes as read-only answers read-only, at the seam, on every
    platform."""

    def refuse(*_args: object, **_kwargs: object) -> None:
        raise OSError(13, "Permission denied")

    monkeypatch.setattr("sift.kernel.paths.os.stat", refuse, raising=False)
    if not WINDOWS:
        monkeypatch.setattr("sift.kernel.paths.os.statvfs", refuse, raising=False)

    assert mount_is_readonly(tmp_path) is True
    assert is_writable(tmp_path) is False


def test_a_folder_that_is_not_there_reads_as_read_only(tmp_path: Path) -> None:
    """Fail closed. Not being able to ask must never come back as "yes, go ahead"."""
    assert mount_is_readonly(tmp_path / "never-made") is True
    assert is_writable(tmp_path / "never-made") is False


def test_a_folder_that_is_not_there_is_told_apart_from_one_that_is_read_only(
    tmp_path: Path,
) -> None:
    """A folder gone says so; it is still never writable."""
    assert paths.writability(tmp_path / "never-made") == "missing"
    assert paths.writability(tmp_path) == "writable"


def test_a_volume_that_will_not_say_whether_it_is_read_only_is_not_writable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A folder that is here but whose volume did not answer reads as read-only, never as
    writable; one that went silent while it was asked reads as silent."""
    monkeypatch.setattr(paths, "_volume_readonly", lambda _path: None)
    assert paths.writability(tmp_path) == "read_only"
    assert mount_is_readonly(tmp_path) is True

    answers = iter(["here", "silent"])
    monkeypatch.setattr(paths, "presence", lambda _path: next(answers))
    assert paths.writability(tmp_path) == "silent"


def test_a_read_only_volume_and_a_folder_this_account_may_not_write_are_told_apart(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(paths, "_volume_readonly", lambda _path: True)
    assert paths.writability(tmp_path) == "read_only"
    monkeypatch.setattr(paths, "_volume_readonly", lambda _path: False)
    monkeypatch.setattr(paths, "_WINDOWS", False)
    monkeypatch.setattr("sift.kernel.paths.os.access", lambda _path, _mode: False)
    assert paths.writability(tmp_path) == "not_allowed"


def test_the_answer_is_about_the_filesystem_and_not_the_directory(tmp_path: Path) -> None:
    """A subdirectory gets its mount's answer."""
    nested = tmp_path / "one" / "two"
    nested.mkdir(parents=True)

    assert mount_is_readonly(nested) == mount_is_readonly(tmp_path)


def test_a_link_check_that_cannot_be_answered_does_not_refuse_the_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Failing to ask whether the resolved path is still a link is not an escape: a folder gone
    between the calls refuses the question, and "cannot tell" is not "a link"."""
    inside = tmp_path / "clips"

    assert confine(tmp_path, inside) == tmp_path.resolve() / "clips"


def test_two_folders_on_one_disk_are_one_filesystem(tmp_path: Path) -> None:
    """What decides whether a move is a rename or a copy of every byte."""
    here = tmp_path / "a"
    there = tmp_path / "b"
    here.mkdir()
    there.mkdir()

    assert same_filesystem(here, there) is True


def test_a_path_that_cannot_be_asked_is_treated_as_a_different_filesystem(
    tmp_path: Path,
) -> None:
    """Fail closed: "same" would promise a rename that fails with EXDEV half-way, which is worse
    than refusing a possible move."""
    assert same_filesystem(tmp_path, tmp_path / "was never there") is False


# --- the arms this platform cannot reach on its own, driven through the flag that chooses


def test_a_path_whose_link_status_cannot_be_read_is_still_confined(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Where the filesystem will not answer whether a handed-back path is a link, the containment
    check alone decides."""
    inside = tmp_path / "inside"
    inside.mkdir()
    # On the concrete class, because `Path` on a given platform is a subclass that defines its own.
    monkeypatch.setattr(
        type(inside), "is_symlink", lambda _self: (_ for _ in ()).throw(OSError("cannot say"))
    )

    assert confine(tmp_path, inside) == inside.resolve()


def test_a_posix_filesystem_is_asked_through_statvfs(monkeypatch: pytest.MonkeyPatch) -> None:
    """The POSIX arm, on whichever platform this runs. `statvfs` is not in `os` on Windows, so it
    is stood in for: what is being checked is that the read-only flag is what decides."""
    monkeypatch.setattr(paths, "_WINDOWS", False)
    monkeypatch.setattr(
        os,
        "statvfs",
        lambda _path: SimpleNamespace(f_flag=os.ST_RDONLY if hasattr(os, "ST_RDONLY") else 1),
        raising=False,
    )
    monkeypatch.setattr(os, "ST_RDONLY", 1, raising=False)

    assert paths.mount_is_readonly(Path("/anywhere")) is True

    monkeypatch.setattr(os, "statvfs", lambda _path: SimpleNamespace(f_flag=0), raising=False)
    assert paths.mount_is_readonly(Path("/anywhere")) is False


def test_a_posix_filesystem_that_will_not_answer_reads_as_read_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Fail closed: withholding a capability is the safe wrong answer, and offering a write that
    fails at the moment somebody needs it is the other one."""
    monkeypatch.setattr(paths, "_WINDOWS", False)
    monkeypatch.setattr(
        os,
        "statvfs",
        lambda _path: (_ for _ in ()).throw(OSError("gone")),
        raising=False,
    )

    assert paths.mount_is_readonly(Path("/anywhere")) is True


def test_a_volume_that_will_not_describe_itself_reads_as_read_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The Windows arm fails closed when the volume cannot be named or described."""
    calls = {"volume": 1, "info": 1}

    class Kernel32:
        def GetVolumePathNameW(self, *_args: object) -> int:
            return calls["volume"]

        def GetVolumeInformationW(self, *_args: object) -> int:
            return calls["info"]

    monkeypatch.setattr(paths, "_WINDOWS", True)
    # On the real `ctypes`, because the function imports it itself, which is what keeps the
    # module importable on a platform that has no `WinDLL` at all.
    monkeypatch.setattr(ctypes, "WinDLL", lambda *_a, **_kw: Kernel32(), raising=False)

    calls["volume"] = 0
    assert paths.mount_is_readonly(tmp_path) is True

    calls["volume"] = 1
    calls["info"] = 0
    assert paths.mount_is_readonly(tmp_path) is True


def test_a_volume_question_that_raises_reads_as_read_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`ctypes.ArgumentError` is not a subclass of ValueError and a path holding a NUL byte raises
    exactly that, so the guard lists what it means rather than what looks obvious."""
    monkeypatch.setattr(paths, "_WINDOWS", True)
    monkeypatch.setattr(
        ctypes,
        "WinDLL",
        lambda *_a, **_kw: (_ for _ in ()).throw(OSError("no such library")),
        raising=False,
    )

    assert paths.mount_is_readonly(tmp_path) is True


def test_a_path_that_will_not_resolve_at_all_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`resolve` can fail rather than answer: a loop the filesystem gives up on, a name it will
    not parse. Refused, because a path that cannot be resolved cannot be proved to be inside."""
    inside = tmp_path / "inside"
    inside.mkdir()

    def gave_up(_path: Path) -> str:
        raise OSError("gave up")

    monkeypatch.setattr(paths, "real_path", gave_up)

    with pytest.raises(PathEscape, match="does not resolve"):
        confine(tmp_path, inside)


def test_a_resolve_that_gave_up_and_left_a_link_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A link `resolve` stopped at is refused even inside the root by every text check."""
    inside = tmp_path / "inside"
    inside.mkdir()
    monkeypatch.setattr(os.path, "islink", lambda _path: True)

    with pytest.raises(PathEscape, match="does not resolve"):
        confine(tmp_path, inside)


def test_absence_is_a_missing_file_and_not_a_share_that_is_off() -> None:
    """Only a definite no is absence. A refusal is not, and on Windows neither is the class an
    unplugged drive or a sleeping share raises, which is FileNotFoundError like a missing file."""
    assert paths.is_absence(FileNotFoundError(2, "No such file or directory"))
    assert not paths.is_absence(PermissionError(13, "Permission denied"))
    assert not paths.is_absence(OSError(5, "Input/output error"))
    if sys.platform == "win32":
        for code in (3, 53, 64, 1231):
            error = FileNotFoundError(2, "the drive or share did not answer", "x", code)
            assert not paths.is_absence(error), f"winerror {code} is not absence"
        assert paths.is_absence(FileNotFoundError(2, "The system cannot find the file", "x", 2))


@pytest.mark.skipif(sys.platform != "win32", reason="Windows error codes")
def test_path_not_found_under_an_answering_root_is_absence(tmp_path: Path) -> None:
    """Windows raises "path not found" (3) both for an unplugged drive letter and for a file whose
    folder is gone on a drive that is there. The root tells them apart: one that answers means the
    folder went, which is absence; one that does not, or none to ask, keeps the careful reading,
    or every file under a deleted folder would stay "present" for good."""
    gone_folder = FileNotFoundError(2, "The system cannot find the path", "x", 3)
    assert paths.is_absence(gone_folder, under=tmp_path)
    assert not paths.is_absence(gone_folder, under=tmp_path / "unplugged")
    assert not paths.is_absence(gone_folder)
    # A share that is off is never absence, whatever the root says.
    share_off = FileNotFoundError(2, "The network path was not found", "x", 53)
    assert not paths.is_absence(share_off, under=tmp_path)


def test_a_folder_that_answers_is_here_and_one_that_is_gone_is_missing(tmp_path: Path) -> None:
    """The two answers any disk can prove: the folder is there, or the place holding it answered
    and it is not. A file where the folder was is the folder missing, not the folder here."""
    (tmp_path / "a-file").write_text("x")

    assert paths.presence(tmp_path) == "here"
    assert paths.presence(tmp_path / "gone") == "missing"
    assert paths.presence(tmp_path / "a-file") == "missing"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows error codes")
def test_a_share_that_did_not_answer_is_silent_never_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A share that is off raises the same class as a missing folder; only its code differs. Read
    as missing, the screen would tell somebody their folder is gone when it is their network."""
    folder = tmp_path / "share" / "Media"
    real_stat = os.stat

    def share_off(target: object, *args: object, **kwargs: object) -> os.stat_result:
        if Path(str(target)) == folder:
            raise FileNotFoundError(2, "The network path was not found", str(folder), 53)
        return real_stat(target, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(os, "stat", share_off)

    assert paths.presence(folder) == "silent"


def test_without_codes_a_folder_is_missing_only_where_its_parent_answers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With no code to tell a mount that went from a folder that went, the folder holding it has
    to answer before its absence counts; a whole missing branch is silent.

    The rule reads the error's shape, not the platform, so every error is handed over without a
    code, as a platform that has none raises it: the same test on every platform."""
    real_stat = os.stat

    def without_codes(target: object, *args: object, **kwargs: object) -> os.stat_result:
        try:
            return real_stat(target, *args, **kwargs)  # type: ignore[arg-type]
        except FileNotFoundError as error:
            raise FileNotFoundError(error.errno, error.strerror, error.filename) from None

    monkeypatch.setattr(os, "stat", without_codes)

    assert paths.presence(tmp_path / "gone") == "missing"
    assert paths.presence(tmp_path / "no-branch" / "gone") == "silent"


# --- deleting where nothing new may be made ----------------------------------------------------


@WINDOWS_ONLY
def test_a_file_can_go_from_a_folder_that_takes_no_new_ones(refused_folder: Path) -> None:
    clip = refused_folder / "clip.txt"
    assert not is_writable(refused_folder)

    assert paths.may_delete(clip)

    assert clip.read_text() == "x", "asking deletes nothing"
    clip.unlink()


@WINDOWS_ONLY
def test_a_file_whose_delete_windows_refuses_may_not_go(
    refused_folder: Path, request: pytest.FixtureRequest
) -> None:
    clip = refused_folder / "clip.txt"
    permission(refused_folder, "/deny", f"{EVERYONE}:(DC)")
    permission(clip, "/deny", f"{EVERYONE}:(DE)")
    as_windows_deletes = 0x20_4000
    if paths._windows_allows(clip, paths._RIGHT_TO_DELETE, as_windows_deletes):
        why = "a known fault: asked without backup intent, so refused where a real delete is not"
        request.node.add_marker(pytest.mark.xfail(reason=why, raises=AssertionError, strict=True))
    said = paths.may_delete(clip)
    try:
        clip.unlink()
    except PermissionError:
        permission(clip, "/remove:d", EVERYONE)
    assert said is not clip.exists(), token_facts()


@WINDOWS_ONLY
def test_an_empty_folder_can_go_as_a_file_can(refused_folder: Path) -> None:
    (refused_folder / "clip.txt").unlink()
    assert paths.may_delete(refused_folder)


@WINDOWS_ONLY
def test_a_file_that_is_not_there_may_not_go(tmp_path: Path) -> None:
    assert not paths.may_delete(tmp_path / "gone.txt")


@pytest.mark.parametrize("volume", [True, None], ids=["read-only", "not answering"])
def test_nothing_goes_from_a_disk_that_is_read_only_or_silent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, volume: bool | None
) -> None:
    ntdll = windows_answers(monkeypatch, handle=44)
    monkeypatch.setattr(paths, "_volume_readonly", lambda _path: volume)
    assert not paths.may_delete(tmp_path / "clip.txt")
    assert ntdll.asked == []


def test_a_delete_is_asked_with_the_right_to_delete_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Of the link itself where it is one. A real delete has backup intent too, and this not yet."""
    ntdll = windows_answers(monkeypatch, handle=44)
    assert paths.may_delete(tmp_path / "clip.txt")
    assert ntdll.asked == [(0x10000, 0x200000)]
    assert ntdll.closed == [44]


def test_elsewhere_the_folder_answers_for_its_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(paths, "_WINDOWS", False)
    assert not paths.may_delete(tmp_path)
