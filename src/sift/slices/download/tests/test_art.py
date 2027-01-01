# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import contextlib
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any

import pytest

from sift.kernel import http
from sift.kernel.config import Settings
from sift.kernel.covers import CoverPictureRefused, CoverPictures
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.slices.download import art as art_mod
from sift.slices.download.art import ArtStore
from sift.testing.library import a_png

pytestmark = pytest.mark.anyio


_DOOR = b"made by the door:"


def _kept(blob: bytes) -> bytes:
    return _DOOR + blob


class _Door:
    def __init__(self, cache: Path) -> None:
        self._cache = cache
        self.made: dict[str, str] = {}
        self.forgotten: list[str] = []

    async def receive(self, read: Callable[[int], Any]) -> str:
        blob = b""
        while chunk := await read(1 << 20):
            blob += chunk
        if not blob.startswith(b"\x89PNG\r\n\x1a\n"):
            raise CoverPictureRefused("not a picture")
        made = new_id()
        path = self._cache / "covers" / f"{made}.jpg"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(_kept(blob))
        self.made[made] = f"covers/{made}.jpg"
        return made

    async def kept_as(self, upload_id: str) -> str | None:
        return self.made.get(upload_id)

    async def forget(self, upload_id: str) -> None:
        self.forgotten.append(upload_id)


@pytest.fixture
def door(tmp_path: Path) -> _Door:
    return _Door(tmp_path)


@pytest.fixture
async def store(temp_db: Database, tmp_path: Path, door: _Door) -> ArtStore:
    await temp_db.initialize_schema()
    return ArtStore(temp_db, tmp_path, door)  # type: ignore[arg-type]


def _png(tag: bytes = b"") -> bytes:
    return b"\x89PNG\r\n\x1a\n" + tag


async def test_a_site_nobody_has_a_picture_for_has_none(store: ArtStore) -> None:
    assert await store.known("youtube") is None


async def test_a_stored_path_is_relative_to_the_cache(
    store: ArtStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    page = b'<head><meta property="og:image" content="https://example.test/her.png"/></head>'
    opened, _ = _serving(
        {
            "https://example.test/": _Response(200, page),
            "https://example.test/her.png": _Response(200, _png(b"a picture")),
        }
    )
    monkeypatch.setattr(art_mod, "guarded_session", opened)
    await store.fill_if_empty("example:her", "https://example.test/")

    row = await store._db.fetch_one("SELECT path FROM site_art WHERE scope = ?", ("example:her",))
    assert row is not None
    assert str(row["path"]).startswith("covers/")

    kept = await store.known("example:her")
    assert kept is not None
    assert kept.path.is_absolute()
    assert kept.path.is_file()


async def test_a_path_still_absolute_is_brought_through_the_door(
    store: ArtStore, tmp_path: Path
) -> None:
    picture = tmp_path / "somewhere-else" / "youtube.png"
    picture.parent.mkdir(parents=True)
    picture.write_bytes(_png(b"a picture"))
    await store._db.execute(
        "INSERT INTO site_art (scope, path, stored_at) VALUES (?, ?, ?)",
        ("youtube", str(picture), 4_000_000_000),
    )

    kept = await store.known("youtube")

    assert kept is not None
    assert kept.path != picture
    assert kept.path.read_bytes() == _kept(_png(b"a picture"))


async def test_a_second_download_from_a_site_does_not_fetch_again(
    store: ArtStore, tmp_path: Path
) -> None:
    picture = tmp_path / "site-art" / "youtube.png"
    picture.parent.mkdir(parents=True)
    picture.write_bytes(_png(b"a picture"))
    await store._db.execute(
        "INSERT INTO site_art (scope, path, stored_at) VALUES (?, ?, ?)",
        ("youtube", str(picture), 4_000_000_000),
    )

    fetched: list[str] = []

    async def _never_called(*args: object, **kwargs: object) -> None:
        fetched.append("fetched")

    store._fetch = _never_called  # type: ignore[method-assign]
    await store.fill_if_empty("youtube", "https://youtube.com/")
    assert fetched == []


async def test_a_site_whose_picture_was_cleared_is_fetched_again(
    store: ArtStore, tmp_path: Path
) -> None:
    await store._db.execute(
        "INSERT INTO site_art (scope, path, stored_at) VALUES (?, ?, ?)",
        ("youtube", str(tmp_path / "site-art" / "gone.png"), 4_000_000_000),
    )
    assert await store.known("youtube") is None


async def test_a_fetch_that_goes_wrong_never_reaches_the_caller(store: ArtStore) -> None:

    async def _explodes(*args: object, **kwargs: object) -> None:
        raise RuntimeError("the site answered with nonsense")

    store._fetch = _explodes  # type: ignore[method-assign]
    await store.fill_if_empty("youtube", "https://youtube.com/")


async def test_a_picture_is_stored_and_read_back(store: ArtStore, tmp_path: Path) -> None:
    picture = tmp_path / "site-art" / "redgifs.png"
    picture.parent.mkdir(parents=True)
    picture.write_bytes(_png(b"a picture"))
    await store._db.execute(
        "INSERT INTO site_art (scope, path, stored_at) VALUES (?, ?, ?)",
        ("redgifs", str(picture), 100),
    )

    known = await store.known("redgifs")
    assert known is not None
    assert known.path.read_bytes() == _kept(_png(b"a picture"))
    row = await store._db.fetch_one("SELECT path, stored_at FROM site_art WHERE scope = 'redgifs'")
    assert row is not None
    assert str(row["path"]).startswith("covers/")
    assert int(row["stored_at"]) == 100


async def test_the_picture_and_a_chosen_cover_are_not_the_same_field(temp_db: Database) -> None:
    await temp_db.initialize_schema()
    art_columns = {
        str(row["name"])
        for row in await temp_db.fetch_all("SELECT name FROM pragma_table_info('site_art')")
    }
    assert "cover_asset_id" not in art_columns

    site_columns = {
        str(row["name"])
        for row in await temp_db.fetch_all("SELECT name FROM pragma_table_info('sites')")
    }
    assert "cover_asset_id" in site_columns


class _Response:
    def __init__(self, status: int, body: bytes, kind: str = "image/png") -> None:
        self.status = status
        self.content = _Body(body)
        self.headers = {"Content-Type": kind}

    async def __aenter__(self) -> _Response:
        return self

    async def __aexit__(self, *_: object) -> None:
        return None


class _Body:
    PIECE = 3

    def __init__(self, blob: bytes) -> None:
        self._blob = blob

    async def iter_chunked(self, _size: int) -> AsyncIterator[bytes]:
        for at in range(0, len(self._blob), self.PIECE):
            yield self._blob[at : at + self.PIECE]


class _Session:
    def __init__(self, answers: dict[str, _Response]) -> None:
        self.answers = answers
        self.asked: list[str] = []

    def get(self, url: str) -> _Response:
        self.asked.append(url)
        return self.answers.get(url, _Response(404, b""))

    async def __aenter__(self) -> _Session:
        return self

    async def __aexit__(self, *_: object) -> None:
        return None


def _serving(
    answers: dict[str, _Response],
) -> tuple[Callable[..., Any], _Session]:
    session = _Session(answers)

    @contextlib.asynccontextmanager
    async def opened(**_kwargs: object) -> AsyncIterator[_Session]:
        yield session

    return opened, session


async def test_a_picture_is_found_whichever_way_round_the_page_writes_it(
    store: ArtStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    page = b'<head><meta content="https://example.test/her.png" property="og:image"/></head>'
    opened, _ = _serving(
        {
            "https://example.test/": _Response(200, page),
            "https://example.test/her.png": _Response(200, _png(b"her picture")),
        }
    )
    monkeypatch.setattr(art_mod, "guarded_session", opened)

    await store.fill_if_empty("example", "https://example.test/")

    known = await store.known("example")
    assert known is not None
    assert known.path.read_bytes() == _kept(_png(b"her picture"))


async def test_an_empty_or_misnamed_picture_tag_is_passed_over_for_the_real_one(
    store: ArtStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    page = (
        b'<head><meta name="og:image" content="https://example.test/wrong.png">'
        b'<meta property="og:image" content=" ">'
        b'<meta property="og:image" content="https://example.test/her.png"></head>'
    )
    opened, _ = _serving(
        {
            "https://example.test/": _Response(200, page),
            "https://example.test/her.png": _Response(200, _png(b"her picture")),
        }
    )
    monkeypatch.setattr(art_mod, "guarded_session", opened)

    await store.fill_if_empty("example", "https://example.test/")

    known = await store.known("example")
    assert known is not None
    assert known.path.read_bytes() == _kept(_png(b"her picture"))


async def test_a_relative_address_is_resolved_against_the_page(
    store: ArtStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    page = b'<head><meta property="og:image" content="/pictures/her.png"></head>'
    opened, _session = _serving(
        {
            "https://example.test/": _Response(200, page),
            "https://example.test/pictures/her.png": _Response(200, _png(b"her picture")),
        }
    )
    monkeypatch.setattr(art_mod, "guarded_session", opened)

    await store.fill_if_empty("example", "https://example.test/")
    assert await store.known("example") is not None


async def test_a_site_that_declares_no_picture_simply_has_none(
    store: ArtStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    opened, _ = _serving({"https://example.test/": _Response(200, b"<head></head>")})
    monkeypatch.setattr(art_mod, "guarded_session", opened)

    await store.fill_if_empty("example", "https://example.test/")
    assert await store.known("example") is None


async def test_a_page_that_will_not_load_leaves_the_site_without_one(
    store: ArtStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    opened, _ = _serving({})
    monkeypatch.setattr(art_mod, "guarded_session", opened)

    await store.fill_if_empty("example", "https://example.test/")
    assert await store.known("example") is None


async def test_a_picture_that_will_not_load_leaves_the_site_without_one(
    store: ArtStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    page = b'<head><meta property="og:image" content="https://example.test/gone.png"></head>'
    opened, _ = _serving({"https://example.test/": _Response(200, page)})
    monkeypatch.setattr(art_mod, "guarded_session", opened)

    await store.fill_if_empty("example", "https://example.test/")
    assert await store.known("example") is None


async def test_something_far_too_large_to_be_a_logo_is_not_kept(
    store: ArtStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    page = b'<head><meta property="og:image" content="https://example.test/huge.png"></head>'
    opened, _ = _serving(
        {
            "https://example.test/": _Response(200, page),
            "https://example.test/huge.png": _Response(200, _png(b"x" * art_mod.MAX_BYTES)),
        }
    )
    monkeypatch.setattr(art_mod, "guarded_session", opened)

    await store.fill_if_empty("example", "https://example.test/")
    assert await store.known("example") is None


async def test_the_kept_file_is_named_by_sift_rather_than_by_the_site(
    store: ArtStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    page = (
        b'<head><meta property="og:image" content="https://example.test/../../etc/passwd"></head>'
    )
    opened, _ = _serving(
        {
            "https://example.test/": _Response(200, page),
            "https://example.test/../../etc/passwd": _Response(200, _png(b"the artwork")),
        }
    )
    monkeypatch.setattr(art_mod, "guarded_session", opened)

    await store.fill_if_empty("../../sneaky", "https://example.test/")
    known = await store.known("../../sneaky")
    assert known is not None
    assert ".." not in known.path.name
    assert "/" not in known.path.name


@pytest.mark.parametrize(
    ("address", "kind"),
    [
        ("logo.exe", "image/png"),
        ("logo", "application/octet-stream"),
        ("logo.svg", "image/svg+xml"),
    ],
    ids=["a suffix in the address", "no useful type", "a type that says SVG"],
)
async def test_what_is_kept_is_the_doors_picture_whatever_the_site_said(
    store: ArtStore, monkeypatch: pytest.MonkeyPatch, address: str, kind: str
) -> None:
    page = f'<head><meta property="og:image" content="https://example.test/{address}"></head>'
    opened, _ = _serving(
        {
            "https://example.test/": _Response(200, page.encode()),
            f"https://example.test/{address}": _Response(200, _png(b"bytes"), kind),
        }
    )
    monkeypatch.setattr(art_mod, "guarded_session", opened)

    await store.fill_if_empty("example", "https://example.test/")
    known = await store.known("example")
    assert known is not None
    assert known.path.suffix == ".jpg"
    assert known.path.read_bytes() == _kept(_png(b"bytes"))


async def test_something_that_is_not_a_picture_at_all_is_not_kept(
    store: ArtStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    page = b'<head><meta property="og:image" content="https://example.test/logo.png"></head>'
    opened, _ = _serving(
        {
            "https://example.test/": _Response(200, page),
            "https://example.test/logo.png": _Response(200, b"<html>no</html>", "text/html"),
        }
    )
    monkeypatch.setattr(art_mod, "guarded_session", opened)

    await store.fill_if_empty("example", "https://example.test/")
    assert await store.known("example") is None
    rows = await store._db.fetch_all("SELECT scope FROM site_art")
    assert [str(row["scope"]) for row in rows] == []
    assert not (store._cache / "site-art").exists()


async def test_a_picture_that_arrives_in_pieces_is_kept_whole(
    store: ArtStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    picture = _png(bytes(range(256)) * 40)
    page = b'<head><meta property="og:image" content="https://example.test/share.png"></head>'
    opened, _ = _serving(
        {
            "https://example.test/": _Response(200, page),
            "https://example.test/share.png": _Response(200, picture),
        }
    )
    monkeypatch.setattr(art_mod, "guarded_session", opened)

    await store.fill_if_empty("example", "https://example.test/")

    known = await store.known("example")
    assert known is not None
    assert known.path.read_bytes() == _kept(picture)


async def test_a_page_that_arrives_in_pieces_is_read_to_the_end(
    store: ArtStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    page = b"<head>" + b"<script></script>" * 200
    page += b'<meta property="og:image" content="https://example.test/share.png"></head>'
    opened, _ = _serving(
        {
            "https://example.test/": _Response(200, page),
            "https://example.test/share.png": _Response(200, _png(b"the artwork")),
        }
    )
    monkeypatch.setattr(art_mod, "guarded_session", opened)

    await store.fill_if_empty("example", "https://example.test/")
    assert await store.known("example") is not None


async def test_a_link_from_a_site_with_no_record_asks_for_nothing(
    store: ArtStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    opened, session = _serving({})
    monkeypatch.setattr(art_mod, "guarded_session", opened)

    await art_mod.keeper(store)("https://nowhere-sift-knows.example/x", None, "someone")
    assert session.asked == []


async def test_a_download_never_asks_a_site_for_its_own_picture(
    store: ArtStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    opened, session = _serving({})
    monkeypatch.setattr(art_mod, "guarded_session", opened)
    keep = art_mod.keeper(store)

    await keep("https://www.youtube.com/watch?v=1", None, None)
    await keep("https://coomer.st/onlyfans/user/someone", None, "someone")
    await keep("https://pmvhaven.com/video/x", None, "Hollowgrain")

    assert session.asked == ["https://pmvhaven.com/profile/Hollowgrain"]
    rows = await store._db.fetch_all("SELECT scope FROM site_art")
    assert [str(row["scope"]) for row in rows] == []


async def test_a_download_with_a_creator_asks_that_creators_own_page(
    store: ArtStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    opened, session = _serving({})
    monkeypatch.setattr(art_mod, "guarded_session", opened)

    await art_mod.keeper(store)("https://pmvhaven.com/video/x", None, "Hollowgrain")

    assert session.asked == ["https://pmvhaven.com/profile/Hollowgrain"]


async def test_a_creators_picture_is_their_own_rather_than_the_sites(
    store: ArtStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    profile = (
        b'<head><link rel="apple-touch-icon" href="/site-mark.png">'
        b'<meta property="og:image" content="https://pmvhaven.com/her.jpg"></head>'
    )
    opened, _ = _serving(
        {
            "https://pmvhaven.com/profile/Hollowgrain": _Response(200, profile),
            "https://pmvhaven.com/her.jpg": _Response(200, _png(b"her picture")),
        }
    )
    monkeypatch.setattr(art_mod, "guarded_session", opened)

    await art_mod.keeper(store)("https://pmvhaven.com/video/x", None, "Hollowgrain")

    hers = await store.known(art_mod.creator_scope("pmvhaven", "Hollowgrain"))
    assert hers is not None
    assert hers.path.read_bytes() == _kept(_png(b"her picture"))


async def test_a_creator_whose_page_names_no_picture_gets_none_rather_than_the_sites_logo(
    store: ArtStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    profile = b'<head><link rel="apple-touch-icon" href="https://site.test/logo.png"></head>'
    opened, _ = _serving(
        {
            "https://site.test/profile/someone": _Response(200, profile),
            "https://site.test/logo.png": _Response(200, _png(b"the site's own logo")),
        }
    )
    monkeypatch.setattr(art_mod, "guarded_session", opened)

    await store.fill_if_empty("site:someone", "https://site.test/profile/someone")

    assert await store.known("site:someone") is None


async def test_a_creator_page_that_declares_nothing_takes_no_favicon(
    store: ArtStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    opened, session = _serving(
        {
            "https://example.test/u/someone": _Response(
                200, b"<head><title>nothing</title></head>"
            ),
            "https://example.test/favicon.ico": _Response(200, _png(b"the mark"), "image/x-icon"),
        }
    )
    monkeypatch.setattr(art_mod, "guarded_session", opened)

    await store.fill_if_empty("site:someone", "https://example.test/u/someone")

    assert not any(one.endswith("favicon.ico") for one in session.asked)
    assert await store.known("site:someone") is None


async def test_a_creators_row_whose_file_is_not_a_picture_is_no_picture(
    store: ArtStore, tmp_path: Path
) -> None:
    not_a_picture = tmp_path / "site-art" / "someone.png"
    not_a_picture.parent.mkdir(parents=True)
    not_a_picture.write_bytes(b"<html>a login wall</html>")
    await store._db.execute(
        "INSERT INTO site_art (scope, path, stored_at) VALUES (?, ?, ?)",
        ("youtube:someone", str(not_a_picture), 4_000_000_000),
    )

    assert await store.for_creator("someone") is None


async def test_reading_a_picture_stops_at_the_cap_rather_than_at_the_far_end(
    store: ArtStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    page = b'<head><meta property="og:image" content="https://example.test/huge.png"></head>'
    opened, _ = _serving(
        {
            "https://example.test/": _Response(200, page),
            "https://example.test/huge.png": _Response(
                200, _png(b"x" * (art_mod.MAX_BYTES + http.chunk_bytes()))
            ),
        }
    )
    monkeypatch.setattr(art_mod, "guarded_session", opened)

    await store.fill_if_empty("example", "https://example.test/")
    assert await store.known("example") is None


async def test_a_picture_handed_in_fills_a_blank(store: ArtStore) -> None:
    assert await store.keep_bytes("onlyfans:quillmoss", _png(b"from a box")) is True
    known = await store.known("onlyfans:quillmoss")
    assert known is not None
    assert known.path.read_bytes() == _kept(_png(b"from a box"))


async def test_a_picture_handed_in_never_replaces_one_held(store: ArtStore) -> None:
    assert await store.keep_bytes("onlyfans:quillmoss", _png(b"first")) is True
    assert await store.keep_bytes("onlyfans:quillmoss", _png(b"second")) is False
    known = await store.known("onlyfans:quillmoss")
    assert known is not None
    assert known.path.read_bytes() == _kept(_png(b"first"))


@pytest.mark.parametrize(
    "blob",
    [b"", b"<html>a login wall</html>", _png(b"x" * art_mod.MAX_BYTES)],
    ids=["empty", "not a picture", "too large"],
)
async def test_handed_in_bytes_that_are_not_a_picture_are_not_kept(
    store: ArtStore, blob: bytes
) -> None:
    assert await store.keep_bytes("onlyfans:quillmoss", blob) is False
    assert await store._db.fetch_all("SELECT scope FROM site_art") == []


@pytest.mark.parametrize(
    ("site", "address", "scope"),
    [
        ("PMVHaven", "https://pmvhaven.com/profile/QuillMoss", "pmvhaven:quillmoss"),
        ("OnlyFans", "https://onlyfans.com/QuillMoss", "onlyfans:quillmoss"),
        ("Fansly", None, "fansly:quillmoss"),
    ],
)
def test_a_creators_scope_is_said_the_way_a_download_would(
    site: str, address: str | None, scope: str
) -> None:
    assert art_mod.creator_scope_for(site=site, username="QuillMoss", address=address) == scope


def test_a_creator_on_a_site_nothing_names_has_no_scope() -> None:
    assert (
        art_mod.creator_scope_for(
            site="Marrowvale Studios", username="quillmoss", address="https://example.test/q"
        )
        is None
    )


async def test_a_creator_with_a_picture_costs_the_box_no_request(store: ArtStore) -> None:
    await store.keep_bytes("onlyfans:quillmoss", _png(b"held"))
    asked: list[str] = []

    async def picture() -> bytes | None:
        asked.append("asked")
        return _png(b"new")

    kept = await art_mod.CreatorPictures(store).keep(
        site="OnlyFans",
        username="quillmoss",
        address="https://onlyfans.com/quillmoss",
        picture=picture,
    )
    assert kept is False
    assert asked == []


async def test_a_creator_with_none_is_given_the_one_handed_in(store: ArtStore) -> None:
    async def picture() -> bytes | None:
        return _png(b"from a box")

    kept = await art_mod.CreatorPictures(store).keep(
        site="OnlyFans", username="quillmoss", address=None, picture=picture
    )
    assert kept is True
    found = await store.for_creator("quillmoss")
    assert found is not None
    assert found.path.read_bytes() == _kept(_png(b"from a box"))


async def test_a_picture_that_will_not_come_is_not_an_error(store: ArtStore) -> None:

    async def explodes() -> bytes | None:
        raise RuntimeError("the box went away")

    async def nothing() -> bytes | None:
        return None

    pictures = art_mod.CreatorPictures(store)
    for picture in (explodes, nothing):
        assert (
            await pictures.keep(
                site="OnlyFans", username="quillmoss", address=None, picture=picture
            )
            is False
        )
    assert await store._db.fetch_all("SELECT scope FROM site_art") == []


async def test_a_refreshed_picture_lets_the_one_it_replaces_go(
    store: ArtStore, door: _Door, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert await store.keep_bytes("onlyfans:quillmoss", _png(b"old")) is True
    [first] = list(door.made)
    monkeypatch.setattr(art_mod, "KEEP_FOR_SECONDS", -1)

    assert await store.keep_bytes("onlyfans:quillmoss", _png(b"new")) is True

    assert door.forgotten == [first]
    known = await store.known("onlyfans:quillmoss")
    assert known is not None
    assert known.path.read_bytes() == _kept(_png(b"new"))


async def test_an_old_row_the_door_refuses_is_dropped(store: ArtStore, tmp_path: Path) -> None:
    kept_raw = tmp_path / "site-art" / "onlyfans_quillmoss.svg"
    kept_raw.parent.mkdir(parents=True)
    kept_raw.write_bytes(b"<svg xmlns='http://www.w3.org/2000/svg'><script>1</script></svg>")
    await store._db.execute(
        "INSERT INTO site_art (scope, path, stored_at) VALUES (?, ?, ?)",
        ("onlyfans:quillmoss", "site-art/onlyfans_quillmoss.svg", 4_000_000_000),
    )

    assert await store.for_creator("quillmoss") is None
    assert await store._db.fetch_all("SELECT scope FROM site_art") == []


async def test_a_row_whose_picture_left_the_cache_is_no_picture(store: ArtStore) -> None:
    await store.keep_bytes("onlyfans:quillmoss", _png(b"held"))
    held = await store.known("onlyfans:quillmoss")
    assert held is not None

    held.path.write_bytes(b"")
    assert await store.known("onlyfans:quillmoss") is None
    held.path.unlink()
    assert await store.known("onlyfans:quillmoss") is None


async def test_an_old_row_another_screen_brought_through_first_is_not_made_twice(
    store: ArtStore, door: _Door, tmp_path: Path
) -> None:
    old = tmp_path / "site-art" / "onlyfans_quillmoss.png"
    old.parent.mkdir(parents=True)
    old.write_bytes(_png(b"old"))
    stored = "site-art/onlyfans_quillmoss.png"
    await store._db.execute(
        "INSERT INTO site_art (scope, path, stored_at) VALUES (?, ?, ?)",
        ("onlyfans:quillmoss", stored, 4_000_000_000),
    )
    first = await store.known("onlyfans:quillmoss")
    assert first is not None and len(door.made) == 1

    again = await store._through_the_door("onlyfans:quillmoss", stored, 4_000_000_000)
    assert again is not None and again.path == first.path
    assert len(door.made) == 1, "the row was brought through a second time"

    assert await store._through_the_door("fansly:nobody", stored, 4_000_000_000) is None


def test_a_creator_with_no_name_has_no_scope() -> None:
    assert art_mod.creator_scope_for(site="Fansly", username="  ", address=None) is None


@pytest.fixture
async def real_store(temp_db: Database, tmp_path: Path) -> ArtStore:
    await temp_db.initialize_schema()
    settings = Settings(data_dir=tmp_path / "data", cache_dir=tmp_path / "cache")
    return ArtStore(temp_db, settings.cache_dir, CoverPictures(temp_db, settings))


def _size_of_jpeg(blob: bytes) -> tuple[int, int]:
    at = 2
    while at < len(blob):
        marker, length = blob[at + 1], int.from_bytes(blob[at + 2 : at + 4], "big")
        if marker in (0xC0, 0xC1, 0xC2):
            return int.from_bytes(blob[at + 7 : at + 9], "big"), int.from_bytes(
                blob[at + 5 : at + 7], "big"
            )
        at += 2 + length
    raise AssertionError("no frame header")


async def test_a_sites_picture_is_kept_as_sifts_own_jpeg(real_store: ArtStore) -> None:
    sent = a_png(24, 16) + b"SOMETHING-RIDING-ALONG"
    assert await real_store.keep_bytes("onlyfans:quillmoss", sent) is True

    known = await real_store.known("onlyfans:quillmoss")
    assert known is not None
    kept = known.path.read_bytes()
    assert kept != sent
    assert kept.startswith(b"\xff\xd8\xff")
    assert b"SOMETHING-RIDING-ALONG" not in kept
    assert _size_of_jpeg(kept) == (24, 16)


async def test_an_svg_is_never_kept_as_one(real_store: ArtStore, tmp_path: Path) -> None:
    svg = (
        b"<?xml version='1.0'?><svg xmlns='http://www.w3.org/2000/svg' width='16' height='16'>"
        b"<script>alert(1)</script><rect width='16' height='16' fill='#336'/></svg>"
    )
    await real_store.keep_bytes("onlyfans:quillmoss", svg)

    known = await real_store.known("onlyfans:quillmoss")
    if known is not None:
        assert known.path.read_bytes().startswith(b"\xff\xd8\xff")
    for one in (tmp_path / "cache").rglob("*"):
        if one.is_file():
            assert b"<svg" not in one.read_bytes()
            assert one.suffix != ".svg"


async def test_a_page_where_a_picture_should_be_is_refused_by_the_door(
    real_store: ArtStore,
) -> None:
    assert await real_store.keep_bytes("onlyfans:quillmoss", b"<html>a login wall</html>") is False
    assert await real_store.known("onlyfans:quillmoss") is None


async def test_a_creators_picture_follows_its_username_and_person_through_a_rename(
    store: ArtStore,
) -> None:
    db = store._db
    await db.execute("INSERT INTO sites (id, name) VALUES ('s1', 'TikTok')")
    await db.execute(
        "INSERT INTO download_sites (key, site_id, filed_at) VALUES ('tiktok', 's1', 0)"
    )
    await db.execute("INSERT INTO people (id, name, created_at) VALUES ('p1', 'Riverbend', 0)")
    await db.execute(
        "INSERT INTO usernames (id, site_id, name, person_id, created_at)"
        " VALUES ('u1', 's1', 'riverbend', 'p1', 0)"
    )
    assert await store.keep_bytes("tiktok:riverbend", _png(b"face"))

    await db.execute("UPDATE usernames SET name = 'riverbend_clips' WHERE id = 'u1'")
    await db.execute("UPDATE people SET name = 'Wren Ashdown' WHERE id = 'p1'")

    assert await store.known("tiktok:riverbend_clips") is not None
    assert await store.already_held("tiktok:riverbend_clips")
    assert await store.for_creator("riverbend_clips") is not None
    assert await store.for_creator("Wren Ashdown") is not None
    assert await store.for_creator("riverbend") is None
    assert set(await store.creators_with_art()) == {"riverbend_clips", "Wren Ashdown"}
