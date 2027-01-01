# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import hashlib
import mimetypes
import os
import re
from collections.abc import Mapping
from pathlib import Path
from typing import NamedTuple

from sift.kernel.paths import PathEscape, confine
from sift.kernel.threads import on_serving_thread

# quirk: Windows' registry can name a font octet-stream and a script text/plain
_CLIENT_TYPES: Mapping[str, str] = {
    ".html": "text/html",
    ".js": "text/javascript",
    ".mjs": "text/javascript",
    ".css": "text/css",
    ".json": "application/json",
    ".webmanifest": "application/manifest+json",
    ".txt": "text/plain",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".ico": "image/vnd.microsoft.icon",
    ".woff2": "font/woff2",
    ".woff": "font/woff",
}


def media_type_of(name: str) -> str:
    known = _CLIENT_TYPES.get(Path(name).suffix.lower())
    if known is not None:
        return known
    return mimetypes.guess_type(name)[0] or "application/octet-stream"


CLIENT_DIR = Path(__file__).parent / "web"

IMMUTABLE_PREFIX = "_app/immutable/"

FOREVER = "public, max-age=31536000, immutable"

# quirk: A browser with no Cache-Control header guesses how long a file stays fresh
REVALIDATE = "no-cache"

BRAND_PREFIX = "brand/"
BRAND = "public, max-age=604800"

# quirk: A browser restoring a tab draws its kept copy of a page whatever no-cache says
PAGE = "no-store"

INDEX = CLIENT_DIR / "index.html"

_HASH = re.compile(r"'(sha(?:256|384|512)-[A-Za-z0-9+/=]+)'")


def is_built() -> bool:
    return INDEX.is_file()


class _Page(NamedTuple):
    identity: tuple[str, int, int] | None
    hashes: tuple[str, ...]
    build: str


_NOTHING = _Page(identity=None, hashes=(), build="")

_page: _Page = _NOTHING


def _identity() -> tuple[str, int, int] | None:
    try:
        stat = INDEX.stat()
    except OSError:
        return None
    return (str(INDEX), stat.st_mtime_ns, stat.st_size)


def look_again() -> _Page:
    global _page
    remembered = _page
    identity = _identity()
    if identity is None:
        _page = _NOTHING
        return _page
    if remembered.identity == identity:
        return remembered
    try:
        data = INDEX.read_bytes()
        text = data.decode("utf-8")
    except (OSError, UnicodeDecodeError):
        _page = _NOTHING
        return _page
    fresh = _Page(
        identity=identity,
        hashes=tuple(dict.fromkeys(_HASH.findall(text))),
        build=hashlib.blake2b(data, digest_size=8).hexdigest(),
    )
    _page = fresh
    return fresh


def script_hashes() -> tuple[str, ...]:
    return _page.hashes


def build_id() -> str:
    return look_again().build


def cache_control_for(path: str, asset: Path) -> str:
    if path.startswith(IMMUTABLE_PREFIX):
        return FOREVER
    if path.startswith(BRAND_PREFIX):
        return BRAND
    return PAGE if asset == INDEX or path == "index.html" else REVALIDATE


class ClientFiles(NamedTuple):
    identity: tuple[str, tuple[str, int, int] | None]
    files: Mapping[str, Path]
    built: bool


_files: ClientFiles | None = None


def _build_identity() -> tuple[str, tuple[str, int, int] | None]:
    return (str(CLIENT_DIR), _identity())


def list_files() -> ClientFiles:
    global _files
    identity = _build_identity()
    found: dict[str, Path] = {}
    if identity[1] is not None:
        root = CLIENT_DIR
        pending = [root]
        while pending:
            directory = pending.pop()
            try:
                entries = list(os.scandir(directory))
            except OSError:
                continue
            for entry in entries:
                try:
                    if entry.is_symlink() or entry.is_junction():
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        pending.append(Path(entry.path))
                        continue
                    if not entry.is_file(follow_symlinks=False):
                        continue
                    resolved = confine(root, Path(entry.path))
                except (OSError, PathEscape):
                    continue
                found[Path(entry.path).relative_to(root).as_posix()] = resolved
    listing = ClientFiles(identity=identity, files=found, built=identity[1] is not None)
    _files = listing
    return listing


def current_files() -> ClientFiles | None:
    remembered = _files
    if remembered is not None and remembered.identity == _build_identity():
        return remembered
    return None


def _files_now() -> ClientFiles:
    look_again()
    return current_files() or list_files()


async def files() -> ClientFiles:
    return await on_serving_thread(_files_now)


def asset_for(path: str, listing: ClientFiles) -> Path | None:
    if not listing.built:
        return None
    return listing.files.get(path, INDEX) if path else INDEX
