# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from dataclasses import fields, is_dataclass, replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import aiohttp
import pytest

from sift.slices.download.sources import fetcher, policy
from sift.slices.download.sources.argv import CONCERNS, Concern
from sift.slices.download.sources.errors import FetchFailed, NoAnswer, NothingFound
from sift.slices.download.sources.ratelimit import AROUND_THE_TOOL, HostRateLimiter
from sift.slices.download.sources.tuning import POLICY, Filters, Pacing, RunPolicy
from sift.slices.download.url_guard import MAX_REDIRECT_HOPS, UrlRejected


@pytest.fixture(autouse=True)
def _stub_check_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(fetcher, "check_url", lambda _url, **_k: None)


class _Content:
    def __init__(self, chunks: list[bytes], raise_exc: Exception | None = None) -> None:
        self._chunks = chunks
        self._raise_exc = raise_exc

    async def iter_chunked(self, _size: int) -> AsyncIterator[bytes]:
        for chunk in self._chunks:
            yield chunk
        if self._raise_exc is not None:
            raise self._raise_exc


class _Response:
    def __init__(
        self,
        *,
        chunks: list[bytes],
        headers: dict[str, str] | None = None,
        status: int = 200,
        status_exc: Exception | None = None,
        stream_exc: Exception | None = None,
    ) -> None:
        self.headers = headers or {}
        self.status = status
        self._status_exc = status_exc
        self.content = _Content(chunks, stream_exc)

    def raise_for_status(self) -> None:
        if self._status_exc is not None:
            raise self._status_exc

    async def __aenter__(self) -> _Response:
        return self

    async def __aexit__(self, *_exc: object) -> None:
        return None


class _Session:
    def __init__(self, response: _Response) -> None:
        self._response = response
        self.calls: list[tuple[str, dict[str, str]]] = []

    def get(
        self, url: str, *, headers: dict[str, str], timeout: object, allow_redirects: bool = True
    ) -> _Response:
        self.calls.append((url, headers))
        return self._response


class _SeqSession:
    def __init__(self, responses: list[_Response]) -> None:
        self._responses = responses
        self.calls: list[tuple[str, dict[str, str]]] = []

    def get(
        self, url: str, *, headers: dict[str, str], timeout: object, allow_redirects: bool = True
    ) -> _Response:
        self.calls.append((url, headers))
        if len(self._responses) > 1:
            return self._responses.pop(0)
        return self._responses[0]


def _as_session(fake: _Session | _SeqSession) -> aiohttp.ClientSession:
    return cast("aiohttp.ClientSession", fake)


def _fake(**kw: object) -> _Session:
    return _Session(_Response(**kw))  # type: ignore[arg-type]


async def test_a_successful_fetch_writes_the_bytes_and_reports_the_count(tmp_path: Path) -> None:
    session = _fake(chunks=[b"aaa", b"bbbb"])
    dest = tmp_path / "clip.mp4"

    final, written = await fetcher.fetch_to_file(
        _as_session(session), url="https://cdn.example/clip.mp4", dest=dest
    )

    assert final == dest
    assert written == 7
    assert dest.read_bytes() == b"aaabbbb"


async def test_a_paused_download_asks_for_the_rest_and_appends_it(tmp_path: Path) -> None:
    session = _Session(_Response(chunks=[b"ccc"], status=206))
    dest = tmp_path / "clip.mp4"
    dest.write_bytes(b"aabb")

    final, on_disk = await fetcher.fetch_to_file(
        _as_session(session), url="https://cdn.example/clip.mp4", dest=dest, resume_from=4
    )

    assert session.calls[0][1]["Range"] == "bytes=4-"
    assert final == dest
    assert dest.read_bytes() == b"aabbccc"
    assert on_disk == 7


async def test_a_site_that_ignores_the_range_is_written_from_the_start(tmp_path: Path) -> None:
    session = _Session(_Response(chunks=[b"whole"], status=200))
    dest = tmp_path / "clip.mp4"
    dest.write_bytes(b"aabb")

    _final, on_disk = await fetcher.fetch_to_file(
        _as_session(session), url="https://cdn.example/clip.mp4", dest=dest, resume_from=4
    )

    assert dest.read_bytes() == b"whole"
    assert on_disk == 5


async def test_a_site_saying_there_is_nothing_past_that_point_leaves_the_file_alone(
    tmp_path: Path,
) -> None:
    session = _Session(_Response(chunks=[], status=416, status_exc=FetchFailed("refused")))
    dest = tmp_path / "clip.mp4"
    dest.write_bytes(b"aabb")

    final, on_disk = await fetcher.fetch_to_file(
        _as_session(session), url="https://cdn.example/clip.mp4", dest=dest, resume_from=4
    )

    assert (final, on_disk) == (dest, 4)
    assert dest.read_bytes() == b"aabb"


async def test_an_ordinary_fetch_asks_for_no_range_at_all(tmp_path: Path) -> None:
    session = _fake(chunks=[b"aaa"])

    await fetcher.fetch_to_file(
        _as_session(session), url="https://cdn.example/clip.mp4", dest=tmp_path / "clip.mp4"
    )

    assert "Range" not in session.calls[0][1]


async def test_an_extensionless_dest_gets_its_extension_from_the_content_type(
    tmp_path: Path,
) -> None:
    session = _fake(chunks=[b"data"], headers={"Content-Type": "image/jpeg; charset=binary"})
    dest = tmp_path / "0"

    final, _ = await fetcher.fetch_to_file(
        _as_session(session), url="https://pixeldrain.com/api/file/x", dest=dest
    )

    assert final == tmp_path / "0.jpg"
    assert final.read_bytes() == b"data"


async def test_an_extensionless_dest_with_no_content_type_stays_bare(tmp_path: Path) -> None:
    session = _fake(chunks=[b"data"])
    dest = tmp_path / "0"

    final, _ = await fetcher.fetch_to_file(
        _as_session(session), url="https://cdn.example/x", dest=dest
    )

    assert final == dest


async def test_an_unknown_content_type_leaves_the_name_alone(tmp_path: Path) -> None:
    session = _fake(chunks=[b"data"], headers={"Content-Type": "application/octet-stream"})
    dest = tmp_path / "0"

    final, _ = await fetcher.fetch_to_file(
        _as_session(session), url="https://cdn.example/x", dest=dest
    )

    assert final == dest


async def test_a_crawling_transfer_is_abandoned_after_the_grace(tmp_path: Path) -> None:
    # quirk: asyncio's scheduler reads time.monotonic too, so a fake clock patched over it is used up by the event loop
    values = iter([0.0, 31.0])
    session = _fake(chunks=[b"tiny", b"more"])
    dest = tmp_path / "slow.mp4"

    with pytest.raises(NoAnswer):
        await fetcher.fetch_to_file(
            _as_session(session),
            url="https://cdn/x",
            dest=dest,
            clock=lambda: next(values, 62.0),
            policy=_policy(retries=0),
        )
    assert not dest.exists()


class _Silent:
    async def __aenter__(self) -> _Response:
        raise aiohttp.ConnectionTimeoutError("connect timed out")

    async def __aexit__(self, *_exc: object) -> None:
        return None


class _BadCertificate:
    async def __aenter__(self) -> _Response:
        key = SimpleNamespace(host="cdn.example", port=443, ssl=True)
        raise aiohttp.ClientSSLError(cast("Any", key), OSError(1, "certificate verify failed"))

    async def __aexit__(self, *_exc: object) -> None:
        return None


class _Refused:
    async def __aenter__(self) -> _Response:
        raise aiohttp.ClientConnectionError("refused")

    async def __aexit__(self, *_exc: object) -> None:
        return None


async def test_a_site_that_never_answers_costs_one_wait_whatever_the_retry_count(
    tmp_path: Path,
) -> None:
    session = _SeqSession([_Silent()])  # type: ignore[list-item]
    dest = tmp_path / "a.mp4"
    with pytest.raises(NoAnswer) as caught:
        await fetcher.fetch_to_file(
            _as_session(session),
            url="https://cdn.example/a.mp4",
            dest=dest,
            policy=_policy(retries=3),
        )
    assert len(session.calls) == 1
    assert caught.value.code == "no-answer"
    assert not dest.exists()


async def test_a_stall_after_the_site_answered_is_asked_once_more_and_resumes(
    tmp_path: Path,
) -> None:
    stalled = _Response(chunks=[b"aaa"], stream_exc=aiohttp.SocketTimeoutError("read timed out"))
    rest = _Response(chunks=[b"bbb"], status=206)
    session = _SeqSession([stalled, rest])
    dest = tmp_path / "a.mp4"

    _final, on_disk = await fetcher.fetch_to_file(
        _as_session(session), url="https://cdn.example/a.mp4", dest=dest, policy=_policy(retries=3)
    )

    assert dest.read_bytes() == b"aaabbb"
    assert on_disk == 6
    assert session.calls[1][1]["Range"] == "bytes=3-"


async def test_a_stall_is_asked_again_only_once_however_high_the_retry_count(
    tmp_path: Path,
) -> None:
    def stalling() -> _Response:
        return _Response(chunks=[b"a"], stream_exc=aiohttp.SocketTimeoutError("read timed out"))

    session = _SeqSession([stalling(), stalling(), stalling(), _Response(chunks=[b"ok"])])
    with pytest.raises(NoAnswer):
        await fetcher.fetch_to_file(
            _as_session(session),
            url="https://cdn.example/a.mp4",
            dest=tmp_path / "a.mp4",
            policy=_policy(retries=5),
        )
    assert len(session.calls) == 2


async def test_a_refused_connection_is_asked_again_immediately_up_to_the_retry_count(
    tmp_path: Path,
) -> None:
    waits: list[float] = []

    async def sleep(seconds: float) -> None:
        waits.append(seconds)

    session = _SeqSession([_Refused(), _Refused(), _Response(chunks=[b"ok"])])  # type: ignore[list-item]
    _final, written = await fetcher.fetch_to_file(
        _as_session(session),
        url="https://cdn.example/a.mp4",
        dest=tmp_path / "a.mp4",
        policy=_policy(retries=3),
        sleep=sleep,
    )
    assert written == 2
    assert len(session.calls) == 3
    assert waits == []


async def test_a_bad_certificate_is_not_asked_again_whatever_the_retry_count(
    tmp_path: Path,
) -> None:
    session = _SeqSession([_BadCertificate(), _Response(chunks=[b"ok"])])  # type: ignore[list-item]
    dest = tmp_path / "a.mp4"
    with pytest.raises(FetchFailed):
        await fetcher.fetch_to_file(
            _as_session(session),
            url="https://cdn.example/a.mp4",
            dest=dest,
            policy=_policy(retries=3),
        )
    assert len(session.calls) == 1
    assert not dest.exists()


async def test_a_healthy_transfer_past_the_grace_is_not_abandoned(tmp_path: Path) -> None:
    values = iter([0.0, 31.0, 32.0])
    session = _fake(chunks=[b"a" * 2_000_000, b"b" * 16])
    dest = tmp_path / "big-but-live.mp4"

    _final, written = await fetcher.fetch_to_file(
        _as_session(session), url="https://cdn/x", dest=dest, clock=lambda: next(values, 33.0)
    )
    assert written == 2_000_016


async def test_an_http_error_becomes_a_fetch_failure(tmp_path: Path) -> None:
    session = _fake(chunks=[], status_exc=aiohttp.ClientError("404 not found"))
    dest = tmp_path / "gone.mp4"

    with pytest.raises(FetchFailed, match="Try again in a few minutes"):
        await fetcher.fetch_to_file(_as_session(session), url="https://cdn/x", dest=dest)
    assert not dest.exists()


def _answered(status: int) -> aiohttp.ClientResponseError:
    from multidict import CIMultiDict, CIMultiDictProxy
    from yarl import URL

    where = URL("https://gofile.io/x")
    asked = aiohttp.RequestInfo(where, "GET", CIMultiDictProxy(CIMultiDict()), where)
    return aiohttp.ClientResponseError(asked, (), status=status)


async def test_a_file_the_host_says_is_gone_is_final_and_says_the_code(tmp_path: Path) -> None:
    session = _fake(chunks=[], status_exc=_answered(404))
    with pytest.raises(NothingFound) as caught:
        await fetcher.fetch_to_file(
            _as_session(session), url="https://gofile.io/x", dest=tmp_path / "a.mp4"
        )
    assert caught.value.code == "http-404"
    assert str(caught.value).startswith("GoFile answered 404 Not Found: ")


async def test_a_host_that_is_struggling_is_retried_and_says_the_code(tmp_path: Path) -> None:
    session = _fake(chunks=[], status_exc=_answered(503))
    with pytest.raises(FetchFailed) as caught:
        await fetcher.fetch_to_file(
            _as_session(session), url="https://gofile.io/x", dest=tmp_path / "a.mp4"
        )
    assert not isinstance(caught.value, NothingFound)
    assert caught.value.code == "http-503"
    assert "Try again later" in str(caught.value)


async def test_a_dropped_connection_mid_stream_is_a_fetch_failure(tmp_path: Path) -> None:
    session = _fake(chunks=[b"partial"], stream_exc=aiohttp.ClientPayloadError("reset"))
    dest = tmp_path / "trunc.mp4"

    with pytest.raises(FetchFailed):
        await fetcher.fetch_to_file(_as_session(session), url="https://cdn/x", dest=dest)
    assert not dest.exists()


async def test_the_request_carries_referer_accept_and_cookie_only_when_given(
    tmp_path: Path,
) -> None:
    session = _fake(chunks=[b"x"])
    await fetcher.fetch_to_file(
        _as_session(session),
        url="https://cdn/x",
        dest=tmp_path / "a.mp4",
        referer="https://site/",
        accept="video/mp4",
        cookie="accountToken=abc",
    )
    _url, headers = session.calls[-1]
    assert headers == {
        "Referer": "https://site/",
        "Accept": "video/mp4",
        "Cookie": "accountToken=abc",
    }

    bare = _fake(chunks=[b"x"])
    await fetcher.fetch_to_file(_as_session(bare), url="https://cdn/x", dest=tmp_path / "b.mp4")
    assert bare.calls[-1][1] == {}


async def test_a_redirect_is_followed_by_hand_to_its_target(tmp_path: Path) -> None:
    redirect = _Response(
        chunks=[], status=302, headers={"Location": "https://cdn.example/final.mp4"}
    )
    final = _Response(chunks=[b"body"])
    session = _SeqSession([redirect, final])
    dest = tmp_path / "clip.mp4"

    out, written = await fetcher.fetch_to_file(
        _as_session(session), url="https://cdn.example/start", dest=dest
    )

    assert written == 4
    assert out.read_bytes() == b"body"
    assert session.calls[0][0] == "https://cdn.example/start"
    assert session.calls[1][0] == "https://cdn.example/final.mp4"


async def test_a_relative_redirect_location_is_resolved_against_the_current_url(
    tmp_path: Path,
) -> None:
    redirect = _Response(chunks=[], status=301, headers={"Location": "/moved.mp4"})
    session = _SeqSession([redirect, _Response(chunks=[b"x"])])

    await fetcher.fetch_to_file(
        _as_session(session), url="https://cdn.example/a/b", dest=tmp_path / "c.mp4"
    )

    assert session.calls[1][0] == "https://cdn.example/moved.mp4"


async def test_a_redirect_without_a_location_is_a_fetch_failure(tmp_path: Path) -> None:
    session = _SeqSession([_Response(chunks=[], status=302)])
    with pytest.raises(FetchFailed):
        await fetcher.fetch_to_file(
            _as_session(session), url="https://cdn/x", dest=tmp_path / "a.mp4"
        )


async def test_a_redirect_chain_past_the_cap_is_a_fetch_failure(tmp_path: Path) -> None:
    always = _Response(chunks=[], status=302, headers={"Location": "https://cdn/next"})
    session = _SeqSession([always])
    with pytest.raises(FetchFailed):
        await fetcher.fetch_to_file(
            _as_session(session), url="https://cdn/x", dest=tmp_path / "a.mp4"
        )
    assert len(session.calls) == MAX_REDIRECT_HOPS + 1


async def test_a_blocked_initial_address_is_refused_before_any_socket_opens(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    session = _fake(chunks=[b"x"])

    def _reject(_url: str, **_k: object) -> None:
        raise UrlRejected("private", reason="private_address")

    monkeypatch.setattr(fetcher, "check_url", _reject)

    with pytest.raises(UrlRejected):
        await fetcher.fetch_to_file(
            _as_session(session), url="http://169.254.169.254/", dest=tmp_path / "a.mp4"
        )
    assert session.calls == []


async def test_a_redirect_target_is_revalidated_and_can_be_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    redirect = _Response(chunks=[], status=302, headers={"Location": "http://169.254.169.254/meta"})
    session = _SeqSession([redirect, _Response(chunks=[b"never"])])
    seen: list[str] = []

    def _guard(url: str, **_k: object) -> None:
        seen.append(url)
        if "169.254" in url:
            raise UrlRejected("private", reason="private_address")

    monkeypatch.setattr(fetcher, "check_url", _guard)

    with pytest.raises(UrlRejected):
        await fetcher.fetch_to_file(
            _as_session(session), url="https://cdn/start", dest=tmp_path / "a.mp4"
        )
    assert seen == ["https://cdn/start", "http://169.254.169.254/meta"]


class _Time:
    def __init__(self) -> None:
        self.now = 0.0
        self.slept = 0.0

    def clock(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.now += seconds
        self.slept += seconds


def _policy(
    *,
    retries: int = 0,
    timeout: float = 30.0,
    backoff: float = 60.0,
    rate: int | None = None,
    at_least: int | None = None,
    at_most: int | None = None,
) -> RunPolicy:
    return RunPolicy(
        pacing=Pacing(
            seconds_between_requests=0.0,
            retries=retries,
            timeout_seconds=timeout,
            wait_after_too_many_requests=backoff,
            bytes_per_second=rate,
        ),
        filters=Filters(at_least_bytes=at_least, at_most_bytes=at_most),
    )


class _CountedContent(_Content):
    def __init__(self, chunks: list[bytes], raise_exc: Exception | None = None) -> None:
        super().__init__(chunks, raise_exc)
        self.read = 0

    async def iter_chunked(self, _size: int) -> AsyncIterator[bytes]:
        for chunk in self._chunks:
            self.read += 1
            yield chunk
        if self._raise_exc is not None:
            raise self._raise_exc


def _counted(chunks: list[bytes], **kw: object) -> tuple[_Response, _CountedContent]:
    response = _Response(chunks=[], **kw)  # type: ignore[arg-type]
    content = _CountedContent(chunks, cast("Exception | None", kw.get("stream_exc")))
    response.content = content
    return response, content


class _TimedSession(_SeqSession):
    def __init__(self, responses: list[_Response]) -> None:
        super().__init__(responses)
        self.timeouts: list[object] = []

    def get(
        self, url: str, *, headers: dict[str, str], timeout: object, allow_redirects: bool = True
    ) -> _Response:
        self.timeouts.append(timeout)
        return super().get(url, headers=headers, timeout=timeout, allow_redirects=allow_redirects)


def _answered_with(
    status: int, headers: dict[str, str] | None = None
) -> aiohttp.ClientResponseError:
    from multidict import CIMultiDict, CIMultiDictProxy
    from yarl import URL

    where = URL("https://cdn.example/x")
    asked = aiohttp.RequestInfo(where, "GET", CIMultiDictProxy(CIMultiDict()), where)
    return aiohttp.ClientResponseError(
        asked, (), status=status, headers=CIMultiDictProxy(CIMultiDict(headers or {}))
    )


_KIB = 1024
_MIB = 1024 * 1024


async def test_a_speed_limit_holds_a_two_megabyte_file_to_about_ten_seconds(
    tmp_path: Path,
) -> None:
    time_ = _Time()
    session = _SeqSession([_Response(chunks=[b"x" * (64 * _KIB)] * 32)])

    _final, written = await fetcher.fetch_to_file(
        _as_session(session),
        url="https://cdn.example/big.mp4",
        dest=tmp_path / "big.mp4",
        policy=_policy(rate=200 * _KIB),
        clock=time_.clock,
        sleep=time_.sleep,
    )

    assert written == 2 * _MIB
    assert 9.0 <= time_.now <= 10.5


async def test_with_no_speed_limit_the_read_loop_never_waits(tmp_path: Path) -> None:
    time_ = _Time()
    session = _SeqSession([_Response(chunks=[b"x" * (64 * _KIB)] * 32)])

    await fetcher.fetch_to_file(
        _as_session(session),
        url="https://cdn.example/big.mp4",
        dest=tmp_path / "big.mp4",
        policy=_policy(rate=None),
        clock=time_.clock,
        sleep=time_.sleep,
    )

    assert time_.slept == 0.0


async def test_a_speed_limit_below_the_crawl_floor_is_not_abandoned_as_a_crawl(
    tmp_path: Path,
) -> None:
    time_ = _Time()
    session = _SeqSession([_Response(chunks=[b"x" * (16 * _KIB)] * 64)])

    _final, written = await fetcher.fetch_to_file(
        _as_session(session),
        url="https://cdn.example/slow.mp4",
        dest=tmp_path / "slow.mp4",
        policy=_policy(rate=20 * _KIB),
        clock=time_.clock,
        sleep=time_.sleep,
    )

    assert written == _MIB
    assert time_.now > 30.0


async def test_a_declared_size_above_the_ceiling_is_refused_before_a_byte_is_written(
    tmp_path: Path,
) -> None:
    response, content = _counted([b"x"], headers={"Content-Length": "50000000"})
    dest = tmp_path / "huge.mp4"

    with pytest.raises(fetcher.Skipped) as caught:
        await fetcher.fetch_to_file(
            _as_session(_SeqSession([response])),
            url="https://cdn.example/huge.mp4",
            dest=dest,
            policy=_policy(at_most=10_000_000),
        )

    assert str(caught.value) == (
        "Sift skipped this file because it's 50 MB, which is larger than your "
        "maximum file size of 10 MB."
    )
    assert isinstance(caught.value, NothingFound)
    assert content.read == 0
    assert not dest.exists()


async def test_a_stream_that_states_no_size_is_cut_off_once_it_passes_the_ceiling(
    tmp_path: Path,
) -> None:
    response, content = _counted([b"x" * 500_001] * 10)
    dest = tmp_path / "unsized.mp4"

    with pytest.raises(fetcher.Skipped) as caught:
        await fetcher.fetch_to_file(
            _as_session(_SeqSession([response])),
            url="https://cdn.example/unsized.mp4",
            dest=dest,
            policy=_policy(at_most=1_000_000),
        )

    assert str(caught.value) == (
        "Sift stopped this download at 1.0 MB, because your maximum file size is 1.0 MB."
    )
    assert content.read == 2
    assert not dest.exists()


async def test_a_declared_size_below_the_floor_is_refused(tmp_path: Path) -> None:
    response, content = _counted([b"x" * 10], headers={"Content-Length": "10"})
    dest = tmp_path / "thumb.jpg"

    with pytest.raises(fetcher.Skipped) as caught:
        await fetcher.fetch_to_file(
            _as_session(_SeqSession([response])),
            url="https://cdn.example/thumb.jpg",
            dest=dest,
            policy=_policy(at_least=1_000_000),
        )

    assert str(caught.value) == (
        "Sift skipped this file because it's 10 B, which is smaller than your "
        "minimum file size of 1.0 MB."
    )
    assert content.read == 0
    assert not dest.exists()


async def test_a_file_that_states_no_size_and_arrives_below_the_floor_is_not_kept(
    tmp_path: Path,
) -> None:
    dest = tmp_path / "thumb.jpg"
    with pytest.raises(fetcher.Skipped):
        await fetcher.fetch_to_file(
            _as_session(_SeqSession([_Response(chunks=[b"x" * 10])])),
            url="https://cdn.example/thumb.jpg",
            dest=dest,
            policy=_policy(at_least=_MIB),
        )
    assert not dest.exists()


async def test_a_file_inside_both_bounds_is_kept(tmp_path: Path) -> None:
    session = _SeqSession([_Response(chunks=[b"x" * 500], headers={"Content-Length": "500"})])
    _final, written = await fetcher.fetch_to_file(
        _as_session(session),
        url="https://cdn.example/fine.mp4",
        dest=tmp_path / "fine.mp4",
        policy=_policy(at_least=100, at_most=1000),
    )
    assert written == 500


async def test_the_connection_timeout_setting_is_the_budget_to_connect_and_between_reads(
    tmp_path: Path,
) -> None:
    session = _TimedSession([_Response(chunks=[b"x"])])

    await fetcher.fetch_to_file(
        _as_session(session),
        url="https://cdn.example/a.mp4",
        dest=tmp_path / "a.mp4",
        policy=_policy(timeout=7.0),
    )

    (budget,) = session.timeouts
    assert isinstance(budget, aiohttp.ClientTimeout)
    assert (budget.total, budget.sock_connect, budget.sock_read) == (None, 7.0, 7.0)


async def test_a_server_error_is_asked_again_up_to_the_retry_count(tmp_path: Path) -> None:
    def trouble() -> _Response:
        return _Response(chunks=[], status_exc=_answered_with(503))

    recovered = _SeqSession([trouble(), trouble(), _Response(chunks=[b"ok"])])
    _final, written = await fetcher.fetch_to_file(
        _as_session(recovered),
        url="https://cdn.example/a.mp4",
        dest=tmp_path / "a.mp4",
        policy=_policy(retries=2),
    )
    assert written == 2
    assert len(recovered.calls) == 3

    one_short = _SeqSession([trouble(), trouble(), _Response(chunks=[b"ok"])])
    with pytest.raises(FetchFailed) as caught:
        await fetcher.fetch_to_file(
            _as_session(one_short),
            url="https://cdn.example/b.mp4",
            dest=tmp_path / "b.mp4",
            policy=_policy(retries=1),
        )
    assert caught.value.code == "http-503"
    assert len(one_short.calls) == 2


async def test_zero_retries_asks_once(tmp_path: Path) -> None:
    session = _SeqSession([_Response(chunks=[], status_exc=_answered_with(503))])
    with pytest.raises(FetchFailed):
        await fetcher.fetch_to_file(
            _as_session(session),
            url="https://cdn.example/a.mp4",
            dest=tmp_path / "a.mp4",
            policy=_policy(retries=0),
        )
    assert len(session.calls) == 1


async def test_a_final_answer_is_not_asked_again_whatever_the_retry_count(tmp_path: Path) -> None:
    session = _SeqSession([_Response(chunks=[], status_exc=_answered_with(404))])
    with pytest.raises(NothingFound):
        await fetcher.fetch_to_file(
            _as_session(session),
            url="https://cdn.example/a.mp4",
            dest=tmp_path / "a.mp4",
            policy=_policy(retries=5),
        )
    assert len(session.calls) == 1


async def test_a_connection_that_breaks_mid_file_resumes_from_the_bytes_on_disk(
    tmp_path: Path,
) -> None:
    broken = _Response(chunks=[b"aaa"], stream_exc=aiohttp.ClientPayloadError("reset"))
    rest = _Response(chunks=[b"bbb"], status=206)
    session = _SeqSession([broken, rest])
    dest = tmp_path / "a.mp4"

    _final, on_disk = await fetcher.fetch_to_file(
        _as_session(session),
        url="https://cdn.example/a.mp4",
        dest=dest,
        policy=_policy(retries=1),
    )

    assert dest.read_bytes() == b"aaabbb"
    assert on_disk == 6
    assert "Range" not in session.calls[0][1]
    assert session.calls[1][1]["Range"] == "bytes=3-"


async def test_a_rate_limit_holds_the_host_for_the_setting_before_asking_again(
    tmp_path: Path,
) -> None:
    time_ = _Time()
    limiter = HostRateLimiter(clock=time_.clock, sleep=time_.sleep)
    session = _SeqSession(
        [_Response(chunks=[], status_exc=_answered_with(429)), _Response(chunks=[b"ok"])]
    )

    await fetcher.fetch_to_file(
        _as_session(session),
        url="https://cdn.example/a.mp4",
        dest=tmp_path / "a.mp4",
        policy=_policy(retries=1, backoff=45.0),
        limiter=limiter,
    )

    assert time_.slept == 45.0
    assert len(session.calls) == 2


async def test_a_longer_retry_after_from_the_site_wins_over_the_setting(tmp_path: Path) -> None:
    time_ = _Time()
    limiter = HostRateLimiter(clock=time_.clock, sleep=time_.sleep)
    limited = _answered_with(429, {"Retry-After": "120"})
    session = _SeqSession([_Response(chunks=[], status_exc=limited), _Response(chunks=[b"ok"])])

    await fetcher.fetch_to_file(
        _as_session(session),
        url="https://cdn.example/a.mp4",
        dest=tmp_path / "a.mp4",
        policy=_policy(retries=1, backoff=45.0),
        limiter=limiter,
    )

    assert time_.slept == 120.0


async def test_a_rate_limit_with_no_retries_left_still_holds_the_host_for_the_next_download(
    tmp_path: Path,
) -> None:
    time_ = _Time()
    limiter = HostRateLimiter(clock=time_.clock, sleep=time_.sleep)
    session = _SeqSession([_Response(chunks=[], status_exc=_answered_with(429))])

    with pytest.raises(FetchFailed) as caught:
        await fetcher.fetch_to_file(
            _as_session(session),
            url="https://cdn.example/a.mp4",
            dest=tmp_path / "a.mp4",
            policy=_policy(retries=0, backoff=45.0),
            limiter=limiter,
        )
    assert caught.value.code == "http-429"

    await limiter.acquire("cdn.example")
    assert time_.slept == 45.0


async def test_a_downloads_session_is_paced_and_timed_by_its_policy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from sift.slices.download.sources import net, ratelimit

    made: list[float] = []
    original = ratelimit.Pacer.for_policy

    def capture(policy: RunPolicy) -> ratelimit.Pacer:
        made.append(policy.pacing.seconds_between_requests)
        return original(policy)

    monkeypatch.setattr(ratelimit.Pacer, "for_policy", staticmethod(capture))
    planted = RunPolicy(pacing=replace(_policy(timeout=9.0).pacing, seconds_between_requests=1.25))

    async with net.guarded_session(policy=planted) as session:
        assert (session.timeout.sock_connect, session.timeout.sock_read) == (9.0, 9.0)
    assert made == [1.25]

    made.clear()
    async with net.guarded_session() as session:
        assert session.timeout.sock_read is None
    assert made == []


_A_4K_LADDER = (
    "<video>"
    '<source src=\\"//cdn.example/v/360.mp4\\" title=\\"360p\\">'
    '<source src=\\"//cdn.example/v/720.mp4\\" title=\\"720p HD\\">'
    '<source src=\\"//cdn.example/v/1080.mp4\\" title=\\"1080p60\\">'
    '<source src=\\"//cdn.example/v/2160.mp4\\" title=\\"2160p60\\">'
    "</video>"
)


def test_video_quality_picks_the_rung_sifts_own_readers_take() -> None:
    from sift.slices.download.sources.sites.common import pick_rung
    from sift.slices.download.sources.sites.extractors import hqporner_best_source
    from sift.slices.download.sources.tuning import QUALITY_BEST, QUALITY_COMPATIBLE

    player = "https://player.example/embed/1"
    compatible = hqporner_best_source(_A_4K_LADDER, player, QUALITY_COMPATIBLE)
    best = hqporner_best_source(_A_4K_LADDER, player, QUALITY_BEST)
    assert compatible == "https://cdn.example/v/1080.mp4"
    assert best == "https://cdn.example/v/2160.mp4"
    assert pick_rung([(2160, "a"), (1440, "b")], QUALITY_COMPATIBLE) == "b"
    assert pick_rung([], QUALITY_BEST) is None


def test_the_default_wait_raises_no_middlemans_floor() -> None:
    from dataclasses import replace

    from sift.slices.download.sources.ratelimit import middleman_backoff
    from sift.slices.download.sources.tuning import PACING, POLICY

    assert middleman_backoff(5.0, None) == 5.0
    assert middleman_backoff(5.0, POLICY) == 5.0
    chosen = replace(
        POLICY, pacing=replace(PACING, wait_after_too_many_requests=120.0, wait_chosen=True)
    )
    assert middleman_backoff(5.0, chosen) == 120.0
    shorter = replace(
        POLICY, pacing=replace(PACING, wait_after_too_many_requests=1.0, wait_chosen=True)
    )
    assert middleman_backoff(5.0, shorter) == 5.0


async def test_the_policy_says_whether_the_wait_was_chosen() -> None:
    from sift.slices.download.sources.policy import BACKOFF_KEY, read_policy

    async def get_app(_key: str) -> object:
        return None

    async def stored(key: str) -> bool:
        return key == BACKOFF_KEY

    assert (await read_policy(get_app)).pacing.wait_chosen is False
    assert (await read_policy(get_app, stored)).pacing.wait_chosen is True


SIFTS_OWN_PROOF: dict[str, Callable[..., object]] = {
    "pacing.wait_chosen": test_the_default_wait_raises_no_middlemans_floor,
    "pacing.seconds_between_requests": test_a_downloads_session_is_paced_and_timed_by_its_policy,
    "pacing.retries": test_a_server_error_is_asked_again_up_to_the_retry_count,
    "pacing.timeout_seconds": (
        test_the_connection_timeout_setting_is_the_budget_to_connect_and_between_reads
    ),
    "pacing.wait_after_too_many_requests": (
        test_a_rate_limit_holds_the_host_for_the_setting_before_asking_again
    ),
    "pacing.bytes_per_second": test_a_speed_limit_holds_a_two_megabyte_file_to_about_ten_seconds,
    "filters.at_least_bytes": test_a_declared_size_below_the_floor_is_refused,
    "filters.at_most_bytes": (
        test_a_declared_size_above_the_ceiling_is_refused_before_a_byte_is_written
    ),
    "quality": test_video_quality_picks_the_rung_sifts_own_readers_take,
}


def _leaves(value: object, prefix: str = "") -> set[str]:
    if not is_dataclass(value):
        return {prefix}
    found: set[str] = set()
    for field in fields(value):
        found |= _leaves(
            getattr(value, field.name),
            f"{prefix}{field.name}" if not prefix else f"{prefix}.{field.name}",
        )
    return found


def _gaps(
    *,
    keys: set[str],
    lands_at: dict[str, str],
    leaves: set[str],
    concerns: tuple[Concern, ...],
    around_the_tool: frozenset[str],
    proofs: dict[str, Callable[..., object]],
    exempt: dict[str, str],
    read_off: dict[str, str],
) -> list[str]:
    problems: list[str] = []
    problems += [
        f"{key}: declared in policy.py and not in LANDS_AT" for key in keys - lands_at.keys()
    ]
    problems += [
        f"{path}: on the policy and read from no setting"
        for path in leaves - set(lands_at.values()) - read_off.keys()
    ]
    for path, key in read_off.items():
        if key not in lands_at:
            problems.append(f"{path}: read off {key}, which is not in LANDS_AT")
        if path not in proofs:
            problems.append(f"{path}: nothing proves it reaches Sift's own fetch")
    by_path = {concern.value: concern for concern in concerns}
    for key, path in lands_at.items():
        concern = by_path.get(path)
        if concern is None and path != "quality":
            problems.append(f"{key}: no tool is told it (not in argv.CONCERNS)")
        tool_cannot = concern is not None and None in (concern.ytdlp, concern.gallerydl)
        if tool_cannot and path not in around_the_tool:
            problems.append(
                f"{key}: a tool has no option and Sift does not apply it around the run"
            )
        if path not in proofs and path not in exempt:
            problems.append(f"{key}: nothing proves it reaches Sift's own fetch")
        if path in proofs and not proofs[path].__name__.startswith("test_"):
            problems.append(f"{key}: its proof is not a test")
    return problems


def _keys_declared_in(namespace: dict[str, object]) -> set[str]:
    return {
        value
        for name, value in namespace.items()
        if name.endswith("_KEY") and isinstance(value, str) and value.startswith("download.")
    }


def _the_real_gaps(**planted: object) -> list[str]:
    arguments: dict[str, Any] = {
        "keys": _keys_declared_in(vars(policy)),
        "lands_at": policy.LANDS_AT,
        "leaves": _leaves(POLICY),
        "concerns": CONCERNS,
        "around_the_tool": AROUND_THE_TOOL,
        "proofs": SIFTS_OWN_PROOF,
        "exempt": fetcher.NOT_FOR_SIFTS_OWN_FETCH,
        "read_off": policy.READ_OFF_A_SETTING,
    }
    arguments.update(planted)
    return _gaps(**arguments)


def test_every_download_setting_reaches_the_tools_and_sifts_own_fetch() -> None:
    assert _the_real_gaps() == []


def test_the_gate_refuses_a_setting_that_reaches_one_side_only() -> None:
    planted_key = {**policy.LANDS_AT, "download.planted": "pacing.planted"}
    gaps = _the_real_gaps(
        keys=_keys_declared_in(vars(policy)) | {"download.planted"},
        lands_at=planted_key,
        leaves=_leaves(POLICY) | {"pacing.planted"},
    )
    assert "download.planted: no tool is told it (not in argv.CONCERNS)" in gaps
    assert "download.planted: nothing proves it reaches Sift's own fetch" in gaps

    unmapped = _the_real_gaps(keys=_keys_declared_in(vars(policy)) | {"download.forgotten"})
    assert unmapped == ["download.forgotten: declared in policy.py and not in LANDS_AT"]
    unproved = dict(SIFTS_OWN_PROOF)
    del unproved["pacing.bytes_per_second"]
    assert _the_real_gaps(proofs=unproved) == [
        f"{policy.BANDWIDTH_KEY}: nothing proves it reaches Sift's own fetch"
    ]
    assert _the_real_gaps(around_the_tool=frozenset()) == [
        f"{policy.BACKOFF_KEY}: a tool has no option and Sift does not apply it around the run"
    ]
    assert _the_real_gaps(read_off={"pacing.wait_chosen": "download.gone"}) == [
        "pacing.wait_chosen: read off download.gone, which is not in LANDS_AT"
    ]
    unproved_read = dict(SIFTS_OWN_PROOF)
    del unproved_read["pacing.wait_chosen"]
    assert _the_real_gaps(proofs=unproved_read) == [
        "pacing.wait_chosen: nothing proves it reaches Sift's own fetch"
    ]
    assert _the_real_gaps(read_off={}) == [
        "pacing.wait_chosen: on the policy and read from no setting"
    ]


@pytest.mark.parametrize(
    ("target", "cookie_kept", "referer_kept"),
    [
        ("https://store2.files.example/f.mp4", True, True),
        ("https://elsewhere.test/f.mp4", False, True),
        ("http://elsewhere.test/f.mp4", False, False),
        ("http://store2.files.example/f.mp4", False, False),
    ],
)
async def test_a_redirect_to_another_site_carries_no_cookie(
    tmp_path: Path, target: str, cookie_kept: bool, referer_kept: bool
) -> None:
    redirect = _Response(chunks=[], status=302, headers={"Location": target})
    session = _SeqSession([redirect, _Response(chunks=[b"x"])])

    await fetcher.fetch_to_file(
        _as_session(session),
        url="https://store1.files.example/f",
        dest=tmp_path / "f.mp4",
        referer="https://files.example/",
        cookie="accountToken=abc",
    )

    first, then = session.calls[0][1], session.calls[1][1]
    assert first["Cookie"] == "accountToken=abc"
    assert ("Cookie" in then) is cookie_kept
    assert ("Referer" in then) is referer_kept


def test_an_authorization_header_never_follows_to_another_site() -> None:
    sent = {"Authorization": "Bearer x", "Proxy-Authorization": "y", "Accept": "*/*"}
    assert fetcher.headers_for("https://a.example/1", "https://b.test/2", sent) == {"Accept": "*/*"}
    assert fetcher.headers_for("https://a.example/1", "https://a.example/2", sent) == sent


@pytest.mark.parametrize(
    ("asked", "current", "kept"),
    [
        ("https://shop.co.uk/1", "https://other.co.uk/2", False),
        ("https://www.shop.co.uk/1", "https://files.shop.co.uk/2", True),
        ("https://gofile.io/1", "https://store3.gofile.io/2", True),
        ("https://93.184.215.14/1", "https://1.2.215.14/2", False),
    ],
)
def test_a_cookie_follows_only_within_what_one_owner_registered(
    asked: str, current: str, kept: bool
) -> None:
    assert bool(fetcher.headers_for(asked, current, {"Cookie": "a=b"})) is kept
