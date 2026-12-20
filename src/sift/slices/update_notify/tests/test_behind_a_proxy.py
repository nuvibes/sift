# SPDX-License-Identifier: AGPL-3.0-or-later
"""When the proxy is what kept the release list out, the check's row says so."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import aiohttp
import pytest
from aiohttp.client_reqrep import ConnectionKey

from sift.kernel.system_proxy import ProxyTrouble
from sift.slices.update_notify.service import UNREAD, UpdateService, fetch_release

FEED = "https://releases.example/sift/latest"


class _Answer:
    def __init__(self, status: int) -> None:
        self.status = status

    async def __aenter__(self) -> _Answer:
        return self

    async def __aexit__(self, *_: object) -> None:
        return None


def _opening(answer: _Answer | Exception) -> Any:
    class _Session:
        def get(self, _url: str, **_kwargs: Any) -> _Answer:
            if isinstance(answer, Exception):
                raise answer
            return answer

    @asynccontextmanager
    async def opened() -> AsyncIterator[_Session]:
        yield _Session()

    return opened


class _NoSettings:
    async def get_app(self, key: str) -> Any:
        return ""

    async def apply(self, viewer: Any, updates: dict[str, Any]) -> None:
        return None


async def test_a_proxy_asking_for_a_sign_in_is_named() -> None:
    with pytest.raises(ProxyTrouble) as raised:
        await fetch_release(_opening(_Answer(407)), FEED)
    assert raised.value.reason == "proxy_sign_in"


async def test_a_proxy_that_does_not_answer_is_named() -> None:
    unreached = aiohttp.ClientProxyConnectionError(
        ConnectionKey("proxy", 1, False, True, None, None, None), OSError("refused")
    )
    with pytest.raises(ProxyTrouble) as raised:
        await fetch_release(_opening(unreached), FEED)
    assert raised.value.reason == "proxy_unreachable"


async def test_any_other_failure_is_still_no_answer_at_all() -> None:
    assert await fetch_release(_opening(_Answer(503)), FEED) is None
    assert await fetch_release(_opening(aiohttp.ClientConnectionError("down")), FEED) is None


async def test_the_checks_row_names_the_proxy_and_forgets_it_on_the_next_check() -> None:
    answers: list[Any] = [ProxyTrouble("proxy_refused"), None]

    async def fetch() -> None:
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer

    service = UpdateService(_NoSettings(), fetch)
    assert await service.check() == (
        f"{UNREAD}: the proxy the computer running Sift is set to use didn't let the connection through. "
        "Check the proxy settings on the computer running Sift."
    )
    assert await service.check() == f"{UNREAD}."
