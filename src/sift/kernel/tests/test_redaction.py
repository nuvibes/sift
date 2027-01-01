# SPDX-License-Identifier: AGPL-3.0-or-later
"""A line fit to share, and the shapes a log carries that the narrower rules once let through."""

from __future__ import annotations

import json
import sys
from pathlib import Path, PurePosixPath, PureWindowsPath

import pytest

from sift.kernel import redaction
from sift.kernel.redaction import REDACTED, redacted_line

pytestmark = pytest.mark.unit


def test_a_record_is_redacted_field_by_field_in_its_own_order() -> None:
    record = {"path": "C:\\Users\\Hollis\\a.mp4", "session": "x", "event": "opened"}

    shared = json.loads(redacted_line(json.dumps(record)))

    assert list(shared) == ["path", "session", "event"]
    assert shared == {
        "path": f"C:\\Users\\{REDACTED}\\a.mp4",
        "session": REDACTED,
        "event": "opened",
    }


def test_a_count_says_nobody_and_a_name_in_its_place_still_goes() -> None:
    record = {
        "folders": 3,
        "in_folder": True,
        "directories": None,
        "username": "kate",
        "username_id": "01J",
    }

    shared = json.loads(redacted_line(json.dumps(record)))

    assert shared == record | {"username": REDACTED}
    assert json.loads(redacted_line(json.dumps({"password": 1234}))) == {"password": REDACTED}


@pytest.mark.parametrize(
    "line", ["Traceback: /home/hollis/a.mp4", json.dumps(["/home/hollis/a.mp4"])]
)
def test_any_other_line_is_redacted_as_text(line: str) -> None:
    assert "hollis" not in redacted_line(line)
    assert "a.mp4" in redacted_line(line)


@pytest.mark.parametrize(
    ("line", "shared"),
    [
        ('File "C:\\Users\\Esme Wrenfield\\x.py"', f'File "C:\\Users\\{REDACTED}\\x.py"'),
        ("at C:\\\\Users\\\\Esme Wrenfield\\\\x.py", f"at C:\\\\Users\\\\{REDACTED}\\\\x.py"),
        ("at /Volumes/Esme Wrenfield Backup/x.mp4", f"at /Volumes/{REDACTED}/x.mp4"),
        # Ending the line or a quote, the name goes whole, and so do up to three words of prose.
        ("home C:\\Users\\Esme Wrenfield", f"home C:\\Users\\{REDACTED}"),
        ("cwd='/Volumes/Esme Wrenfield Backup'", f"cwd='/Volumes/{REDACTED}'"),
        ("/home/esme wrenfield", f"/home/{REDACTED}"),
        ("C:\\Users\\Esme ran it", f"C:\\Users\\{REDACTED}"),
        # A capital after the first word may be a surname: everything after goes.
        ("C:\\Users\\Esme Wrenfield is missing a file", f"C:\\Users\\{REDACTED}"),
        # Longer lowercase prose is not a name: the narrower rule takes the one word.
        ("C:\\Users\\esme is missing a file", f"C:\\Users\\{REDACTED} is missing a file"),
    ],
)
def test_a_name_with_spaces_goes_whole_where_a_separator_ends_it(line: str, shared: str) -> None:
    assert redacted_line(line) == shared


@pytest.mark.parametrize(
    ("line", "shared"),
    [
        ("headers={'Cookie': 'a=1; b=f00d'}", f"headers={{'Cookie': '{REDACTED}'}}"),
        ("Set-Cookie: a=1; b=f00d", f"Set-Cookie: {REDACTED}"),
        (".site\tTRUE\t/\tFALSE\t0\tsid\tf00d", f".site\tTRUE\t/\tFALSE\t0\tsid\t{REDACTED}"),
        (
            "'.site\\tTRUE\\t/\\tFALSE\\t0\\tsid\\tf00d'",
            f"'.site\\tTRUE\\t/\\tFALSE\\t0\\tsid\\t{REDACTED}'",
        ),
        ("Address = 10.0.33.7/32, fd00::7/128", f"Address = {REDACTED}"),
        # An address with no prefix is a host, which a diagnosis needs.
        ("address=203.0.113.4", "address=203.0.113.4"),
    ],
)
def test_a_cookie_and_a_tunnels_address_are_taken_out(line: str, shared: str) -> None:
    assert redacted_line(line) == shared


#: The web server's own lines, with the address of the device that opened Sift.
CLIENT_LINES = [
    ('198.51.100.23:52095 - "WebSocket /api/live/stream?since=ab%3A67" [accepted]', ":52095 - "),
    ('198.51.100.23:52095 - "WebSocket /api/live/stream" 403', ":52095 - "),
    ('INFO:     192.0.2.44:61000 - "GET /api/assets/12/thumb HTTP/1.1" 200', ":61000 - "),
    # A four-digit port reads as one more group of the address unless the port is tried first.
    ('fe80::1c2:5ff:fe3:7a1:9050 - "GET /api/health HTTP/1.1" 200', ":9050 - "),
    ('::ffff:192.0.2.44:50113 - "POST /api/login HTTP/1.1" 401', ":50113 - "),
    ('2001:db8::a17 - "GET / HTTP/1.1" 200', ' - "GET'),
]


@pytest.mark.parametrize(("line", "kept"), CLIENT_LINES)
def test_the_address_of_the_device_that_opened_sift_is_taken_out(line: str, kept: str) -> None:
    address = line.removeprefix("INFO:     ").split(" ")[0].removesuffix(kept.split(" ")[0])
    shared = redacted_line(json.dumps({"event": line, "level": "info"}))

    assert address not in shared
    assert f"{REDACTED}{kept}" in json.loads(shared)["event"]
    assert address not in redacted_line(line)


@pytest.mark.parametrize(
    "line",
    [
        "Cannot connect to host 203.0.113.9:443 ssl:default [Connect call failed]",
        "Endpoint = 198.51.100.20:51820",
        "Connect call failed ('203.0.113.45', 41873)",
        "Uvicorn running on http://0.0.0.0:5171 (Press CTRL+C to quit)",
        "fetch 203.0.113.9:443 - refused",
    ],
)
def test_a_host_sift_talks_to_is_kept(line: str) -> None:
    assert redacted_line(line) == line


def test_the_machines_name_is_taken_out_and_compiled_again_when_it_changes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from sift.kernel import redaction

    monkeypatch.setattr(redaction, "_HOSTNAME", "quillbox")
    monkeypatch.setattr(redaction, "_hostname_pattern", None)
    assert "quillbox" not in str(redaction.redact("seen on quillbox today", personal=True))
    # A test may set another name: the matcher follows it rather than the first one compiled.
    monkeypatch.setattr(redaction, "_HOSTNAME", "inkmoth")
    out = str(redaction.redact("inkmoth and quillbox", personal=True))
    assert "inkmoth" not in out and "quillbox" in out
    compiled = redaction._hostname_pattern
    assert "INKMOTH" not in str(redaction.redact("INKMOTH again", personal=True))
    assert redaction._hostname_pattern is compiled, "the same name is not compiled twice"
    assert (
        str(redaction.redact("nothing of the machine here", personal=True))
        == "nothing of the machine here"
    )


#: A log value as long as a page's error text can make it.
_LONG = 256 * 1024


@pytest.mark.parametrize("size", [32768, _LONG])
@pytest.mark.parametrize(
    "chunk",
    ["a", "Z/", "a@", "a@a.", "a.", "x" * 40 + "/", "@", "a@" + "b" * 50 + ".", "\t", "0/"],
)
def test_a_long_hostile_value_is_redacted_in_well_under_a_second(chunk: str, size: int) -> None:
    from sift.kernel.redaction import redact
    from sift.testing.linear import LINEAR_PASSES, passes_over

    # A word every secret rule waits for, then the run, then an at sign the run can reach.
    value = "token " + (chunk * (size // len(chunk) + 1))[:size] + "@!"
    assert passes_over(lambda text: redact(text, personal=True), value) < LINEAR_PASSES


@pytest.mark.parametrize(
    ("line", "shared"),
    [
        ("mail her at kate@example.com now", f"mail her at {REDACTED} now"),
        ("x@y@kate@example.com", f"x@y@{REDACTED}"),
        ("key abcdefghijklmnopqrstuvwxyz0123== end", f"key {REDACTED} end"),
        ("a/b/" + "c" * 30 + "== end", f"{REDACTED} end"),
    ],
)
def test_an_email_and_an_encoded_key_go_whole(line: str, shared: str) -> None:
    assert redacted_line(line) == shared


_WINDOWS_PUBLIC = PureWindowsPath(r"D:\Profiles\Public")


@pytest.mark.parametrize(
    ("home", "public", "line", "shared"),
    [
        # A name of two letters, on another drive, in any capitals and either separator.
        (r"D:\Profiles\jo", None, r"open D:\Profiles\jo\clip.mp4", r"open D:\Profiles\#\clip.mp4"),
        (r"D:\Profiles\jo", None, "open d:/profiles/JO/clip.mp4", "open d:/profiles/#/clip.mp4"),
        (r"D:\Profiles\jo", None, r'"D:\\Profiles\\jo\\a b"', r'"D:\\Profiles\\#\\a b"'),
        (r"D:\jo", None, r"D:\jo\x and D:\journal\x", r"D:\#\x and D:\journal\x"),
        # Another account's folder is hidden only where every account's is kept.
        (r"D:\Profiles\jo", None, r"D:\Profiles\wren\x", r"D:\Profiles\wren\x"),
        (r"D:\Profiles\jo", _WINDOWS_PUBLIC, r"D:\Profiles\wren\x", r"D:\Profiles\#\x"),
        (r"D:\Profiles\jo", _WINDOWS_PUBLIC, r"D:\Profiles\Wren Alder\x", r"D:\Profiles\#\x"),
        # A home on a share, whose host the share rule takes as well.
        (r"\\nas\homes\jo", None, r"in \\nas\homes\jo\x", r"in \\#\homes\#\x"),
    ],
)
def test_a_home_kept_elsewhere_loses_its_name(
    monkeypatch: pytest.MonkeyPatch,
    home: str,
    public: PureWindowsPath | None,
    line: str,
    shared: str,
) -> None:
    monkeypatch.setattr(
        redaction, "_MOVED_HOME", redaction._moved_home(PureWindowsPath(home), public)
    )
    monkeypatch.setattr(redaction, "_HOSTNAME", None)
    assert redaction.hide_identity(line) == shared.replace("#", REDACTED)
    path = line.removeprefix("open ").removeprefix("in ").strip('"')
    if " and " not in path:
        hidden = shared.removeprefix("open ").removeprefix("in ").strip('"').replace("#", REDACTED)
        assert redaction.hide_identity_in_path(path) == hidden


def test_a_home_kept_elsewhere_on_linux_keeps_its_capitals(monkeypatch: pytest.MonkeyPatch) -> None:
    rule = redaction._moved_home(PurePosixPath("/srv/people/jo"), None)
    monkeypatch.setattr(redaction, "_MOVED_HOME", rule)
    assert redaction.hide_identity("/srv/people/jo/a") == f"/srv/people/{REDACTED}/a"
    assert redaction.hide_identity("/mnt/srv/people/jo/a") == "/mnt/srv/people/jo/a"
    assert redaction.hide_identity("/srv/people/joan/a") == "/srv/people/joan/a"


@pytest.mark.parametrize("home", ["/root", "/", "/var/lib/sift", "/home/kate", "/app"])
def test_a_usual_home_needs_no_rule_of_its_own(home: str) -> None:
    assert redaction._moved_home(PurePosixPath(home), None) is None


def test_this_accounts_home_is_read_once_and_a_machine_without_one_has_no_rule(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(Path, "home", lambda: Path(r"D:\Profiles\jo"))
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setenv("PUBLIC", r"C:\Users\Public")
    assert redaction._own_moved_home() is not None

    def none() -> Path:
        raise RuntimeError("no home")

    monkeypatch.setattr(Path, "home", none)
    assert redaction._own_moved_home() is None
