# SPDX-License-Identifier: AGPL-3.0-or-later
# quirk: Windows wants a cancelled read collected before the watched folder's handle is closed

from __future__ import annotations

import ctypes
from collections.abc import Callable
from ctypes.wintypes import BOOL, DWORD, HANDLE, LPCWSTR, LPVOID
from functools import partial
from typing import TYPE_CHECKING, Any, cast

from watchdog.observers.api import DEFAULT_OBSERVER_TIMEOUT, BaseObserver, EventEmitter
from watchdog.observers.read_directory_changes import WindowsApiEmitter
from watchdog.observers.winapi import (
    BUFFER_SIZE,
    ERROR_OPERATION_ABORTED,
    FILE_FLAG_BACKUP_SEMANTICS,
    FILE_FLAG_OVERLAPPED,
    FILE_LIST_DIRECTORY,
    FILE_NOTIFY_CHANGE_LAST_ACCESS,
    OPEN_EXISTING,
    WATCHDOG_FILE_NOTIFY_FLAGS,
    WATCHDOG_FILE_SHARE_FLAGS,
    WinAPINativeEvent,
    _parse_event_buffer,
)

from sift.kernel.log import get_logger
from sift.kernel.long_paths import system_path

if TYPE_CHECKING:
    from watchdog.observers.api import EventQueue, ObservedWatch

log = get_logger(__name__)

WATCHED_CHANGES = WATCHDOG_FILE_NOTIFY_FLAGS & ~FILE_NOTIFY_CHANGE_LAST_ACCESS

_WAIT_TIMEOUT = 0x00000102

ERROR_NOTIFY_ENUM_DIR = 1022


class _Offsets(ctypes.Structure):
    _fields_ = (("Offset", DWORD), ("OffsetHigh", DWORD))


class _Where(ctypes.Union):
    _fields_ = (("at", _Offsets), ("Pointer", LPVOID))


class _OVERLAPPED(ctypes.Structure):
    _fields_ = (
        ("Internal", LPVOID),
        ("InternalHigh", LPVOID),
        ("where", _Where),
        ("hEvent", HANDLE),
    )


_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

_LP_OVERLAPPED = ctypes.POINTER(_OVERLAPPED)

_kernel32.CreateFileW.restype = HANDLE
_kernel32.CreateFileW.argtypes = (LPCWSTR, DWORD, DWORD, LPVOID, DWORD, DWORD, HANDLE)

_CreateEventW = _kernel32.CreateEventW
_CreateEventW.restype = HANDLE
_CreateEventW.argtypes = (LPVOID, BOOL, BOOL, LPCWSTR)

_ResetEvent = _kernel32.ResetEvent
_ResetEvent.restype = BOOL
_ResetEvent.argtypes = (HANDLE,)

_CloseHandle = _kernel32.CloseHandle
_CloseHandle.restype = BOOL
_CloseHandle.argtypes = (HANDLE,)

_CancelIoEx = _kernel32.CancelIoEx
_CancelIoEx.restype = BOOL
_CancelIoEx.argtypes = (HANDLE, _LP_OVERLAPPED)

_ReadDirectoryChangesW = _kernel32.ReadDirectoryChangesW
_ReadDirectoryChangesW.restype = BOOL
_ReadDirectoryChangesW.argtypes = (
    HANDLE,
    LPVOID,
    DWORD,
    BOOL,
    DWORD,
    ctypes.POINTER(DWORD),
    _LP_OVERLAPPED,
    LPVOID,
)

_GetOverlappedResult = _kernel32.GetOverlappedResult
_GetOverlappedResult.restype = BOOL
_GetOverlappedResult.argtypes = (HANDLE, _LP_OVERLAPPED, ctypes.POINTER(DWORD), BOOL)

_WaitForSingleObject = _kernel32.WaitForSingleObject
_WaitForSingleObject.restype = DWORD
_WaitForSingleObject.argtypes = (HANDLE, DWORD)

_INVALID_HANDLE = HANDLE(-1).value


class SafeWindowsApiEmitter(WindowsApiEmitter):
    def __init__(
        self,
        event_queue: EventQueue,
        watch: ObservedWatch,
        *,
        timeout: float = DEFAULT_OBSERVER_TIMEOUT,
        event_filter: list[type[Any]] | None = None,
        on_overflow: Callable[[], None] | None = None,
        on_ended: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(event_queue, watch, timeout=timeout, event_filter=event_filter)
        self._on_overflow = on_overflow
        self._on_ended = on_ended
        self._buffer = ctypes.create_string_buffer(BUFFER_SIZE)
        self._overlapped = _OVERLAPPED()
        self._ready: int | None = None
        self._reading = False
        self._letting_go = False

    def on_thread_start(self) -> None:
        handle = _kernel32.CreateFileW(
            system_path(self.watch.path),
            FILE_LIST_DIRECTORY,
            WATCHDOG_FILE_SHARE_FLAGS,
            None,
            OPEN_EXISTING,
            FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OVERLAPPED,
            None,
        )
        if not handle or handle == _INVALID_HANDLE:
            raise OSError(ctypes.get_last_error(), "the folder could not be opened for watching")
        self._whandle = handle
        self._ready = _CreateEventW(None, True, False, None)
        self._overlapped.hEvent = self._ready

    def on_thread_stop(self) -> None:
        self._letting_go = True
        if self._whandle:
            with _quietly():
                _CancelIoEx(self._whandle, ctypes.byref(self._overlapped))

    def run(self) -> None:
        try:
            super().run()
        finally:
            self._let_go()

    def _let_go(self) -> None:
        handle, self._whandle = self._whandle, None
        ready, self._ready = self._ready, None
        if handle:
            if self._reading:
                # quirk: Windows cancels only a read already issued, and a wait on one issued after that never ends
                with _quietly():
                    _CancelIoEx(handle, ctypes.byref(self._overlapped))
                moved = DWORD()
                with _quietly():
                    _GetOverlappedResult(
                        handle, ctypes.byref(self._overlapped), ctypes.byref(moved), True
                    )
                self._reading = False
            with _quietly():
                _CloseHandle(handle)
        if ready:
            with _quietly():
                _CloseHandle(ready)

    def _read_events(self) -> list[WinAPINativeEvent]:
        if not self._whandle or self._letting_go:
            return []
        if not self._reading and not self._begin():
            return []

        waited = _WaitForSingleObject(self._ready, int(max(self.timeout, 0.0) * 1000))
        if waited == _WAIT_TIMEOUT:
            return []

        moved = DWORD()
        ok = _GetOverlappedResult(
            self._whandle, ctypes.byref(self._overlapped), ctypes.byref(moved), False
        )
        self._reading = False
        if not ok:
            error = ctypes.get_last_error()
            if error == ERROR_OPERATION_ABORTED:
                return []
            if error == ERROR_NOTIFY_ENUM_DIR:
                log.info("library.native_watch_overflowed", path=str(self.watch.path))
                if self._on_overflow is not None:
                    self._on_overflow()
                return []
            log.warning("library.native_watch_read_failed", error=error)
            self._end(error)
            return []
        if moved.value == 0:
            # quirk: Windows answers with zero bytes when its change buffer overflowed
            log.info("library.native_watch_overflowed", path=str(self.watch.path))
            if self._on_overflow is not None:
                self._on_overflow()
            return []
        return [
            WinAPINativeEvent(action, src_path)
            for action, src_path in _parse_event_buffer(self._buffer.raw, moved.value)
        ]

    def _begin(self) -> bool:
        _ResetEvent(self._ready)
        ok = _ReadDirectoryChangesW(
            self._whandle,
            ctypes.byref(self._buffer),
            len(self._buffer),
            self.watch.is_recursive,
            WATCHED_CHANGES,
            ctypes.byref(DWORD()),
            ctypes.byref(self._overlapped),
            None,
        )
        if not ok:
            self._end(ctypes.get_last_error())
            return False
        self._reading = True
        return True

    def _end(self, error: int) -> None:
        if self._letting_go:
            return
        log.info("library.native_watch_ended", path=str(self.watch.path), error=error)
        self.stop()
        if self._on_ended is not None:
            self._on_ended()


class SafeWindowsApiObserver(BaseObserver):
    def __init__(
        self,
        *,
        timeout: float = DEFAULT_OBSERVER_TIMEOUT,
        on_overflow: Callable[[], None] | None = None,
        on_ended: Callable[[], None] | None = None,
    ) -> None:
        made = partial(SafeWindowsApiEmitter, on_overflow=on_overflow, on_ended=on_ended)
        super().__init__(cast("type[EventEmitter]", made), timeout=timeout)


class _quietly:
    def __enter__(self) -> None:
        return None

    def __exit__(self, *_: object) -> bool:
        return True
