# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import re

import pytest

from tests.gates import client_source
from tests.gates.authz.seeds import Policy
from tests.gates.test_authz_matrix import MATRIX
from tests.gates.test_every_route_is_reachable import (
    _PARAM,
    _PATH,
    CLIENT,
    _call_spans,
    _reached_by,
    _shape,
)

pytestmark = [pytest.mark.gate]

ASKED_ELSEWHERE: dict[tuple[str, str], str] = {
    ("lib/desktop/server-shell.ts", "/api/desktop/log"): "the Logs tab, an admin's, reads it",
    ("lib/library/ModelsOffer.svelte", "/api/performance/models"): (
        "it asks again about an offer that was read for an admin alone"
    ),
    ("lib/player/snapshot.ts", "/api/jobs/*/steps"): "follows a save only an admin's press makes",
    ("lib/player/snapshot.ts", "/api/jobs"): "follows a save only an admin's press makes",
    ("lib/settings-ui/Recorder.svelte", "/api/diagnosis/*/export"): (
        "its button is drawn inside `session.isAdmin`"
    ),
    ("lib/shell/toasts-benchmark.svelte.ts", "/api/performance/benchmark"): (
        "`follow` starts the reads for an admin alone"
    ),
    ("lib/shell/toasts-downloads.svelte.ts", "/api/downloads"): (
        "`follow` starts the reads for an admin alone"
    ),
    ("routes/downloads/+page.svelte", "/api/supported-sites"): (
        "the screen's layout sets it up for an admin alone"
    ),
}

_ASKS = re.compile(r"\bisAdmin\b")
_COMMENT = re.compile(r"/\*.*?\*/|<!--.*?-->|(?<![:'\"`/])//[^\n]*", re.S)
_FUNCTION = re.compile(r"(?:=>|\)(?:\s*:\s*[^;{}]+)?)\s*$")
_BLOCK = re.compile(r"\b(?:if|for|while|switch|catch)\s*(?:await\s*)?\([^{}]*\)\s*$")

_HANDED_TO = re.compile(r"\b(?P<asker>\w+)\(\s*\(\)\s*=>\s*$")

_READS = {_shape(path): case.policy for (verb, path), case in MATRIX.items() if verb == "GET"}


def _policy_of(path: str) -> Policy | None:
    if path in _READS:
        return _READS[path]
    could = {who for shape, who in _READS.items() if _reached_by("GET", shape, {("GET", path)})}
    return could.pop() if len(could) == 1 else None


def _handed_to_one_that_asks(source: str, at: int) -> bool:
    handed = _HANDED_TO.search(source, max(0, at - 200), at)
    if handed is None:
        return False
    asker = re.search(
        rf"\bfunction {handed.group('asker')}\b(?:<[^(]*>)?\(\s*(?P<read>\w+)\s*:", source
    )
    if asker is None:
        return False
    runs = re.compile(rf"\b{asker.group('read')}\(\)").search(source, asker.end())
    return runs is not None and _ASKS.search(source, asker.end(), runs.start()) is not None


def _asks_first(source: str, at: int) -> bool:
    depth = 0
    for index in range(at - 1, -1, -1):
        if source[index] == "}":
            depth += 1
        elif source[index] == "{":
            if depth:
                depth -= 1
                continue
            head = source[max(0, index - 400) : index]
            if (
                _FUNCTION.search(head)
                and not _BLOCK.search(head)
                and _ASKS.search(source, index, at)
            ):
                return True
    return False


def _unasked(source: str) -> list[str]:
    code = _COMMENT.sub(lambda said: " " * len(said.group()), source)
    if not _ASKS.search(code):
        return []
    found = []
    for start, end, method in _call_spans(code):
        written = _PATH.search(code, start, end) if method == "GET" else None
        if written is None:
            continue
        path = "/api" + _PARAM.sub("*", written.group("path")).split("?")[0].rstrip("/")
        if _policy_of(path) is not Policy.ADMIN:
            continue
        verb = code.rindex("api", 0, start)
        if not (_asks_first(code, start) or _handed_to_one_that_asks(code, verb)):
            found.append(path)
    return found


def _every_unasked() -> set[tuple[str, str]]:
    return {
        (file.relative_to(CLIENT).as_posix(), path)
        for file in client_source(CLIENT, ".ts", ".svelte")
        for path in _unasked(file.read_text(encoding="utf-8"))
    }


def test_no_shared_module_reads_an_admins_route_unasked() -> None:
    unasked = sorted(_every_unasked() - ASKED_ELSEWHERE.keys())
    assert not unasked, (
        "\nThese read a route only an admin may, from a function a guest's screen can run: each\n"
        "refusal is a security warning. Ask `session.isAdmin` first, or name what already does in\n"
        "ASKED_ELSEWHERE.\n\n  " + "\n  ".join(f"{name}: GET {path}" for name, path in unasked)
    )


def test_every_reason_is_for_a_read_still_there() -> None:
    assert not sorted(ASKED_ELSEWHERE.keys() - _every_unasked())


@pytest.mark.parametrize(
    ("asks", "found"),
    [
        ("", ["/api/library/folders/*/properties"]),
        ("/* isAdmin */ ", ["/api/library/folders/*/properties"]),
        ("if (!session.isAdmin) return; ", []),
    ],
    ids=["unasked", "only a comment", "asked"],
)
def test_the_check_reads_the_function_the_call_is_in(asks: str, found: list[str]) -> None:
    source = (
        "function menu() { return session.isAdmin; }\n"
        f"async function tally(id: string): Promise<void> {{ {asks}"
        "try { await api.get<Said>(`/library/folders/${encodeURIComponent(id)}/properties`); }"
        " catch { } }"
    )
    assert _unasked(source) == found


@pytest.mark.parametrize(
    ("body", "found"),
    [
        ("if (!session.isAdmin) return null; return await read();", []),
        ("const got = await read(); return session.isAdmin ? got : null;", ["/api/desktop"]),
        ("return await read();", ["/api/desktop"]),
    ],
    ids=["asks first", "asks after", "never asks"],
)
def test_a_read_handed_to_a_function_is_held_to_what_that_function_asks(
    body: str, found: list[str]
) -> None:
    source = (
        "const shown = session.isAdmin;\n"
        f"async function held<T>(read: () => Promise<T>): Promise<T | null> {{ {body} }}\n"
        "export function desk() { return held(() => api.get('/desktop')); }"
    )
    assert _unasked(source) == found


def test_a_route_a_guest_may_read_is_not_held() -> None:
    source = "const a = session.isAdmin;\nconst b = () => { api.get(`/library/folders/${id}`); };"
    assert _unasked(source) == []
