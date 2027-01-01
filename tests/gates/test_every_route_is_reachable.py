# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi import FastAPI

from sift.main import create_app
from tests.gates import client_source
from tests.gates.test_authz_matrix import mounted_routes

pytestmark = [pytest.mark.gate]

REPO = Path(__file__).resolve().parents[2]
CLIENT = REPO / "frontend" / "src"
NOT_CALLED_FROM_THE_CLIENT: dict[tuple[str, str], str] = {
    ("GET", "/api/assets/{asset_id}/where"): (
        "the desktop window asks it for Open in Explorer: the page names a file, never a path"
    ),
    ("POST", "/api/faces/people/{person_id}/confirm-matches"): (
        "no screen asks for a second yes over a name Sift gave; the route stays while a face's "
        "stored state still tells a confirmed name from a recognized one"
    ),
    ("POST", "/api/swap/tunnels/{tunnel_id}/probe"): "the tunnel speed probe, hosted by a script",
    ("GET", "/api/swap/tunnels/{tunnel_id}/probe"): "the tunnel speed probe, read by a script",
    (
        "DELETE",
        "/api/swap/tunnels/{tunnel_id}/probe",
    ): "the tunnel speed probe, stopped by a script",
    (
        "POST",
        "/api/swap/tunnels/{tunnel_id}/probe/send",
    ): "the tunnel speed probe, sent by a script",
    ("GET", "/health"): "a container probe and an uptime monitor, deliberately outside the API",
    ("GET", "/{path:path}"): "the client itself, and the pages of it: this is what serves them",
    ("GET", "/api/loops/{loop_id}/thumb"): (
        "a Loop's own picture on its wall. `rowStillUrl` (entity/art.ts) builds it from the wall's "
        "path, so no literal in the client spells it"
    ),
    ("GET", "/api/assets/{asset_id}/hls/master.m3u8"): (
        "the quality ladder. Reached through the address `/playback` hands out for Auto, never "
        "one the client writes"
    ),
    ("GET", "/api/assets/{asset_id}/hls/index.m3u8"): (
        "one rung of that ladder. Its address comes out of the master playlist, or out of the "
        "quality menu the server built"
    ),
    (
        "GET",
        "/api/assets/{asset_id}/hls/{segment}",
    ): "the segments behind those playlists, listed by them",
}

_PATH = re.compile(r"""(['"`])(?P<path>/[^'"`\n]*)\1""")

_PREFIXED = re.compile(r"`\$\{(?P<name>[A-Za-z_$][\w$]*)\}(?P<rest>/[^`\n]*)`")

_BINDING = re.compile(
    r"""\b(?:const|let)\s+(?P<name>[A-Za-z_$][\w$]*)\s*=\s*['"`](?P<path>/[^'"`\n]*)['"`]"""
)

_PARAM = re.compile(r"\$\{.*?\}")

_CALL = re.compile(
    r"\bapi\s*\.\s*(?P<verb>get|file|post|put|patch|del|postForFile)\b\s*(?:<.*?>\s*)?\(", re.S
)

_VERB_FIRST_CALL = re.compile(
    r"\brequest\s*(?:<.*?>\s*)?\(\s*['\"](?P<verb>[A-Za-z]+)['\"]\s*,", re.S
)

_FETCH_METHOD = re.compile(r"""\bmethod\s*:\s*['"](?P<method>[A-Za-z]+)['"]""")

_METHOD_OF_CALL = {
    "get": "GET",
    "file": "GET",
    "post": "POST",
    "put": "PUT",
    "patch": "PATCH",
    "del": "DELETE",
    "postForFile": "POST",
}


def _call_spans(source: str) -> list[tuple[int, int, str]]:
    spans: list[tuple[int, int, str]] = []
    found = [(call, _METHOD_OF_CALL[call.group("verb")]) for call in _CALL.finditer(source)]
    found += [(call, call.group("verb").upper()) for call in _VERB_FIRST_CALL.finditer(source)]
    for call, method in found:
        at, depth = call.end(), 1
        while at < len(source) and depth:
            if source[at] == "(":
                depth += 1
            elif source[at] == ")":
                depth -= 1
            at += 1
        spans.append((call.end(), at, method))
    return spans


def _methods_used_in(source: str) -> set[str]:
    used = {_METHOD_OF_CALL[call.group("verb")] for call in _CALL.finditer(source)}
    used |= {call.group("verb").upper() for call in _VERB_FIRST_CALL.finditer(source)}
    if re.search(r"\b(?:src|href)\s*=", source):
        used.add("GET")
    if re.search(r"\bfetch\s*\(", source):
        used |= {found.group("method").upper() for found in _FETCH_METHOD.finditer(source)} or {
            "GET"
        }
    if re.search(r"\b(?:WebSocket|EventSource)\b", source):
        used.add("WS")
    return used or {"GET"}


def _client_calls() -> set[tuple[str, str]]:
    found: set[tuple[str, str]] = set()
    for source_file in client_source(CLIENT, ".ts", ".svelte"):
        source = source_file.read_text(encoding="utf-8")
        spans = _call_spans(source)
        otherwise = _methods_used_in(source)
        bindings = {bind.group("name"): bind.group("path") for bind in _BINDING.finditer(source)}
        bindings.setdefault("API_PREFIX", "/api")

        written: list[tuple[int, str]] = [
            (match.start(), match.group("path")) for match in _PATH.finditer(source)
        ]
        written += [
            (match.start(), bindings[match.group("name")] + match.group("rest"))
            for match in _PREFIXED.finditer(source)
            if match.group("name") in bindings
        ]

        for at, raw in written:
            path = _PARAM.sub("*", raw).split("?")[0].rstrip("/")
            if not path:
                continue
            inside = {method for start, end, method in spans if start <= at < end}
            for method in inside or otherwise:
                if not path.startswith("/*"):
                    found.add((method, path))
                if not path.startswith("/api"):
                    found.add((method, f"/api{path}"))
    return found


def _shape(path: str) -> str:
    return re.sub(r"\{[^}]*\}", "*", path).rstrip("/")


def _reached_by(method: str, shape: str, called: set[tuple[str, str]]) -> bool:
    wanted = shape.split("/")
    for asked, candidate in called:
        if asked != method:
            continue
        parts = candidate.split("/")
        if len(parts) != len(wanted):
            continue
        if all(a == b or "*" in (a, b) for a, b in zip(wanted, parts, strict=True)):
            return True
    return False


@pytest.fixture(scope="module")
def app() -> FastAPI:
    return create_app()


def test_every_route_has_something_that_calls_it(app: FastAPI) -> None:
    called = _client_calls()
    unreachable = sorted(
        f"{method} {path}"
        for method, path in mounted_routes(app)
        if (method, path) not in NOT_CALLED_FROM_THE_CLIENT
        and not _reached_by(method, _shape(path), called)
    )

    assert not unreachable, (
        "\nThese routes exist and nothing in the browser client calls them.\n\n"
        "That is the failure this gate was written for: a feature finished, tested, merged and\n"
        "unreachable, which looks exactly like a feature that works. Either wire it up, or add it\n"
        "to NOT_CALLED_FROM_THE_CLIENT with the reason it does not need wiring.\n\n  "
        + "\n  ".join(unreachable)
        + "\n"
    )


def test_the_excuses_are_all_still_routes(app: FastAPI) -> None:
    mounted = mounted_routes(app)
    stale = sorted(
        f"{method} {path}"
        for method, path in NOT_CALLED_FROM_THE_CLIENT
        if (method, path) not in mounted
    )

    assert not stale, f"\nThese are excused and no longer exist:\n  {'\n  '.join(stale)}\n"


def test_no_excuse_is_for_a_route_the_client_now_calls() -> None:
    called = _client_calls()
    answered = sorted(
        f"{method} {path}"
        for method, path in NOT_CALLED_FROM_THE_CLIENT
        if path.startswith("/api/") and _reached_by(method, _shape(path), called)
    )

    assert not answered, (
        "\nThese are excused as having no caller, and the client now calls them.\n\n"
        "The excuse is the stale thing here, not the code: delete the entry.\n\n  "
        + "\n  ".join(answered)
        + "\n"
    )


def test_the_check_can_tell_when_a_route_is_unreachable() -> None:
    called = _client_calls()

    assert ("POST", _shape("/api/faces/packs/import")) in called, (
        "the scan cannot see a call it should: pack import is called from the Identify pane"
    )
    assert ("POST", _shape("/api/nothing/calls/this")) not in called


def test_the_check_can_tell_one_method_from_another() -> None:
    called = _client_calls()
    history = _shape("/api/search/history")

    assert ("POST", history) in called
    assert ("DELETE", history) in called
    assert ("GET", history) not in called, (
        "the scan credits a method the client does not use, so a route can pass on a sibling's call"
    )


def test_a_call_with_one_method_does_not_reach_a_route_with_another() -> None:
    called = {("DELETE", "/api/search/history")}

    assert _reached_by("DELETE", "/api/search/history", called)
    assert not _reached_by("GET", "/api/search/history", called), (
        "a read is being served by a delete of the same address"
    )


def test_a_call_is_read_to_its_own_closing_bracket() -> None:
    spans = _call_spans("api.post(build(a), '/somewhere')")

    assert len(spans) == 1
    start, end, method = spans[0]
    assert method == "POST"
    assert "'/somewhere'" in "api.post(build(a), '/somewhere')"[start:end]


def test_a_file_asked_for_is_a_read() -> None:
    source = "api.file(`/diagnosis/${id}/export`)"

    [(start, end, method)] = _call_spans(source)

    assert (method, source[start:end]) == ("GET", "`/diagnosis/${id}/export`)")


def test_the_generated_declarations_are_not_read() -> None:
    generated = CLIENT / "lib" / "api" / "schema.d.ts"
    assert generated.exists(), "the generated schema moved; the exclusion below now guards nothing"

    text = generated.read_text(encoding="utf-8")
    uncalled = [
        (method, path)
        for method, path in NOT_CALLED_FROM_THE_CLIENT
        if path.startswith("/api/") and f'"{path}"' in text
    ]
    assert uncalled, "no excused route is in the generated schema; this test guards nothing"

    called = _client_calls()

    assert not [
        f"{method} {path}" for method, path in uncalled if _reached_by(method, _shape(path), called)
    ], "the generated declarations are being read as if they were calls"
