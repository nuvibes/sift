# SPDX-License-Identifier: AGPL-3.0-or-later
"""The record of what a test run reaches past this machine. No test here reaches past it."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from sift.testing.leaving_the_machine import FOLDER, Record, leaves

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


def test_each_way_out_is_written_down_once_with_its_test(tmp_path: Path) -> None:
    record = Record(tmp_path / "record")
    for _ in range(2):
        record.heard("socket.getaddrinfo", ("example.com", 443, 0, 0, 0))
        record.heard("socket.connect", (None, (NOBODY, 443)))
        record.heard(
            "subprocess.Popen", ("/bin/curl", ["curl", "https://example.com/a"], None, None)
        )
        record.heard("subprocess.Popen", (None, "tool http://example.com:80/b", None, None))

    said = _lines(record)

    assert [one[1:] for one in said] == [
        ["lookup", "example.com"],
        ["connection", f"{NOBODY}:443"],
        ["program", "curl example.com"],
        ["program", "a program example.com"],
    ]
    assert {one[0] for one in said} == {
        "src/sift/testing/tests/test_leaving_the_machine.py"
        "::test_each_way_out_is_written_down_once_with_its_test"
    }


def test_what_stays_on_the_machine_is_not_written_down(tmp_path: Path) -> None:
    record = Record(tmp_path / "record")
    record.heard("socket.getaddrinfo", ("localhost", 80, 0, 0, 0))
    record.heard("socket.connect", (None, ("127.0.0.1", 80)))
    record.heard("socket.connect", (None, "/run/a.sock"))
    record.heard("subprocess.Popen", ("git", ["git", b"status"], None, None))
    record.heard("subprocess.Popen", ("tool", Path("tool"), None, None))
    record.heard("open", ("a", "r", 0))

    assert _lines(record) == []


#: Tests of a run of their own. Each way out is announced or called as a connection would, with
#: nothing behind it, so nothing is sent.
_REACHING = f'''
import socket, sys
import pytest

def test_by_a_socket():
    sys.audit("socket.connect", None, ("{NOBODY}", 443))

def test_by_asyncio():
    if sys.platform != "win32":
        sys.audit("socket.connect", None, ("{NOBODY}", 443))
        return
    from asyncio.windows_events import IocpProactor
    with pytest.raises(AttributeError):
        IocpProactor.connect(None, None, ("{NOBODY}", 443))

def test_at_home():
    with socket.socket() as one:
        one.settimeout(0.01)
        with pytest.raises(OSError):
            one.connect(("127.0.0.1", 1))
'''


@pytest.mark.parametrize("asked", [True, False])
def test_a_run_asked_to_record_names_the_tests_that_reached_out(
    tmp_path: Path, asked: bool
) -> None:
    (tmp_path / "test_reaching.py").write_text(_REACHING, encoding="utf-8")
    folder = tmp_path / "record"
    env = {key: value for key, value in os.environ.items() if key != FOLDER}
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

    assert ran.returncode == 0, ran.stdout + ran.stderr
    if not asked:
        assert not folder.exists()
        return
    [written] = folder.iterdir()
    assert written.read_text(encoding="utf-8").splitlines() == [
        f"test_reaching.py::test_by_a_socket\tconnection\t{NOBODY}:443",
        f"test_reaching.py::test_by_asyncio\tconnection\t{NOBODY}:443",
    ]
