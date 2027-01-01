# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import hashlib
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from sift.kernel.config import vendor_folder
from sift.kernel.log import get_logger
from sift.kernel.threads import waits_on_storage

log = get_logger(__name__)

PROGRAM = "wireproxy.exe"

VERSION = "1.1.3+sift.3"

SHA256 = "abc59c3820986ec8bd8d270ae1285003d7da1bdec6e9996fd3264475721af8a3"

CLIENT_REMOVED = (
    "Your antivirus removed Sift's tunnel program. Restore it from quarantine and"
    " allow it, or install Sift again."
)

CLIENT_CHANGED = (
    "Something changed Sift's tunnel program, so Sift can't use it. Install Sift again."
)

_CHUNK = 1 << 20


@dataclass(frozen=True, slots=True)
class _Seen:
    size: int
    modified_ns: int
    sound: bool


class ClientCheck:
    def __init__(
        self, folder: Callable[[], Path | None] = vendor_folder, *, digest: str = SHA256
    ) -> None:
        self._folder = folder
        self._digest = digest
        self._seen: _Seen | None = None
        self._said: str | None = None
        self._lock = threading.Lock()

    @waits_on_storage
    def fault(self) -> str | None:
        with self._lock:
            found = self._look()
            if found != self._said:
                if found is None:
                    log.info("tunnel.client_restored")
                else:
                    log.warning(
                        "tunnel.client_lost",
                        reason="removed" if found == CLIENT_REMOVED else "changed",
                    )
                self._said = found
            return found

    def _look(self) -> str | None:
        folder = self._folder()
        if folder is None:
            return None
        program = folder / PROGRAM
        try:
            status = program.stat()
        except OSError:
            self._seen = None
            return CLIENT_REMOVED
        seen = self._seen
        if seen is None or (seen.size, seen.modified_ns) != (status.st_size, status.st_mtime_ns):
            try:
                sound = _digest_of(program) == self._digest
            except OSError:
                self._seen = None
                return CLIENT_REMOVED
            seen = _Seen(size=status.st_size, modified_ns=status.st_mtime_ns, sound=sound)
            self._seen = seen
        return None if seen.sound else CLIENT_CHANGED


def _digest_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(_CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


CHECK = ClientCheck()


async def client_fault() -> str | None:
    return await asyncio.to_thread(CHECK.fault)


__all__ = [
    "CHECK",
    "CLIENT_CHANGED",
    "CLIENT_REMOVED",
    "PROGRAM",
    "SHA256",
    "VERSION",
    "ClientCheck",
    "client_fault",
]
