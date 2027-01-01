# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from types import SimpleNamespace
from typing import Any

import aiohttp
import pytest
from aiohttp.client import DEFAULT_TIMEOUT

from sift.slices.download.sources import ratelimit, sites
from sift.slices.download.sources.errors import DownloadError, NothingFound
from sift.slices.download.sources.tuning import POLICY, RunPolicy


class _NoAnswer:
    ok = False

    async def __aenter__(self) -> _NoAnswer:
        return self

    async def __aexit__(self, *_exc: object) -> None:
        return None


class _AnswersNothing:
    timeout = DEFAULT_TIMEOUT

    def get(self, *_args: object, **_kwargs: object) -> _NoAnswer:
        return _NoAnswer()


@asynccontextmanager
async def _fake_session(session: Any = None) -> AsyncIterator[Any]:
    yield session if session is not None else _AnswersNothing()


def test_the_registry_matches_hosts_and_names_sites() -> None:
    assert sites.is_site("https://pixeldrain.com/u/x")
    assert sites.is_site("https://cdn.pixeldrain.com/u/x")
    assert sites.is_site("https://fapello.su/model/1")
    assert not sites.is_site("https://example.com/x")
    record = sites.match_site("https://pixeldrain.com/u/x")
    assert record is not None and record.site == "Pixeldrain"
    assert sites.match_site("https://example.com/x") is None


async def test_resolve_site_returns_direct_media(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sites, "guarded_session", lambda **_kwargs: _fake_session())

    media = await sites.resolve_site("https://pixeldrain.com/u/abc")

    assert media.site == "Pixeldrain"
    (item,) = media.items
    assert item.backend == "direct"
    assert item.url == "https://pixeldrain.com/api/file/abc"
    assert item.referer == "https://pixeldrain.com/"


async def test_resolve_site_with_no_media_is_nothing_found(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(sites, "guarded_session", lambda **_kwargs: _fake_session())
    with pytest.raises(NothingFound):
        await sites.resolve_site("https://pixeldrain.com/x")


async def test_resolve_site_wraps_a_connection_failure_as_retryable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _Failing:
        timeout = DEFAULT_TIMEOUT

        def get(self, *_a: object, **_k: object) -> None:
            raise aiohttp.ClientError("could not connect")

    monkeypatch.setattr(sites, "guarded_session", lambda **_kwargs: _fake_session(_Failing()))
    with pytest.raises(DownloadError):
        await sites.resolve_site("https://pixeldrain.com/l/xyz")


class _Refuses429:
    timeout = DEFAULT_TIMEOUT

    def __init__(self, observe: tuple[aiohttp.TraceConfig, ...]) -> None:
        self._observe = observe

    def get(self, *_args: object, **_kwargs: object) -> Any:
        session = self

        class _Answer(_NoAnswer):
            async def __aenter__(self) -> _NoAnswer:
                params: Any = SimpleNamespace(response=SimpleNamespace(status=429))
                for trace in session._observe:
                    for hook in trace.on_request_end:
                        await hook(None, None, params)  # type: ignore[arg-type]
                return self

        return _Answer()


async def test_a_site_that_answered_429_is_held_for_the_next_download(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    held: list[tuple[str, RunPolicy]] = []

    def note(url: str, policy: RunPolicy, **_kwargs: object) -> float:
        held.append((url, policy))
        return 0.0

    def session(**kwargs: Any) -> Any:
        return _fake_session(_Refuses429(kwargs["observe"]))

    monkeypatch.setattr(sites, "guarded_session", session)
    monkeypatch.setattr(ratelimit, "note_too_many_requests", note)

    with pytest.raises(DownloadError):
        await sites.resolve_site("https://pixeldrain.com/l/xyz", policy=POLICY)

    assert held == [("https://pixeldrain.com/l/xyz", POLICY)]


def _answered(*statuses: int) -> sites.Answers:
    import asyncio
    from types import SimpleNamespace

    answers = sites.Answers()
    for status in statuses:
        params: Any = SimpleNamespace(response=SimpleNamespace(status=status))
        asyncio.run(answers._ended(None, None, params))  # type: ignore[arg-type]
    return answers


def test_turbovid_521_is_the_server_being_down_and_is_retried() -> None:
    failure = _answered(521).why_nothing("https://turbo.cr/d/abc", "TurboVid")
    assert type(failure) is DownloadError
    assert failure.code == "http-521"
    assert str(failure) == ("TurboVid answered 521: the Site is down. Try again later.")


def test_gofile_401_says_the_code_and_what_it_means() -> None:
    failure = _answered(200, 401).why_nothing("https://gofile.io/d/abc", "GoFile")
    assert failure.code == "http-401"
    assert str(failure).startswith("GoFile answered 401 Unauthorized: ")


def test_a_final_answer_from_a_site_reader_is_not_retried() -> None:
    failure = _answered(410).why_nothing("https://turbo.cr/d/abc", "TurboVid")
    assert isinstance(failure, NothingFound)
    assert failure.code == "http-410"


def test_an_address_the_reader_never_asked_about_says_so() -> None:
    failure = _answered().why_nothing("https://pmvhaven.com/playlists/abc", "PMVHaven")
    assert isinstance(failure, NothingFound)
    assert failure.code == "address-not-read"
    assert str(failure).startswith("Sift only downloads single posts and videos from PMVHaven.")


def test_every_page_answering_and_holding_nothing_keeps_the_plain_sentence() -> None:
    failure = _answered(200).why_nothing("https://gofile.io/d/abc", "GoFile")
    assert isinstance(failure, NothingFound)
    assert failure.code is None
    assert str(failure).startswith("Sift couldn't find any files to download from GoFile")


async def test_resolve_site_hands_the_session_a_listener(monkeypatch: pytest.MonkeyPatch) -> None:
    given: dict[str, Any] = {}

    def _session(**kwargs: Any) -> Any:
        given.update(kwargs)
        return _fake_session()

    monkeypatch.setattr(sites, "guarded_session", _session)
    with pytest.raises(NothingFound):
        await sites.resolve_site("https://pixeldrain.com/x")
    (trace,) = given["observe"]
    assert isinstance(trace, aiohttp.TraceConfig)


async def test_the_guarded_session_carries_a_listener_it_is_given() -> None:
    from sift.slices.download.sources.net import guarded_session

    watcher = aiohttp.TraceConfig()
    async with guarded_session(observe=(watcher,)) as session:
        configs = session.trace_configs
    assert configs[-1] is watcher
    assert len(configs) == 2
