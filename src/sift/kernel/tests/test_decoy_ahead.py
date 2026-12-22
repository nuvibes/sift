# SPDX-License-Identifier: AGPL-3.0-or-later
"""The decoy hash the first sign-in waits for is begun as the start begins, beside the library's
opening, not after the server listens."""

from __future__ import annotations

import ast
import inspect
import textwrap
import threading

import pytest

from sift.slices import auth
from sift.testing.eventually import EVENTUALLY_SECONDS, HELD_SECONDS
from sift.wiring import lifespan, sign_in

_PARAMS = auth.resolve_argon2_params(8 << 30)


def test_the_decoy_is_begun_on_a_thread_when_the_hasher_is_made(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    begun = threading.Event()
    release = threading.Event()
    made_on: list[int] = []

    def held(self: auth.Hasher) -> str:
        made_on.append(threading.get_ident())
        begun.set()
        assert release.wait(HELD_SECONDS)
        return "decoy"

    monkeypatch.setattr(auth.Hasher, "dummy_hash", held)
    hasher = sign_in.DecoyAhead(_PARAMS)
    # Nobody has asked for it yet, and it is already being made.
    assert begun.wait(EVENTUALLY_SECONDS)
    assert made_on != [threading.get_ident()]
    release.set()
    assert hasher.dummy_hash() == "decoy"
    assert hasher.dummy_hash() == "decoy"
    assert len(made_on) == 1


def test_a_decoy_that_fails_fails_whoever_waits_for_it(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(self: auth.Hasher) -> str:
        raise MemoryError("no room")

    monkeypatch.setattr(auth.Hasher, "dummy_hash", broken)
    with pytest.raises(MemoryError):
        sign_in.DecoyAhead(_PARAMS).dummy_hash()


def _calls_in_order(function: object) -> list[str]:
    tree = ast.parse(textwrap.dedent(inspect.getsource(function)))  # type: ignore[arg-type]
    calls = [node for node in ast.walk(tree) if isinstance(node, ast.Call)]
    calls.sort(key=lambda node: (node.lineno, node.col_offset))
    return [ast.unparse(node.func) for node in calls]


def test_the_start_makes_the_hasher_before_it_opens_the_library() -> None:
    calls = _calls_in_order(lifespan._ground)
    assert calls.index("hasher_for") < calls.index("build_storage")


def test_the_sign_in_is_built_with_the_hasher_made_at_the_start() -> None:
    tree = ast.parse(textwrap.dedent(inspect.getsource(lifespan._before_the_workers)))
    (call,) = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and ast.unparse(node.func) == "build_auth"
    ]
    assert [(kw.arg, ast.unparse(kw.value)) for kw in call.keywords] == [("hasher", "hasher")]
