# SPDX-License-Identifier: AGPL-3.0-or-later
"""A test that reaches past this machine is refused and fails. No test here reaches past it."""

from __future__ import annotations

import os
import socket
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from sift.testing.leaving_the_machine import (
    FOLDER,
    Door,
    LeftTheMachine,
    Record,
    leaves,
    no_model_arrives,
)

pytestmark = pytest.mark.unit

#: An address set aside for documents: nobody answers at it.
NOBODY = "203.0.113.5"


@pytest.mark.parametrize(
    ("host", "past"),
    [
        ("example.com", True),
        (b"example.com", True),
        (NOBODY, True),
        ("192.168.1.20", True),
        ("[2001:db8::1]", True),
        ("localhost", False),
        ("app.localhost", False),
        ("127.0.0.1", False),
        ("127.8.8.8", False),
        ("::1", False),
        ("fe80::1%eth0", True),
        ("0.0.0.0", False),  # noqa: S104 (a host judged, never bound)
        ("", False),
        (None, False),
    ],
)
def test_only_another_machine_is_past_this_one(host: object, past: bool) -> None:
    assert leaves(host) is past


def _lines(record: Record) -> list[list[str]]:
    if not record.path.exists():
        return []
    return [one.split("\t") for one in record.path.read_text(encoding="utf-8").splitlines()]


def test_each_way_out_is_refused_and_written_down_once_with_its_test(tmp_path: Path) -> None:
    record = Record(tmp_path / "record")
    door = Door(record)
    for _ in range(2):
        with pytest.raises(LeftTheMachine, match=r"lookup example\.com"):
            door.heard("socket.getaddrinfo", (b"example.com", 443, 0, 0, 0))
        with pytest.raises(LeftTheMachine, match="connection"):
            door.heard("socket.connect", (None, (NOBODY, 443)))
        door.heard("subprocess.Popen", ("/bin/curl", ["curl", "https://example.com/a"], None, None))
        door.heard("subprocess.Popen", (None, "tool http://example.com:80/b", None, None))

    said = _lines(record)

    assert [one[1:] for one in said] == [
        ["lookup", "example.com"],
        ["connection", f"{NOBODY}:443"],
        ["program", "curl example.com"],
        ["program", "a program example.com"],
    ]
    assert {one[0] for one in said} == {
        "src/sift/testing/tests/test_leaving_the_machine.py"
        "::test_each_way_out_is_refused_and_written_down_once_with_its_test"
    }
    assert door.ended() == [f"connection {NOBODY}:443", "lookup example.com"]
    assert door.ended() == [], "one test's reach is not the next one's"


def test_what_stays_on_the_machine_is_let_by(tmp_path: Path) -> None:
    record = Record(tmp_path / "record")
    door = Door(record)
    door.heard("socket.getaddrinfo", ("localhost", 80, 0, 0, 0))
    door.heard("socket.getaddrinfo", (NOBODY, 80, 0, 0, 0))
    door.heard("socket.connect", (None, ("127.0.0.1", 80)))
    door.heard("socket.connect", (None, "/run/a.sock"))
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as asking:
        door.heard("socket.connect", (asking, (NOBODY, 9)))
    door.heard("subprocess.Popen", ("git", ["git", b"status"], None, None))
    door.heard("subprocess.Popen", ("tool", Path("tool"), None, None))
    door.heard("open", ("a", "r", 0))

    assert _lines(record) == []
    assert door.ended() == []


#: Tests of a run of their own. Each is refused before anything is sent.
_REACHING = f'''
import contextlib, socket, sys
import pytest

def test_by_a_socket():
    with socket.socket() as one:
        one.connect(("{NOBODY}", 443))

def test_that_makes_nothing_of_the_refusal():
    with contextlib.suppress(OSError):
        socket.create_connection(("no-such-host.example", 443))

def test_by_asyncio():
    if sys.platform != "win32":
        sys.audit("socket.connect", None, ("{NOBODY}", 443))
        return
    from asyncio.windows_events import IocpProactor
    IocpProactor.connect(None, None, ("{NOBODY}", 443))

def test_at_home():
    with socket.socket() as one:
        one.settimeout(0.01)
        with pytest.raises(OSError):
            one.connect(("127.0.0.1", 1))
'''


@pytest.mark.parametrize("asked", [True, False])
def test_a_run_fails_the_tests_that_reached_out_and_no_other(tmp_path: Path, asked: bool) -> None:
    (tmp_path / "test_reaching.py").write_text(_REACHING, encoding="utf-8")
    folder = tmp_path / "record"
    # The options of the run around this one would change what it prints.
    left_out = (FOLDER, "PYTEST_ADDOPTS")
    env = {key: value for key, value in os.environ.items() if key not in left_out}
    if asked:
        env[FOLDER] = str(folder)

    ran = subprocess.run(
        [
            *(sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"),
            *("-p", "sift.testing.leaving_the_machine", "-c", os.devnull, "--rootdir", "."),
            "test_reaching.py",
        ],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )

    # The one that swallowed the refusal passed its own body, and fails at its end.
    assert "2 failed, 2 passed, 3 errors" in ran.stdout, ran.stdout + ran.stderr
    assert "lookup no-such-host.example" in ran.stdout
    assert "test_at_home" not in ran.stdout
    if not asked:
        assert not folder.exists()
        return
    [written] = folder.iterdir()
    assert written.read_text(encoding="utf-8").splitlines() == [
        f"test_reaching.py::test_by_a_socket\tconnection\t{NOBODY}:443",
        "test_reaching.py::test_that_makes_nothing_of_the_refusal\tlookup\tno-such-host.example",
        f"test_reaching.py::test_by_asyncio\tconnection\t{NOBODY}:443",
    ]


async def test_a_models_download_fails_unless_the_test_answers_it_itself(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sift.kernel.fetch import FetchFailed
    from sift.kernel.ml import accel, weights

    given: list[object] = []

    async def fetched(_url: str, _partial: Path, **options: object) -> bool:
        given.append(options["session_factory"])
        return True

    monkeypatch.setattr("sift.kernel.fetch.fetch_resumable", fetched)
    no_model_arrives(monkeypatch)
    asked = vars(weights)["fetch_resumable"]
    assert vars(accel)["fetch_resumable"] is asked
    with pytest.raises(FetchFailed):
        await asked("https://example.com/a", tmp_path / "a.part")
    own: Any = object()
    assert await asked("https://example.com/a", tmp_path, session_factory=own)
    assert given == [own]
