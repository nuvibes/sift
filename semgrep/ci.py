# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fixtures for ci.yml: paired cases, a violation and the correct form."""

import json
import os
import os.path
import sys
from pathlib import Path, PurePath, PurePosixPath, PureWindowsPath
from typing import Any


def named_by_the_host(report: Path) -> list[str]:
    body = json.loads(report.read_text(encoding="utf-8"))
    at: dict[str, Any] = body["location"]
    # ruleid: sift-no-host-path-rules-on-read-text
    first = Path(at["file"]).name
    written = at.get("file")
    # ruleid: sift-no-host-path-rules-on-read-text
    second = PurePath(written).name
    # ruleid: sift-no-host-path-rules-on-read-text
    third = PurePosixPath(body["file"]).stem
    # ruleid: sift-no-host-path-rules-on-read-text
    fourth = os.path.basename(at["file"])
    # ruleid: sift-no-host-path-rules-on-read-text
    fifth = os.path.join("kept", at["file"])
    return [first, second, third, fourth, fifth]


def named_the_same_everywhere(report: Path) -> str:
    at: dict[str, Any] = json.loads(report.read_text(encoding="utf-8"))["location"]
    # ok: sift-no-host-path-rules-on-read-text
    return PureWindowsPath(at["file"]).name


def started_with(argv: list[str]) -> list[Path]:
    match argv:
        case [_, folder]:
            # ok: sift-no-host-path-rules-on-read-text
            given = Path(folder)
        case _:
            given = Path()
    # ok: sift-no-host-path-rules-on-read-text
    asked = Path(sys.argv[1])
    # ok: sift-no-host-path-rules-on-read-text
    told = Path(os.environ["RUNNER_TEMP"])
    # ok: sift-no-host-path-rules-on-read-text
    here = Path(__file__).resolve().parents[2]
    return [given, asked, told, here]
