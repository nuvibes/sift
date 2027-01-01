# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import struct
from collections.abc import Iterable, Mapping
from pathlib import Path

from blake3 import blake3

from sift.kernel.long_paths import open_whole
from sift.kernel.threads import in_turn
from sift.slices.swap.device import Device
from sift.slices.swap.transfer import (
    CHUNK_SIZE,
    Prepared,
    chunk_count,
    chunk_digest,
    read_ready_chunk,
)

_VERSION_CONTEXT = b"sift-swap-version-1"


def pieces_digest(digests: Iterable[bytes]) -> str:
    hasher = blake3()
    for one in digests:
        hasher.update(one)
    return hasher.hexdigest()


def staged_digests(path: Path, size: int) -> tuple[str, str]:
    whole, pieces = blake3(), blake3()
    if size:
        with open_whole(path, "rb") as handle:
            while block := handle.read(CHUNK_SIZE):
                whole.update(block)
                pieces.update(chunk_digest(block))
    return whole.hexdigest(), pieces.hexdigest()


def version_of(device: Device, key: str, stamp: tuple[int, int] | None) -> str:
    size, modified = stamp or (0, 0)
    message = _VERSION_CONTEXT + struct.pack(">Qq", size, modified) + key.encode("utf-8")
    return blake3(device.signer.sign(message)).hexdigest()


async def pieces_of(ready: Prepared, known: Mapping[int, bytes]) -> str:
    digests = []
    for index in range(chunk_count(ready.size)):
        piece = known.get(index)
        if piece is None:
            data = await read_ready_chunk(ready, index)
            piece = await in_turn(chunk_digest, data)
        digests.append(piece)
    return pieces_digest(digests)
