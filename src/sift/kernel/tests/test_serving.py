# SPDX-License-Identifier: AGPL-3.0-or-later
"""Answering "I already have this" without sending the file again: a `no-cache` check nobody
answers is a full download."""

from __future__ import annotations

import asyncio
import contextlib
from pathlib import Path

import pytest
from fastapi import FastAPI, Request, Response
from fastapi.testclient import TestClient
from starlette.exceptions import HTTPException

from sift import client
from sift.kernel import serving
from sift.kernel.serving import (
    ASKER_LEFT,
    CAREFUL,
    KEEPABLE,
    already_held,
    art_carries,
    art_version,
    face_version,
    keeps,
    serve_file,
    while_waited_for,
)

CACHE = {"Cache-Control": "private, no-cache"}


def _asked(query: str) -> Request:
    """A request for a picture with this query string, built from a scope: only one key is read."""
    return Request({"type": "http", "method": "GET", "query_string": query.encode(), "headers": []})


class TestTheTokenOnAPictureAddress:
    """What makes an address name a picture rather than an asset."""

    def test_the_same_pictures_and_the_same_user_give_the_same_token(self) -> None:
        """The same pictures and user give the same token."""
        assert art_version("thumb:aaa|preview:bbb", 4) == art_version("thumb:aaa|preview:bbb", 4)

    def test_rebuilding_a_picture_gives_a_different_one(self) -> None:
        """A rebuilt picture's digest gives a new token."""
        assert art_version("thumb:aaa", 4) != art_version("thumb:bbb", 4)

    def test_and_so_does_hiding_something(self) -> None:
        """Hiding something moves the stamp, so the address changes with the permission."""
        assert art_version("thumb:aaa", 4) != art_version("thumb:aaa", 5)

    def test_nothing_recorded_about_the_pictures_gives_no_token_at_all(self) -> None:
        """Nothing recorded gives no token, so the picture is checked on every use."""
        assert art_version(None, 4) is None
        assert art_version("", 4) is None


class TestWhatTheMarksSayHasBeenBuilt:
    """Which pictures exist, from the same marks as the token, so the flag and the token agree and
    no wall asks for a hover clip to read a 404."""

    def test_a_kind_that_is_there_is_found(self) -> None:
        assert art_carries("thumb:aaa|preview:bbb|sprite:ccc", "preview")

    def test_a_kind_that_is_not_there_is_not(self) -> None:
        """A still built and a clip not: the clip is not there."""
        assert not art_carries("thumb:aaa|sprite:ccc", "preview")

    def test_nothing_built_carries_nothing(self) -> None:
        assert not art_carries(None, "preview")
        assert not art_carries("", "preview")

    def test_a_kind_is_matched_whole_and_never_as_a_substring(self) -> None:
        """A kind is matched whole, up to its colon."""
        assert not art_carries("thumb:previewish", "preview")
        assert not art_carries("thumbnail:aaa", "thumb")


class TestTheTokenOnAFaceAddress:
    """A face token is the user's stamp alone (crops and covers are never rewritten), so hiding the
    person still moves the address."""

    def test_the_same_user_gets_the_same_token(self) -> None:
        assert face_version(4) == face_version(4)

    def test_hiding_somebody_moves_every_face_address(self) -> None:
        assert face_version(4) != face_version(5)

    def test_it_is_always_a_token_and_never_nothing(self) -> None:
        """A face token always exists."""
        assert face_version(0) != ""


class TestHowLongAPictureMayBeKept:
    def test_a_picture_with_a_token_may_be_kept(self) -> None:
        assert keeps(_asked("v=abc123"), version="abc123", concealed=False) is KEEPABLE

    def test_a_concealed_one_may_not_be_kept_however_it_is_addressed(self) -> None:
        """A concealed picture is never kept, however addressed."""
        assert keeps(_asked("v=abc123"), version="abc123", concealed=True) is CAREFUL

    def test_and_neither_may_one_nothing_is_known_about(self) -> None:
        assert keeps(_asked("v=abc123"), version=None, concealed=False) is CAREFUL

    def test_an_address_carrying_no_token_may_not_be_kept_either(self) -> None:
        """A bare address is never kept: `immutable` promises a name never changes meaning, and a
        bare `/thumb` changes with a rebuild and with concealment."""
        assert keeps(_asked(""), version="abc123", concealed=False) is CAREFUL

    def test_an_empty_token_is_no_token(self) -> None:
        """`?v=` is the bare address."""
        assert keeps(_asked("v="), version="abc123", concealed=False) is CAREFUL

    def test_the_token_is_not_compared_with_the_one_the_server_holds(self) -> None:
        """The token is not compared with the server's: a cover composes its own. It decides whether
        a token was named, never which."""
        assert keeps(_asked("v=something-else"), version="abc123", concealed=False) is KEEPABLE

    def test_a_keepable_answer_is_private_and_a_week_long(self) -> None:
        """Keepable is `private` (no shared cache before a permission check) and a week long."""
        assert KEEPABLE["Cache-Control"] == "private, max-age=604800, immutable"


@pytest.fixture
def served(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    """An application whose one route serves a file as Sift does."""
    picture = tmp_path / "thumb.jpg"
    picture.write_bytes(b"a picture, more or less")
    app = FastAPI()

    @app.get("/thumb")
    async def thumb(request: Request) -> Response:
        return await serve_file(request, picture, media_type="image/jpeg", headers=CACHE)

    @app.get("/gone")
    async def missing(request: Request) -> Response:
        return await serve_file(
            request, tmp_path / "nothing.jpg", media_type="image/jpeg", headers=CACHE
        )

    @app.get("/big")
    async def big(request: Request) -> Response:
        """The same file, served as if too big to carry in one trip."""
        with monkeypatch.context() as patched:
            patched.setattr(serving, "SMALL_FILE_BYTES", 0)
            return await serve_file(request, picture, media_type="image/jpeg", headers=CACHE)

    return TestClient(app)


def test_a_first_request_gets_the_file_and_something_to_ask_with(served: TestClient) -> None:
    response = served.get("/thumb")
    assert response.status_code == 200
    assert response.content == b"a picture, more or less"
    assert response.headers["etag"]
    assert response.headers["last-modified"]
    assert response.headers["cache-control"] == "private, no-cache"


def test_asking_again_with_the_same_tag_gets_no_body_at_all(served: TestClient) -> None:
    tag = served.get("/thumb").headers["etag"]

    response = served.get("/thumb", headers={"If-None-Match": tag})

    assert response.status_code == 304
    assert response.content == b""


def test_a_not_modified_answer_still_carries_the_tag_and_the_caching_rule(
    served: TestClient,
) -> None:
    """A 304 keeps the validators, or the browser has nothing to ask with."""
    tag = served.get("/thumb").headers["etag"]

    response = served.get("/thumb", headers={"If-None-Match": tag})

    assert response.headers["etag"] == tag
    assert response.headers["cache-control"] == "private, no-cache"
    assert response.headers["last-modified"]


def test_a_stale_tag_gets_the_file(served: TestClient) -> None:
    response = served.get("/thumb", headers={"If-None-Match": '"something-else"'})
    assert response.status_code == 200
    assert response.content == b"a picture, more or less"


def test_a_file_that_has_gone_behaves_as_it_did_before(served: TestClient) -> None:
    with pytest.raises(RuntimeError):
        served.get("/gone")


def test_a_big_file_is_streamed_rather_than_read_whole(served: TestClient) -> None:
    """A big file is streamed, with the same validators."""
    small = served.get("/thumb")

    response = served.get("/big")

    assert response.status_code == 200
    assert response.content == b"a picture, more or less"
    assert response.headers["etag"] == small.headers["etag"]
    assert response.headers["cache-control"] == "private, no-cache"


def test_a_big_file_still_answers_not_modified(served: TestClient) -> None:
    tag = served.get("/big").headers["etag"]

    response = served.get("/big", headers={"If-None-Match": tag})

    assert response.status_code == 304
    assert response.content == b""


# --- the decision itself


def test_a_matching_tag_wins() -> None:
    assert already_held({"if-none-match": '"abc"'}, {"etag": '"abc"'})


def test_one_matching_tag_in_a_list_is_enough() -> None:
    assert already_held({"if-none-match": '"x", "abc" , "y"'}, {"etag": '"abc"'})


def test_a_weak_tag_matches_the_strong_one_it_was_made_from() -> None:
    """A weak tag matches its strong original."""
    assert already_held({"if-none-match": 'W/"abc"'}, {"etag": '"abc"'})


def test_a_star_matches_anything_that_exists() -> None:
    assert already_held({"if-none-match": "*"}, {"etag": '"abc"'})


def test_a_different_tag_does_not_match() -> None:
    assert not already_held({"if-none-match": '"abc"'}, {"etag": '"def"'})


def test_a_tag_beats_a_date_even_when_the_date_would_have_matched() -> None:
    """A tag beats a date, which cannot tell two writes in one second apart."""
    asked = {
        "if-none-match": '"stale"',
        "if-modified-since": "Wed, 21 Oct 2026 07:28:00 GMT",
    }
    holding = {"etag": '"fresh"', "last-modified": "Wed, 21 Oct 2026 07:28:00 GMT"}
    assert not already_held(asked, holding)


def test_a_date_is_consulted_when_there_is_no_tag() -> None:
    asked = {"if-modified-since": "Wed, 21 Oct 2026 07:28:00 GMT"}
    holding = {"last-modified": "Wed, 21 Oct 2026 07:28:00 GMT"}
    assert already_held(asked, holding)


def test_a_file_written_since_the_date_asked_about_is_sent() -> None:
    asked = {"if-modified-since": "Wed, 21 Oct 2026 07:28:00 GMT"}
    holding = {"last-modified": "Wed, 21 Oct 2026 09:00:00 GMT"}
    assert not already_held(asked, holding)


def test_a_date_that_cannot_be_read_sends_the_file() -> None:
    """An unreadable date sends the file."""
    asked = {"if-modified-since": "some time last week"}
    holding = {"last-modified": "Wed, 21 Oct 2026 07:28:00 GMT"}
    assert not already_held(asked, holding)


def test_asking_nothing_gets_the_file() -> None:
    assert not already_held({}, {"etag": '"abc"', "last-modified": "Wed, 21 Oct 2026 07:28:00 GMT"})


class TestHowLongTheClientIsKept:
    """The client's three caching rules, by the file a request is answered with: what decides
    whether a phone shows the installed release."""

    def test_a_hashed_file_is_kept_for_a_year_without_asking(self) -> None:
        hashed = client.CLIENT_DIR / "_app" / "immutable" / "entry" / "start.abc123.js"
        assert client.cache_control_for("_app/immutable/entry/start.abc123.js", hashed) == (
            client.FOREVER
        )

    def test_every_address_answered_with_the_shell_is_never_kept(self) -> None:
        """The shell is never kept: a restored tab reuses a `no-cache` copy without asking."""
        for path in ("", "browse", "asset/01HX0000000000000000000A01", "settings/privacy"):
            assert client.cache_control_for(path, client.INDEX) == "no-store", path
        # By its own name it is resolved, which need not be spelled as `INDEX` is.
        listed = Path("elsewhere") / "web" / "index.html"
        assert client.cache_control_for("index.html", listed) == "no-store"

    def test_the_brand_icons_are_kept_a_week_without_asking(self) -> None:
        icon = client.CLIENT_DIR / "brand" / "favicon.svg"
        assert client.cache_control_for("brand/favicon.svg", icon) == client.BRAND
        assert "max-age=604800" in client.BRAND

    def test_any_other_file_is_kept_and_asked_about(self) -> None:
        version = client.CLIENT_DIR / "_app" / "version.json"
        assert client.cache_control_for("_app/version.json", version) == "no-cache"


def _gps_jpeg() -> bytes:
    from sift.kernel.tests.test_places import _exif_segment, _jpeg, _tiff

    return _jpeg(_exif_segment(_tiff()))


@pytest.mark.parametrize("small", [True, False], ids=["read-at-once", "read-when-sent"])
def test_a_picture_holding_a_place_is_served_without_it_under_its_own_tag(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, small: bool
) -> None:
    from sift.kernel import places, places_served

    places_served.forget()
    picture = tmp_path / "placed.jpg"
    picture.write_bytes(_gps_jpeg())
    app = FastAPI()
    if not small:
        monkeypatch.setattr(serving, "SMALL_FILE_BYTES", 0)

    @app.get("/thumb")
    async def thumb(request: Request) -> Response:
        return await serve_file(request, picture, media_type="image/jpeg", headers=CACHE)

    served = TestClient(app)
    response = served.get("/thumb")

    assert response.status_code == 200
    assert len(response.content) == picture.stat().st_size
    assert places.without_places(response.content) is None
    assert response.headers["etag"].endswith('-u"')
    again = served.get("/thumb", headers={"If-None-Match": response.headers["etag"]})
    assert again.status_code == 304


def test_a_picture_nobody_can_say_carries_no_place_is_not_served(tmp_path: Path) -> None:
    from sift.kernel import places_served
    from sift.kernel.tests.test_places import _FTYP, _box

    places_served.forget()
    broken = tmp_path / "broken.mp4"
    broken.write_bytes(_FTYP + _box(b"moov", (4).to_bytes(4, "big") + b"udta"))
    app = FastAPI()

    @app.get("/clip")
    async def clip(request: Request) -> Response:
        return await serve_file(request, broken, media_type="video/mp4", headers=CACHE)

    assert TestClient(app).get("/clip").status_code == 404


class TestAnAnswerNobodyWaitsFor:
    """A read whose page has gone is stopped, and one whose page waits is answered."""

    @staticmethod
    def _request(leaves: asyncio.Event) -> Request:
        heard = iter([{"type": "http.request", "body": b"", "more_body": False}])

        async def receive() -> dict[str, object]:
            for message in heard:
                return message
            await leaves.wait()
            return {"type": "http.disconnect"}

        scope = {"type": "http", "method": "GET", "query_string": b"", "headers": []}
        return Request(scope, receive)

    async def test_the_work_is_stopped_once_the_page_has_gone(self) -> None:
        leaves, working, ended = asyncio.Event(), asyncio.Event(), asyncio.Event()

        @while_waited_for
        async def read(request: Request) -> str:
            working.set()
            try:
                await asyncio.Event().wait()
            finally:
                ended.set()
            return "an answer"

        answer = asyncio.ensure_future(read(self._request(leaves)))
        await working.wait()
        leaves.set()
        async with asyncio.timeout(5):
            with pytest.raises(HTTPException) as gone:
                await answer

        assert (gone.value.status_code, ended.is_set()) == (ASKER_LEFT, True)

    async def test_a_page_still_there_gets_its_answer_or_the_routes_own_refusal(self) -> None:
        @while_waited_for
        async def read(request: Request, *, refuse: bool) -> str:
            await asyncio.sleep(0)
            if refuse:
                raise HTTPException(422, "no such order")
            return "an answer"

        assert await read(self._request(asyncio.Event()), refuse=False) == "an answer"
        with pytest.raises(HTTPException) as refused:
            await read(self._request(asyncio.Event()), refuse=True)
        assert refused.value.status_code == 422

    async def test_a_ready_answer_never_waits_for_the_listening_to_end(self) -> None:
        """What carries a request may take the stop for one of its own and listen on: the answer,
        or the refusal, was then sent only once its page had gone."""
        leaves = asyncio.Event()

        async def receive() -> dict[str, object]:
            while not leaves.is_set():
                with contextlib.suppress(asyncio.CancelledError):
                    await leaves.wait()
            return {"type": "http.disconnect"}

        @while_waited_for
        async def read(request: Request, *, refuse: bool) -> str:
            await asyncio.sleep(0)
            if refuse:
                raise HTTPException(422, "no such order")
            return "an answer"

        request = Request({"type": "http", "method": "GET", "headers": []}, receive)
        try:
            async with asyncio.timeout(5):
                assert await read(request, refuse=False) == "an answer"
                with pytest.raises(HTTPException):
                    await read(request, refuse=True)
        finally:
            leaves.set()

    async def test_a_fault_in_listening_is_told_as_itself(self) -> None:
        async def receive() -> dict[str, object]:
            raise RuntimeError("the connection broke")

        @while_waited_for
        async def read(request: Request) -> str:
            await asyncio.Event().wait()
            return "an answer"

        with pytest.raises(RuntimeError, match="the connection broke"):
            await read(Request({"type": "http", "method": "GET", "headers": []}, receive))
