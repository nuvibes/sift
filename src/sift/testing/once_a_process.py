# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the first ordinary start of a test process does for every start after it.

The full collection a start makes, a sixth of an ordinary test. What each route asks for, read from
its function. And what ffmpeg and the NVIDIA tool can do, whose kept answers an install's second
start trusts too. A start that is not ordinary (`starts_empty`) does each of them itself.
"""

from __future__ import annotations

import functools
import gc
import inspect
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from types import FunctionType
from typing import Any
from weakref import WeakKeyDictionary

import fastapi.dependencies.utils
import pytest

from sift.kernel import diagnostics, hardware
from sift.kernel.config import Settings

Ordinary = Callable[[], bool]
Answers = tuple[frozenset[str], list[hardware.Card]]


@dataclass(slots=True)
class _State:
    #: Whether this process has set its start-up's objects aside from later collections.
    set_aside: bool = False


STATE = _State()

_ask = hardware._ask_the_programs
_set_aside = diagnostics.boot_set_aside
_read = fastapi.dependencies.utils.get_typed_signature


def _asked_once(ordinary: Ordinary) -> Callable[..., Any]:
    answers: dict[tuple[object, ...], Answers] = {}

    @functools.wraps(_ask)
    async def asked(
        settings: Settings, adapters: Sequence[hardware.Adapter], *, cuda: bool
    ) -> Answers:
        depends_on = hardware._kept_key(settings, cuda=cuda)
        if not ordinary() or depends_on is None:
            return await _ask(settings, adapters, cuda=cuda)
        # A test that stands in for a way of asking is answered by its own.
        ways = ("run_tool", "_ffmpeg_encoders", "_nvidia_identity")
        key = (depends_on, *(vars(hardware)[one] for one in ways))
        if key not in answers:
            answers[key] = await _ask(settings, adapters, cuda=cuda)
        encoders, cards = answers[key]
        return encoders, list(cards)

    return asked


def _set_aside_once(ordinary: Ordinary) -> Callable[[], Any]:
    @functools.wraps(_set_aside)
    @contextmanager
    def set_aside() -> Iterator[None]:
        if not ordinary():
            # Its end lets go of everything set aside, an earlier start's too.
            STATE.set_aside = False
            with _set_aside():
                yield
            return
        if not STATE.set_aside:
            gc.collect()
            gc.freeze()
            STATE.set_aside = True
        yield

    return set_aside


def _read_once() -> Callable[..., inspect.Signature]:
    signatures: WeakKeyDictionary[FunctionType, inspect.Signature] = WeakKeyDictionary()

    @functools.wraps(_read)
    def read(call: Callable[..., Any]) -> inspect.Signature:
        if not isinstance(call, FunctionType):
            return _read(call)
        known = signatures.get(call)
        if known is None:
            known = signatures[call] = _read(call)
        return known

    return read


def install(patch: pytest.MonkeyPatch, ordinary: Ordinary) -> None:
    from sift.wiring import lifespan

    patch.setattr(hardware, "_ask_the_programs", _asked_once(ordinary))
    patch.setattr(lifespan, "boot_set_aside", _set_aside_once(ordinary))
    patch.setattr(fastapi.dependencies.utils, "get_typed_signature", _read_once())
