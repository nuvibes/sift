# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import argparse
import os
import re
import sys
import zipfile
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import BinaryIO, NoReturn

from sift.kernel.redaction import redacted_line

PLACE_BUDGET = 32 * 1024 * 1024

LINE_CAP = 64 * 1024

FACTS_CAP = 64 * 1024

_LOG_NAME = re.compile(r"[\w.-]+\.log(?:\.\d+)?")


def log_files(folder: Path) -> list[Path]:
    try:
        found = [one for one in folder.iterdir() if _LOG_NAME.fullmatch(one.name) and one.is_file()]
        return sorted(found, key=lambda one: one.stat().st_mtime, reverse=True)
    except OSError:
        return []


def _lines(path: Path, keep: int) -> Iterator[str]:
    with path.open("rb") as handle:
        start = max(0, handle.seek(0, os.SEEK_END) - keep)
        handle.seek(start)
        if start:
            handle.readline()
        end = start + keep
        while handle.tell() < end:
            piece = handle.readline(LINE_CAP)
            if not piece:
                return
            tail = piece
            while len(tail) == LINE_CAP and not tail.endswith(b"\n"):
                tail = handle.readline(LINE_CAP)
            yield piece.decode("utf-8", errors="replace").rstrip("\r\n")


def write_archive(
    target: BinaryIO | Path, places: Sequence[tuple[str, Path]], facts: Path | None = None
) -> None:
    said: list[str] = []
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, folder in places:
            files = log_files(folder)
            if not files:
                said.append(f"{name}: no logs in {redacted_line(str(folder))}")
            room = PLACE_BUDGET
            for one in files:
                try:
                    size = one.stat().st_size
                    keep = min(size, room)
                    if keep:
                        with archive.open(f"{name}/{one.name}", "w", force_zip64=True) as entry:
                            for line in _lines(one, keep):
                                entry.write((redacted_line(line) + "\n").encode("utf-8"))
                except OSError:
                    said.append(f"{name}/{one.name}: unreadable")
                    continue
                room -= keep
                said.append(f"{name}/{one.name}: {size} bytes, newest {keep} kept")
        if facts is not None:
            try:
                with facts.open("rb") as handle:
                    held = handle.read(FACTS_CAP).decode("utf-8", errors="replace")
                lines = (f"{redacted_line(one)}\n" for one in held.splitlines())
                archive.writestr("facts.txt", "".join(lines))
            except OSError:
                said.append("facts.txt: unreadable")
        archive.writestr("contents.txt", "".join(f"{one}\n" for one in said))


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        self.exit(2, f"{message}\n")


def main(argv: Sequence[str] | None = None) -> int:
    parser = _Parser(prog="python -m sift.logbundle")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--app-logs", type=Path, required=True)
    parser.add_argument("--library-logs", type=Path)
    parser.add_argument("--facts", type=Path)
    asked = parser.parse_args(argv)
    places = [("app", asked.app_logs)]
    if asked.library_logs is not None:
        places.insert(0, ("library", asked.library_logs))
    part = asked.out.with_name(asked.out.name + ".part")
    try:
        write_archive(part, places, asked.facts)
        os.replace(part, asked.out)  # nosemgrep: sift-no-file-removal-outside-delete-trash
    except OSError as error:
        part.unlink(missing_ok=True)  # nosemgrep: sift-no-file-removal-outside-delete-trash
        parser.exit(
            1, f"Sift couldn't save the log's .zip file: {error.strerror or type(error).__name__}\n"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
