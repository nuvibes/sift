# SPDX-License-Identifier: AGPL-3.0-or-later
# quirk: Python's Popen has no token argument, and Windows confines a program only as it is started

from __future__ import annotations

import contextlib
import os
import subprocess
import sys
import tempfile
import threading
import time
import weakref
from collections.abc import Iterator, Mapping, Sequence
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from enum import Enum
from functools import cache
from pathlib import Path
from typing import Any

from sift.kernel.long_paths import (
    listed,
    open_whole,
    plain_path,
    real_path,
    system_path,
    system_tree,
    tool_path,
)
from sift.kernel.subprocess_jobs import _held_to
from sift.kernel.subprocess_policy import (
    FFMPEG,
    Plan,
    allowed,
    decoder,
    plan,
    reads_a_file,
    tool_environment,
    whitelisted,
)
from sift.kernel.subprocess_priority import _process_api

_CONFINING: ContextVar[bool] = ContextVar("sift_tool_confined", default=False)

LOW_LABEL = "S:(ML;OICI;NW;;;LW)"
# quirk: Windows reads a file that carries no integrity label as medium
MEDIUM_LABEL = "S:(ML;;NW;;;ME)"

_SE_FILE_OBJECT = 1
_LABEL_SECURITY_INFORMATION = 0x10
_DACL_SECURITY_INFORMATION = 0x4
_UNPROTECTED_DACL_SECURITY_INFORMATION = 0x20000000
_NO_RIGHTS_OF_ITS_OWN = "D:"
_PROTECTED_DACL_SECURITY_INFORMATION = 0x80000000
_ONE_ACCOUNT_ONLY = "D:P(A;;FA;;;{sid})"
_TOKEN_QUERY = 0x0008
_TOKEN_USER = 1
_SDDL_REVISION = 1
_DISABLE_MAX_PRIVILEGE = 0x1
_LUA_TOKEN = 0x4
_TOKEN_INTEGRITY_LEVEL = 25
_SE_GROUP_INTEGRITY = 0x20
_LOW_INTEGRITY_SID = "S-1-16-4096"
_TOKEN_RIGHTS = 0x0001 | 0x0002 | 0x0008 | 0x0080 | 0x0100
_CREATE_UNICODE_ENVIRONMENT = 0x00000400
_EXTENDED_STARTUPINFO_PRESENT = 0x00080000
_HANDLE_LIST = 0x00020002
_WAIT_TIMEOUT = 0x102
_DRIVE_REMOTE = 4

PROOF_SECONDS = 10.0
LONGEST_PROOF_SECONDS = 60.0
ASKED_AGAIN_SECONDS = 30.0

_PROOF_FLAGS = 0x08000000 | 0x4


class Proof(Enum):
    CONFINED = "confined"
    ORDINARY = "ordinary"
    LAUNCHER = "launcher"
    UNSETTLED = "unsettled"


class StartsAnother(Exception):
    pass


@dataclass(slots=True)
class _State:
    lock: threading.Lock = field(default_factory=threading.Lock)
    token: int | None = None
    refused: bool = False
    proven: dict[str, Proof] = field(default_factory=dict)
    unsettled: dict[str, tuple[int, float]] = field(default_factory=dict)
    answered: dict[str, int] = field(default_factory=dict)
    decoders: dict[str, str] = field(default_factory=dict)
    installed: bool = False
    logged: set[str] = field(default_factory=set)
    lost: dict[str, int] = field(default_factory=dict)


_STATE = _State()


def log_once(event: str, **fields: Any) -> None:
    if event in _STATE.logged:
        return
    _STATE.logged.add(event)
    from sift.kernel.log import get_logger

    get_logger(__name__).warning(event, **fields)


def _signatures(ctypes: Any, w: Any) -> dict[str, dict[str, tuple[list[Any], Any]]]:
    p, h, d, ok, ref = ctypes.c_void_p, w.HANDLE, w.DWORD, w.BOOL, ctypes.POINTER
    size = ctypes.c_size_t
    return {
        "kernel32": {
            "GetCurrentProcess": ([], h),
            "CloseHandle": ([h], ok),
            "LocalFree": ([p], p),
            "WaitForSingleObject": ([h, d], d),
            "GetExitCodeProcess": ([h, ref(d)], ok),
            "TerminateProcess": ([h, w.UINT], ok),
            "GetDriveTypeW": ([w.LPCWSTR], w.UINT),
            "InitializeProcThreadAttributeList": ([p, d, d, ref(size)], ok),
            "UpdateProcThreadAttribute": ([p, d, size, p, size, p, p], ok),
            "DeleteProcThreadAttributeList": ([p], None),
        },
        "advapi32": {
            "OpenProcessToken": ([h, d, ref(h)], ok),
            "CreateRestrictedToken": ([h, d, d, p, d, p, d, p, ref(h)], ok),
            "ConvertStringSidToSidW": ([w.LPCWSTR, ref(p)], ok),
            "GetLengthSid": ([p], d),
            "SetTokenInformation": ([h, ctypes.c_int, p, d], ok),
            "GetTokenInformation": ([h, ctypes.c_int, p, d, ref(d)], ok),
            "ConvertSidToStringSidW": ([p, ref(w.LPWSTR)], ok),
            "CreateProcessAsUserW": ([h, w.LPCWSTR, w.LPWSTR, p, p, ok, d, p, w.LPCWSTR, p, p], ok),
            "ConvertStringSecurityDescriptorToSecurityDescriptorW": ([w.LPCWSTR, d, ref(p), p], ok),
            "GetSecurityDescriptorSacl": ([p, ref(ok), ref(p), ref(ok)], ok),
            "GetSecurityDescriptorDacl": ([p, ref(ok), ref(p), ref(ok)], ok),
            "SetNamedSecurityInfoW": ([w.LPWSTR, ctypes.c_int, d, p, p, p, p], d),
        },
    }


@cache
def _api() -> Any:
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes as w

    loaded = []
    for name, calls in _signatures(ctypes, w).items():
        library = ctypes.WinDLL(name, use_last_error=True)  # type: ignore[attr-defined, unused-ignore]
        for call, (arguments, answer) in calls.items():
            function = getattr(library, call)
            function.argtypes = arguments
            function.restype = answer
        loaded.append(library)
    return tuple(loaded)


def _make_token() -> int | None:
    import ctypes
    from ctypes import wintypes as w

    kernel32, adv = _api()
    own = w.HANDLE()
    if not adv.OpenProcessToken(kernel32.GetCurrentProcess(), _TOKEN_RIGHTS, ctypes.byref(own)):
        return None
    made = w.HANDLE()
    try:
        flags = _DISABLE_MAX_PRIVILEGE | _LUA_TOKEN
        if not adv.CreateRestrictedToken(own, flags, 0, None, 0, None, 0, None, ctypes.byref(made)):
            return None
    finally:
        kernel32.CloseHandle(own)
    sid = ctypes.c_void_p()
    if not adv.ConvertStringSidToSidW(_LOW_INTEGRITY_SID, ctypes.byref(sid)):
        kernel32.CloseHandle(made)
        return None

    class Label(ctypes.Structure):
        _fields_ = (("Sid", ctypes.c_void_p), ("Attributes", w.DWORD))

    label = Label(sid, _SE_GROUP_INTEGRITY)
    size = ctypes.sizeof(label) + adv.GetLengthSid(sid)
    lowered = adv.SetTokenInformation(made, _TOKEN_INTEGRITY_LEVEL, ctypes.byref(label), size)
    kernel32.LocalFree(sid)
    if not lowered:
        kernel32.CloseHandle(made)
        return None
    return int(made.value or 0) or None


def token() -> int | None:
    if _api() is None:
        return None
    with _STATE.lock:
        if _STATE.token is None and not _STATE.refused:
            _STATE.token = _make_token()
            if _STATE.token is None:
                _STATE.refused = True
                log_once("subprocess.confinement_unavailable", reason="token")
        return _STATE.token


def _environment_block(env: Any) -> Any:
    import ctypes

    if env is None:
        return None
    pairs = sorted(((str(k), str(v)) for k, v in env.items()), key=lambda kv: kv[0].upper())
    text = "".join(f"{k}={v}\0" for k, v in pairs) + "\0"
    return ctypes.create_unicode_buffer(text, len(text))


@cache
def _structures() -> tuple[Any, Any]:
    import ctypes
    from ctypes import wintypes as w

    d, text = w.DWORD, w.LPWSTR
    sizes = ("dwX", "dwY", "dwXSize", "dwYSize", "dwXCountChars", "dwYCountChars")

    class StartupInfo(ctypes.Structure):
        _fields_ = (
            ("cb", d),
            ("lpReserved", text),
            ("lpDesktop", text),
            ("lpTitle", text),
            *((name, d) for name in sizes),
            ("dwFillAttribute", d),
            ("dwFlags", d),
            ("wShowWindow", w.WORD),
            ("cbReserved2", w.WORD),
            ("lpReserved2", ctypes.c_void_p),
            ("hStdInput", w.HANDLE),
            ("hStdOutput", w.HANDLE),
            ("hStdError", w.HANDLE),
        )

    class StartupInfoEx(ctypes.Structure):
        _fields_ = (("StartupInfo", StartupInfo), ("lpAttributeList", ctypes.c_void_p))

    class ProcessInformation(ctypes.Structure):
        _fields_ = (("hProcess", w.HANDLE), ("hThread", w.HANDLE), ("dwId", d), ("dwThreadId", d))

    return StartupInfoEx, ProcessInformation


def _handle_list(handles: list[int]) -> tuple[Any, Any]:
    import ctypes
    from ctypes import wintypes as w

    kernel32, _adv = _api()
    size = ctypes.c_size_t(0)
    kernel32.InitializeProcThreadAttributeList(None, 1, 0, ctypes.byref(size))
    attributes = ctypes.create_string_buffer(size.value)
    if not kernel32.InitializeProcThreadAttributeList(attributes, 1, 0, ctypes.byref(size)):
        raise ctypes.WinError(ctypes.get_last_error())  # type: ignore[attr-defined, unused-ignore]
    listed = (w.HANDLE * len(handles))(*handles)
    if not kernel32.UpdateProcThreadAttribute(
        attributes, 0, _HANDLE_LIST, listed, ctypes.sizeof(listed), None, None
    ):
        kernel32.DeleteProcThreadAttributeList(attributes)
        raise ctypes.WinError(ctypes.get_last_error())  # type: ignore[attr-defined, unused-ignore]
    return attributes, listed


def _start_as(
    held: int,
    inherit: int,
    executable: str | None,
    args: str,
    flags: int,
    env: Any,
    cwd: str | None,
    info: Any,
) -> tuple[int, int, int, int]:
    import ctypes

    kernel32, adv = _api()
    startup_ex, process_information = _structures()
    ex = startup_ex()
    ex.StartupInfo.cb = ctypes.sizeof(ex.StartupInfo)
    passes = bool(inherit)
    handles: list[int] = []
    if info is not None:
        ex.StartupInfo.dwFlags = info.dwFlags
        ex.StartupInfo.wShowWindow = info.wShowWindow
        ex.StartupInfo.hStdInput = info.hStdInput or None
        ex.StartupInfo.hStdOutput = info.hStdOutput or None
        ex.StartupInfo.hStdError = info.hStdError or None
        handles = [int(h) for h in (info.lpAttributeList or {}).get("handle_list", [])]
    attributes = listed = None
    if handles:
        attributes, listed = _handle_list(handles)
        ex.lpAttributeList = ctypes.cast(attributes, ctypes.c_void_p)
        ex.StartupInfo.cb = ctypes.sizeof(ex)
        flags |= _EXTENDED_STARTUPINFO_PRESENT
        passes = True
    block = _environment_block(env)
    if block is not None:
        flags |= _CREATE_UNICODE_ENVIRONMENT
    line = ctypes.create_unicode_buffer(args)
    done = process_information()
    try:
        made = adv.CreateProcessAsUserW(
            held,
            executable,
            line,
            None,
            None,
            passes,
            flags,
            block,
            cwd,
            ctypes.byref(ex),
            ctypes.byref(done),
        )
        if not made:
            raise ctypes.WinError(ctypes.get_last_error())  # type: ignore[attr-defined, unused-ignore]
    finally:
        if attributes is not None:
            kernel32.DeleteProcThreadAttributeList(attributes)
    del listed
    return int(done.hProcess), int(done.hThread), int(done.dwId), int(done.dwThreadId)


class _Launcher:
    def __init__(self, real: Any) -> None:
        self._real = real

    def __getattr__(self, name: str) -> Any:
        return getattr(self._real, name)

    def CreateProcess(
        self,
        executable: str | None,
        args: str,
        process_attributes: Any,
        thread_attributes: Any,
        inherit: int,
        flags: int,
        env: Any,
        cwd: str | None,
        info: Any,
    ) -> tuple[int, int, int, int]:
        held = token() if _CONFINING.get() else None
        if held is None:
            return self._real.CreateProcess(  # type: ignore[no-any-return]
                executable,
                args,
                process_attributes,
                thread_attributes,
                inherit,
                flags,
                env,
                cwd,
                info,
            )
        return _start_as(held, inherit, executable, args, flags, env, cwd, info)


def _install() -> bool:
    if _api() is None:
        return False
    with _STATE.lock:
        if not _STATE.installed:
            real = subprocess._winapi  # type: ignore[attr-defined]
            if not isinstance(real, _Launcher):
                subprocess._winapi = _Launcher(real)  # type: ignore[attr-defined]
            _STATE.installed = True
    return True


def _proven(proof: Sequence[str], processes: int | None = None) -> Proof:
    if not proof:
        return Proof.CONFINED
    key = os.path.normcase(proof[0])
    with _STATE.lock:
        known = _STATE.proven.get(key)
        tries, due = _STATE.unsettled.get(key, (0, 0.0))
    if known is not None:
        return known
    if tries and time.monotonic() < due:
        return Proof.UNSETTLED
    found = _judged(proof, processes, min(PROOF_SECONDS * 2**tries, LONGEST_PROOF_SECONDS))
    if found is Proof.UNSETTLED:
        with _STATE.lock:
            _STATE.unsettled[key] = (tries + 1, time.monotonic() + ASKED_AGAIN_SECONDS)
        log_once("subprocess.confinement_unsettled", program=Path(proof[0]).name)
        return found
    with _STATE.lock:
        first = key not in _STATE.proven
        found = _STATE.proven.setdefault(key, found)
    if first and found is Proof.LAUNCHER:
        _say_launcher(proof[0])
    elif first and found is Proof.ORDINARY and token() is not None:
        _say_refused(proof[0], _STATE.answered.get(key))
    return found


def _judged(proof: Sequence[str], processes: int | None, seconds: float) -> Proof:
    held = token()
    if held is None:
        own = _prove(proof, processes, None, seconds)
        return own if own in (Proof.LAUNCHER, Proof.UNSETTLED) else Proof.ORDINARY
    confined = _prove(proof, processes, held, seconds)
    if confined is not Proof.ORDINARY:
        return confined
    own = _prove(proof, processes, None, seconds)
    if own is Proof.CONFINED:
        return _prove(proof, processes, held, seconds)
    return Proof.LAUNCHER if own is Proof.LAUNCHER else Proof.UNSETTLED


def _say_refused(named: str, answered: int | None) -> None:
    from sift.kernel.log import get_logger

    get_logger(__name__).warning(
        "subprocess.confinement_refused",
        program=Path(named).name,
        answered=None if answered is None else f"0x{answered & 0xFFFFFFFF:08X}",
    )


def _say_launcher(named: str) -> None:
    from sift.kernel.config import vendor_folder
    from sift.kernel.log import get_logger

    program = Path(named)
    if program.parent == Path():
        found = "path"
    else:
        found = "shipped" if program.parent == vendor_folder() else "setting"
    get_logger(__name__).error("subprocess.tool_is_a_launcher", program=program.name, found=found)


def _prove(proof: Sequence[str], processes: int | None, held: int | None, seconds: float) -> Proof:
    import ctypes
    from ctypes import wintypes as w

    kernel32, _adv = _api()
    line = subprocess.list2cmdline(proof)
    env = tool_environment()
    try:
        if held is not None:
            started = _start_as(held, 0, None, line, _PROOF_FLAGS, env, None, None)
        else:
            started = subprocess._winapi.CreateProcess(  # type: ignore[attr-defined, unused-ignore]
                None,
                line,
                None,
                None,
                0,
                _PROOF_FLAGS,
                env,
                None,
                subprocess.STARTUPINFO(),  # type: ignore[attr-defined, unused-ignore]
            )
    except OSError as refused:
        if held is not None:
            _STATE.answered[os.path.normcase(proof[0])] = getattr(refused, "winerror", None) or 0
        return Proof.ORDINARY
    process, thread = started[:2]
    try:
        with _held_to(process, processes) as refused_another:
            _process_api().NtResumeProcess(process)
            if kernel32.WaitForSingleObject(process, int(seconds * 1000)) == _WAIT_TIMEOUT:
                kernel32.TerminateProcess(process, 1)
                return Proof.LAUNCHER if refused_another() else Proof.UNSETTLED
            code = w.DWORD()
            kernel32.GetExitCodeProcess(process, ctypes.byref(code))
            if code.value == 0:
                return Proof.CONFINED
            if held is not None:
                _STATE.answered[os.path.normcase(proof[0])] = code.value
            return Proof.LAUNCHER if refused_another() else Proof.ORDINARY
    finally:
        kernel32.CloseHandle(process)
        kernel32.CloseHandle(thread)


def available(proof: Sequence[str] = (), processes: int | None = None) -> bool:
    if not _install():
        return False
    found = _proven(proof, processes)
    if found is Proof.LAUNCHER:
        raise StartsAnother(proof[0])
    return found is not Proof.ORDINARY and token() is not None


def refuse_launcher(program: str) -> None:
    chosen = plan([program])
    available(chosen.proof, chosen.processes)


@contextlib.contextmanager
def confining(wanted: bool = True) -> Iterator[None]:
    if not wanted:
        yield
        return
    mark = _CONFINING.set(True)
    try:
        yield
    finally:
        _CONFINING.reset(mark)


def set_label(path: Path, sddl: str) -> bool:
    return _set_security(path, sddl, _LABEL_SECURITY_INFORMATION)


def inherit_rights(path: Path) -> bool:
    return _set_security(
        path,
        _NO_RIGHTS_OF_ITS_OWN,
        _DACL_SECURITY_INFORMATION | _UNPROTECTED_DACL_SECURITY_INFORMATION,
    )


def only_this_account(path: Path) -> bool:
    sid = _own_account() if _api() is not None else None
    if sid is None:
        return False
    return _set_security(
        path,
        _ONE_ACCOUNT_ONLY.format(sid=sid),
        _DACL_SECURITY_INFORMATION | _PROTECTED_DACL_SECURITY_INFORMATION,
    )


@cache
def _own_account() -> str | None:
    import ctypes
    from ctypes import wintypes as w

    kernel32, adv = _api()
    own = w.HANDLE()
    if not adv.OpenProcessToken(kernel32.GetCurrentProcess(), _TOKEN_QUERY, ctypes.byref(own)):
        return None
    try:
        size = w.DWORD()
        adv.GetTokenInformation(own, _TOKEN_USER, None, 0, ctypes.byref(size))
        held = ctypes.create_string_buffer(max(size.value, 1))
        named = w.LPWSTR()
        if not (
            adv.GetTokenInformation(own, _TOKEN_USER, held, size, ctypes.byref(size))
            and adv.ConvertSidToStringSidW(
                ctypes.cast(held, ctypes.POINTER(ctypes.c_void_p)).contents, ctypes.byref(named)
            )
        ):
            return None
        try:
            return str(named.value)
        finally:
            kernel32.LocalFree(ctypes.cast(named, ctypes.c_void_p))
    finally:
        kernel32.CloseHandle(own)


def _set_security(path: Path, sddl: str, information: int) -> bool:
    if _api() is None:
        return False
    import ctypes
    from ctypes import wintypes as w

    kernel32, adv = _api()
    described = ctypes.c_void_p()
    if not adv.ConvertStringSecurityDescriptorToSecurityDescriptorW(
        sddl, _SDDL_REVISION, ctypes.byref(described), None
    ):
        return False
    try:
        rights = information & _DACL_SECURITY_INFORMATION
        read = adv.GetSecurityDescriptorDacl if rights else adv.GetSecurityDescriptorSacl
        present, defaulted = w.BOOL(), w.BOOL()
        listed = ctypes.c_void_p()
        if not read(
            described, ctypes.byref(present), ctypes.byref(listed), ctypes.byref(defaulted)
        ):
            return False
        dacl, sacl = (listed, None) if rights else (None, listed)
        status = adv.SetNamedSecurityInfoW(
            ctypes.create_unicode_buffer(system_path(path)),
            _SE_FILE_OBJECT,
            information,
            None,
            None,
            dacl,
            sacl,
        )
        return bool(status == 0)
    finally:
        kernel32.LocalFree(described)


@dataclass(slots=True)
class Opened:
    made: list[Path] = field(default_factory=list)
    labelled: list[Path] = field(default_factory=list)
    folders: list[Path] = field(default_factory=list)
    found: bool = False
    staged: list[tuple[Path, Path]] = field(default_factory=list)
    stages: list[Path] = field(default_factory=list)
    instead: dict[Path, Path] = field(default_factory=dict)


STAGE_PREFIX = ".sift-out-"


def _stage(opened: Opened, path: Path) -> bool:
    try:
        made = tempfile.mkdtemp(prefix=STAGE_PREFIX, dir=system_tree(path.parent))
    except OSError:
        return False
    stage = Path(plain_path(made))
    if not set_label(stage, LOW_LABEL):
        with contextlib.suppress(OSError):
            os.rmdir(system_path(stage))  # nosemgrep: sift-no-file-removal-outside-delete-trash
        return False
    opened.stages.append(stage)
    opened.instead[path] = stage / path.name
    if "%" not in path.name:
        open_whole(stage / path.name, "xb").close()
        opened.staged.append((stage / path.name, path))
    else:
        opened.staged.append((stage, path.parent))
    return True


def is_remote(path: Path) -> bool:
    if _names_a_share(str(path)):
        return True
    if _api() is None:
        return False
    try:
        return _names_a_share(str(real_path(path.parent)))
    except (OSError, RuntimeError):
        return False


def _names_a_share(text: str) -> bool:
    text = plain_path(text.replace("/", "\\"))
    if text.startswith(("\\\\?\\", "\\\\.\\")):
        return False
    if text.startswith("\\\\"):
        return True
    api = _api()
    if api is None or len(text) < 2 or text[1] != ":":
        return False
    kernel32, _adv = api
    return bool(kernel32.GetDriveTypeW(text[:2] + "\\") == _DRIVE_REMOTE)


def open_outputs(paths: Sequence[Path]) -> Opened:
    opened = Opened()
    for path in paths:
        if os.path.isdir(system_path(path)) or not os.path.isdir(system_path(path.parent)):
            continue
        if "%" in path.name:
            _open_sequence(opened, path)
            continue
        if os.path.exists(system_path(path)):
            opened.found = True
        else:
            try:
                open_whole(path, "xb").close()
            except OSError:
                continue
            opened.made.append(path)
        if set_label(path, LOW_LABEL):
            opened.labelled.append(path)
        elif not _stage(opened, path):
            _count(UNLABELLED)
    return opened


def _open_sequence(opened: Opened, path: Path) -> None:
    if path.parent in opened.folders or path in opened.instead:
        return
    if set_label(path.parent, LOW_LABEL):
        opened.folders.append(path.parent)
    elif not _stage(opened, path):
        _count(UNLABELLED)


def _as_made_there(path: Path) -> None:
    if not inherit_rights(path):
        _count(UNINHERITED)


def _moved(opened: Opened) -> None:
    for staged, real in opened.staged:
        if os.path.isdir(system_path(staged)):
            with contextlib.suppress(OSError):
                for written in sorted(one for one, _entry in listed(staged)):
                    set_label(written, MEDIUM_LABEL)
                    # nosemgrep: sift-no-file-removal-outside-delete-trash
                    os.replace(system_path(written), system_path(real / written.name))
                    _as_made_there(real / written.name)
            continue
        with contextlib.suppress(OSError):
            if os.stat(system_path(staged)).st_size > 0:
                set_label(staged, MEDIUM_LABEL)
                # nosemgrep: sift-no-file-removal-outside-delete-trash
                os.replace(system_path(staged), system_path(real))
                _as_made_there(real)
    for stage in opened.stages:
        _take_away(stage)


def _take_away(stage: Path) -> None:
    with contextlib.suppress(OSError):
        for left in [one for one, _entry in listed(stage)]:
            os.unlink(system_path(left))  # nosemgrep: sift-no-file-removal-outside-delete-trash
        os.rmdir(system_path(stage))  # nosemgrep: sift-no-file-removal-outside-delete-trash


def close_outputs(opened: Opened) -> None:
    _moved(opened)
    for folder in opened.folders:
        set_label(folder, MEDIUM_LABEL)
        with contextlib.suppress(OSError):
            for written, _entry in listed(folder):
                set_label(written, MEDIUM_LABEL)
    for path in opened.labelled:
        set_label(path, MEDIUM_LABEL)
    for path in opened.made:
        with contextlib.suppress(OSError):
            if os.stat(system_path(path)).st_size == 0:
                os.unlink(system_path(path))  # nosemgrep: sift-no-file-removal-outside-delete-trash


@dataclass(slots=True)
class _Launch:
    opened: Opened | None
    processes: int | None


_LAUNCHES: weakref.WeakKeyDictionary[subprocess.Popen[bytes], _Launch] = weakref.WeakKeyDictionary()


def decoders_of(program: str) -> str:
    key = os.path.normcase(program)
    known = _STATE.decoders.get(key)
    if known is not None:
        return known
    try:
        answer = subprocess.run(  # noqa: S603
            [program, "-hide_banner", "-decoders"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=LONGEST_PROOF_SECONDS,
            env=tool_environment(),
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    found = allowed(answer.stdout.decode("ascii", "replace").replace("\r", ""))
    if not found:
        log_once("subprocess.decoders_unlisted", program=Path(program).name)
    return _STATE.decoders.setdefault(key, found)


def prepare(
    argv: Sequence[str],
    extra_env: Mapping[str, str] | None = None,
    confined: bool | None = None,
    writes: Sequence[Path] = (),
) -> tuple[Plan, bool, Opened | None]:
    chosen = plan(argv, extra_env=extra_env, confined=confined, writes=writes)
    chosen = replace(chosen, writes=tuple(_plainly(one) for one in chosen.writes))
    confinable = chosen.confined and available(chosen.proof, chosen.processes)
    if reads_a_file(argv):
        chosen = replace(chosen, argv=whitelisted(argv, decoders_of(argv[0])))
    if not chosen.confined:
        return chosen, False, None
    if not confinable:
        _lost(chosen)
        return chosen, False, None
    if any(is_remote(one) for one in chosen.writes):
        log_once("subprocess.confinement_skipped", reason="output on a share")
        _count(SHARE)
        return chosen, False, None
    opened = open_outputs(chosen.writes)
    command = _instead(chosen.argv, opened)
    if decoder(command) == FFMPEG and opened.made and not opened.found and "-y" not in command:
        command = [command[0], "-y", *command[1:]]
    return replace(chosen, argv=command), True, opened


def _plainly(part: str | Path) -> Path:
    return Path(plain_path(str(part)))


def _instead(argv: Sequence[str], opened: Opened) -> list[str]:
    named = {_plainly(part) for part in argv[1:]}
    for path in [one for one in opened.instead if one not in named]:
        stage = opened.instead.pop(path).parent
        opened.staged[:] = [
            pair for pair in opened.staged if stage not in (pair[0], pair[0].parent)
        ]
        _take_away(stage)
        opened.stages.remove(stage)
        _count(UNLABELLED)
    if not opened.instead:
        return list(argv)
    found = ((part, opened.instead.get(_plainly(part))) for part in argv[1:])
    return [argv[0], *(part if staged is None else tool_path(staged) for part, staged in found)]


UNAVAILABLE = "unavailable"
SHARE = "share"
UNLABELLED = "unlabelled"
UNINHERITED = "uninherited"


def _count(why: str) -> None:
    with _STATE.lock:
        _STATE.lost[why] = _STATE.lost.get(why, 0) + 1


def _lost(chosen: Plan) -> None:
    if _api() is None:
        return
    if _STATE.refused:
        _count(UNAVAILABLE)
    else:
        _count(Path(chosen.argv[0]).name.lower())


def readings() -> dict[str, Any] | None:
    if _api() is None:
        return None
    with _STATE.lock:
        lost = dict(_STATE.lost)
    return {"lost": sum(lost.values()), "by_why": lost}


@contextlib.contextmanager
def launching(opened: Opened | None) -> Iterator[None]:
    try:
        yield
    except BaseException:
        if opened is not None:
            close_outputs(opened)
        raise


def launched(process: subprocess.Popen[bytes], chosen: Plan, opened: Opened | None) -> None:
    if opened is not None or chosen.processes is not None:
        _LAUNCHES[process] = _Launch(opened=opened, processes=chosen.processes)


def process_limit(process: subprocess.Popen[bytes]) -> int | None:
    launch = _LAUNCHES.get(process)
    return None if launch is None else launch.processes


def taken(process: subprocess.Popen[bytes]) -> Opened | None:
    launch = _LAUNCHES.pop(process, None)
    return None if launch is None else launch.opened


def released(process: subprocess.Popen[bytes]) -> None:
    opened = taken(process)
    if opened is not None:
        close_outputs(opened)


__all__ = [
    "LOW_LABEL",
    "MEDIUM_LABEL",
    "SHARE",
    "STAGE_PREFIX",
    "UNAVAILABLE",
    "UNINHERITED",
    "UNLABELLED",
    "Opened",
    "Proof",
    "StartsAnother",
    "available",
    "close_outputs",
    "confining",
    "inherit_rights",
    "is_remote",
    "launched",
    "launching",
    "log_once",
    "open_outputs",
    "prepare",
    "process_limit",
    "readings",
    "refuse_launcher",
    "released",
    "set_label",
    "taken",
    "token",
]
