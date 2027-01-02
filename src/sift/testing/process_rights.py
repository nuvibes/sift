# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import ctypes
from collections.abc import Iterator
from contextlib import contextmanager


class _Privilege(ctypes.Structure):
    _fields_ = [
        ("Count", ctypes.c_uint32),
        ("Luid", ctypes.c_uint32 * 2),
        ("Attributes", ctypes.c_uint32),
    ]


class ProcessRights:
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

    def __enter__(self) -> ProcessRights:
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
        PRIVILEGES = 3
        luid, held = self._luid(name), self._asked(PRIVILEGES)
        for at in range(4, 4 + 12 * int.from_bytes(held[:4], "little"), 12):
            if held[at : at + 8] == luid:
                return int.from_bytes(held[at + 8 : at + 12], "little")
        return None

    def turn(self, name: str, *, on: bool) -> None:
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


@contextmanager
def held_by_permissions() -> Iterator[None]:
    with ProcessRights() as rights:
        names = (rights.BACKUP, rights.RESTORE)
        on = [one for one in names if (rights.attributes(one) or 0) & rights.ENABLED]
        for name in on:
            rights.turn(name, on=False)
        try:
            yield
        finally:
            for name in on:
                rights.turn(name, on=True)
