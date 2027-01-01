# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
import math
import zipfile
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from typing import Any

from blake3 import blake3

from sift.kernel.refused import Answered
from sift.slices.faces import recognize
from sift.slices.faces.models import Vector

FORMAT = 3

READABLE = frozenset({1, 2, 3})

LIBRARY_ID_MAX = 64

MANIFEST = "manifest.json"
VECTORS = "vectors.bin"
PICTURES = "pictures"

_UNPACKED_FLOOR = 64 * 1024 * 1024
_UNPACKED_PER_BYTE = 16

TOO_LARGE = "This file is too large to be a facial fingerprints file, so Sift didn't import it."


class PackError(Answered):
    status = 400


NOT_ONE = "That isn't a facial fingerprints file."


@dataclass(frozen=True, slots=True)
class PackedFace:
    digest: str
    quality: float
    vector: Vector
    picture: bytes | None


@dataclass(frozen=True, slots=True)
class PackedPerson:
    name: str
    aliases: tuple[str, ...]
    links: tuple[str, ...]
    faces: tuple[PackedFace, ...]
    confirmed: int | None = None


@dataclass(frozen=True, slots=True)
class Pack:
    name: str
    version: str
    recognizer: str
    dimension: int
    people: tuple[PackedPerson, ...]
    digest: str
    library: str | None = None

    @property
    def face_count(self) -> int:
        return sum(len(person.faces) for person in self.people)


def build(
    *,
    name: str,
    version: str,
    recognizer: str,
    dimension: int,
    people: list[PackedPerson],
    include_pictures: bool,
    library: str | None = None,
) -> bytes:
    manifest: dict[str, Any] = {
        "format": FORMAT,
        "name": name,
        "version": version,
        "recognizer": recognizer,
        "dimension": dimension,
        "pictures": include_pictures,
        "people": [],
    }
    if library:
        manifest["library"] = library
    block = bytearray()
    for person in people:
        entry: dict[str, Any] = {
            "name": person.name,
            "aliases": list(person.aliases),
            "links": list(person.links),
            "faces": [],
        }
        if person.confirmed is not None:
            entry["confirmed"] = person.confirmed
        for face in person.faces:
            if len(face.vector) != dimension:
                raise PackError(
                    "These faces use more than one model, so you can't export them in one file."
                )
            entry["faces"].append({"digest": face.digest, "quality": round(face.quality, 4)})
            block.extend(recognize.pack(face.vector))
        manifest["people"].append(entry)

    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as bundle:
        bundle.writestr(MANIFEST, json.dumps(manifest, indent=2, sort_keys=True))
        bundle.writestr(VECTORS, bytes(block))
        if include_pictures:
            for person in people:
                for face in person.faces:
                    if face.picture is not None:
                        bundle.writestr(f"{PICTURES}/{face.digest}.jpg", face.picture)
    return buffer.getvalue()


def read(raw: bytes, *, expect_recognizer: str, other_model: bool = False) -> Pack:
    try:
        bundle = zipfile.ZipFile(BytesIO(raw))
    except zipfile.BadZipFile as error:
        raise PackError(NOT_ONE) from error

    with bundle:
        unpacked = _Unpacked(bundle, most=max(_UNPACKED_FLOOR, _UNPACKED_PER_BYTE * len(raw)))
        manifest = _manifest(unpacked)
        recognizer_name = str(manifest.get("recognizer") or "")
        if recognizer_name != expect_recognizer and not other_model:
            raise PackError(
                f"This file uses the {recognizer_name or 'unknown'} model and Sift uses "
                f"{expect_recognizer}, so Sift didn't import it. Change your model, or ask for a"
                " file that uses yours."
            )

        dimension = int(manifest.get("dimension") or 0)
        if dimension <= 0:
            raise PackError(
                "Sift can't import this file because it doesn't show which model it uses."
            )

        block = unpacked.read(VECTORS)
        stride = dimension * 4
        expected = sum(len(person.get("faces") or []) for person in manifest.get("people") or [])
        if len(block) != expected * stride:
            raise PackError("This file is damaged.")

        people: list[PackedPerson] = []
        offset = 0
        held = set(bundle.namelist())
        for entry in manifest.get("people") or []:
            faces: list[PackedFace] = []
            for face in entry.get("faces") or []:
                vector = recognize.from_outside(block[offset : offset + stride])
                offset += stride
                if vector is None:
                    continue
                digest = str(face.get("digest") or "")
                member = f"{PICTURES}/{digest}.jpg"
                quality = float(face.get("quality") or 0.0)
                faces.append(
                    PackedFace(
                        digest=digest,
                        quality=quality if math.isfinite(quality) else 0.0,
                        vector=vector,
                        picture=unpacked.read(member) if member in held else None,
                    )
                )
            people.append(
                PackedPerson(
                    name=str(entry.get("name") or "").strip(),
                    aliases=tuple(str(item) for item in entry.get("aliases") or []),
                    links=tuple(str(item) for item in entry.get("links") or []),
                    faces=tuple(faces),
                    confirmed=_count(entry.get("confirmed")),
                )
            )

    return Pack(
        name=str(manifest.get("name") or "").strip() or "unnamed",
        version=str(manifest.get("version") or "1"),
        recognizer=recognizer_name,
        dimension=dimension,
        people=tuple(people),
        digest=blake3(raw).hexdigest(),
        library=_library(manifest),
    )


class _Unpacked:
    def __init__(self, bundle: zipfile.ZipFile, *, most: int) -> None:
        self._bundle = bundle
        self._left = most

    def read(self, name: str) -> bytes:
        size = self._bundle.getinfo(name).file_size
        if size > self._left:
            raise PackError(TOO_LARGE)
        self._left -= size
        return self._bundle.read(name)


def _manifest(unpacked: _Unpacked) -> dict[str, Any]:
    try:
        payload = json.loads(unpacked.read(MANIFEST))
    except (KeyError, json.JSONDecodeError) as error:
        raise PackError(NOT_ONE) from error
    if not isinstance(payload, dict):
        raise PackError(NOT_ONE)
    if int(payload.get("format") or 0) not in READABLE:
        raise PackError("This file is from a different version of Sift, so Sift can't import it.")
    return payload


def _library(manifest: dict[str, Any]) -> str | None:
    value = manifest.get("library")
    if int(manifest.get("format") or 0) < 3 or not isinstance(value, str):
        return None
    value = value.strip()
    return value if 0 < len(value) <= LIBRARY_ID_MAX else None


def _count(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value


def read_file(path: Path, *, expect_recognizer: str) -> Pack:
    return read(path.read_bytes(), expect_recognizer=expect_recognizer)
