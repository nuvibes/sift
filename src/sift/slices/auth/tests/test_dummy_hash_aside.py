# SPDX-License-Identifier: AGPL-3.0-or-later
"""The no-such-user hash is made off the event loop, and a sign-in that arrives before it exists
waits for it whether the name is known or not: the first sign-in after a start is timed alike."""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Callable

import pytest

from sift.slices.auth import AuthService, Hasher
from sift.slices.auth.crypto import resolve_argon2_params
from sift.slices.auth.errors import InvalidCredentials
from sift.slices.auth.tests.conftest import PASSWORD

pytestmark = pytest.mark.integration


class _HeldHasher(Hasher):
    """A real hasher whose dummy hash is held until the test lets it go."""

    def __init__(self) -> None:
        super().__init__(resolve_argon2_params(None))
        self.release = threading.Event()
        self.made: str | None = None
        self.made_on: int | None = None
        self.verified_with: list[str] = []

    def dummy_hash(self) -> str:
        self.made_on = threading.get_ident()
        assert self.release.wait(10)
        self.made = super().dummy_hash()
        return self.made

    def verify(self, stored_hash: str, secret: str) -> bool:
        self.verified_with.append(stored_hash)
        return super().verify(stored_hash, secret)


async def test_the_dummy_hash_is_not_made_on_the_loop(
    make_service: Callable[..., AuthService],
) -> None:
    held = _HeldHasher()
    make_service(service_hasher=held)
    held.release.set()
    for _ in range(200):
        if held.made is not None:
            break
        await asyncio.sleep(0.01)
    assert held.made is not None
    assert held.made_on != threading.get_ident()


async def test_a_sign_in_waits_for_the_dummy_hash_known_name_or_not(
    make_service: Callable[..., AuthService],
) -> None:
    held = _HeldHasher()
    # Built while the dummy hash is held: building never waits for it.
    service = make_service(service_hasher=held)
    await service.create_first_admin("kate", PASSWORD)

    unknown = asyncio.create_task(service.login("nobody", PASSWORD))
    known = asyncio.create_task(service.login("kate", PASSWORD))
    await asyncio.sleep(0.3)
    assert not unknown.done()
    assert not known.done()
    assert held.verified_with == []

    held.release.set()
    with pytest.raises(InvalidCredentials):
        await unknown
    signed_in = await known
    assert signed_in.username == "kate"
    # The unknown name was judged against the dummy, never skipped.
    assert held.made is not None
    assert held.made in held.verified_with
    assert len(held.verified_with) == 2
