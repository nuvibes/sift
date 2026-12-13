# SPDX-License-Identifier: AGPL-3.0-or-later
"""The client's files are served by the build's own table of kinds, so a start never reads the
machine's: one that calls a script text/plain would break the app, and reading it costs a start."""

from __future__ import annotations

import subprocess
import sys

import pytest

from sift import client

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("name", "kind"),
    [
        ("_app/immutable/entry/start.1a2b.js", "text/javascript"),
        ("_app/immutable/assets/page.1a2b.css", "text/css"),
        ("fonts/face.woff2", "font/woff2"),
        ("brand/icon.PNG", "image/png"),
        ("manifest.webmanifest", "application/manifest+json"),
        ("index.html", "text/html"),
    ],
)
def test_the_builds_own_kinds_are_named_by_the_table(name: str, kind: str) -> None:
    assert client.media_type_of(name) == kind


def test_a_kind_the_table_does_not_name_is_asked_of_the_machine_or_is_octet_stream() -> None:
    assert client.media_type_of("notes.pdf") == "application/pdf"
    assert client.media_type_of("blob.not-a-kind") == "application/octet-stream"


def test_starting_reads_no_table_of_kinds_from_the_machine() -> None:
    """Asked of a fresh process, where nothing else has looked anything up yet."""
    said = subprocess.run(
        [sys.executable, "-c", "import sift.main, mimetypes; print(mimetypes.inited)"],
        capture_output=True,
        text=True,
        check=True,
        timeout=120,
    )
    assert said.stdout.strip() == "False"
