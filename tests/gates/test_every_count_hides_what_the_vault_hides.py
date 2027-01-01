# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sift.kernel.access.repository.entities import CARD_TABS
from sift.kernel.config import get_settings
from sift.kernel.http import CSRF_HEADER_NAME, SESSION_COOKIE_NAME
from sift.kernel.wiring import QUEUE, part_of_app
from sift.main import create_app
from sift.testing.auth import establish_session, hide_for_caller
from sift.testing.jobs import seed_job
from sift.testing.library import (
    attach_person,
    attach_tag,
    attach_username,
    seed_asset,
    seed_collection,
    seed_loop,
    seed_person,
    seed_photo_set,
    seed_root,
    seed_site,
    seed_song,
    seed_tag,
    seed_username,
    write_rows,
)
from sift.testing.settings import set_app_setting

pytestmark = [pytest.mark.gate]

PASSWORD = "A-Counted-Vault-Passw0rd!"

A_ROOT = "01KZCNTDR00T00000000000000"
A_FOLDER = "01KZCNTDF07DER000000000000"
OPEN_FILE = "01KZCNTD0PENF17E0000000000"
SHUT_FILE = "01KZCNTDSHVTF17E0000000000"
SUBJECT = "01KZCNTDSVBJECT00000000000"
PARTNER = "01KZCNTDPARTNER00000000000"
UNNAMED = "01KZCNTDVNNAMED00000000000"
A_TAG = "01KZCNTDTAG000000000000000"
SHUT_TAG = "01KZCNTDSHVTTAG00000000000"
OPEN_MARK = "01KZCNTD0PENMARK0000000000"
SHUT_MARK = "01KZCNTDSHVTMARK0000000000"
MARK_TAG = "01KZCNTDMARKTAG00000000000"
A_COLLECTION = "01KZCNTDC077ECT10N00000000"
A_PHOTO_SET = "01KZCNTDPH0T0SET0000000000"
A_SONG = "01KZCNTDS0NG00000000000000"
A_SITE = "01KZCNTDP7ATF0RM0000000000"
A_USERNAME = "01KZCNTDACC0VNT00000000000"
HER_USERNAME = "01KZCNTDHERACC0VNT00000000"

SUBJECT_NAME = "Elina Sorrel"
PARTNER_NAME = "Halla Nordquist"
UNNAMED_NAME = "Bryn Calloway"
TAG_NAME = "seeded mark"
SHUT_TAG_NAME = "sealed mark"
MARK_TAG_NAME = "cut moment"
COLLECTION_NAME = "seeded album"
PHOTO_SET_NAME = "seeded sheet"
SONG_NAME = "seeded tune"
SITE_NAME = "seeded site"
USERNAME_NAME = "seeded_username"
HER_USERNAME_NAME = "seeded_her_username"

_ALSO_IN_COLLECTION = (
    "INSERT OR IGNORE INTO collection_items (collection_id, asset_id, added_at) VALUES (?, ?, 0)"
)
_ALSO_IN_PHOTO_SET = (
    "INSERT OR IGNORE INTO photo_set_items (photo_set_id, asset_id, position, added_at)"
    " VALUES (?, ?, 1, 0)"
)
_ALSO_ON_SONG = (
    "INSERT OR IGNORE INTO song_files (asset_id, song_id, source, added_at) VALUES (?, ?, NULL, 0)"
)

_MARK_TAGGED = "INSERT INTO loop_tags (loop_id, tag_id) VALUES (?, ?)"

_A_FACE = (
    "INSERT INTO face_tracks (id, asset_id, started_ms, ended_ms, seen_in, quality, person_id,"
    " confidence, attribution, attributed_at, created_at) VALUES (?, ?, 0, 0, 1, 1.0, ?, 0.9, ?, 1, 0)"
)
OPEN_FACE = "01KZCNTDFACE0PEN0000000000"
SHUT_FACE = "01KZCNTDFACESHVT0000000000"
AGREED_FACE = "01KZCNTDFACEAGREED00000000"

_GAVE_UP = (
    "INSERT INTO file_verdicts (asset_id, product, code, reason, transient, at)"
    " VALUES (?, 'thumbnails', 'not_decodable', 'seeded', 0, 1)"
)

_USERNAME_BELONGS_TO = "UPDATE usernames SET person_id = ? WHERE id = ?"


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[FastAPI]:
    monkeypatch.setenv("SIFT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SIFT_CACHE_DIR", str(tmp_path / "cache"))
    get_settings.cache_clear()
    yield create_app()
    get_settings.cache_clear()


@pytest.fixture
def client(app: FastAPI, tmp_path: Path) -> Iterator[TestClient]:
    with TestClient(app) as running:
        db_path = Path(running.app.state.database.path)  # type: ignore[attr-defined]
        cache_dir = Path(running.app.state.settings.cache_dir)  # type: ignore[attr-defined]
        library = tmp_path / "library"
        seed_root(db_path, A_ROOT, folder_id=A_FOLDER, path=library)
        for asset_id, filename in ((OPEN_FILE, "open.mp4"), (SHUT_FILE, "shut.mp4")):
            seed_asset(
                db_path,
                asset_id,
                root_id=A_ROOT,
                folder_id=A_FOLDER,
                root_path=library,
                cache_dir=cache_dir,
                filename=filename,
            )
        seed_person(db_path, SUBJECT, SUBJECT_NAME)
        seed_person(db_path, PARTNER, PARTNER_NAME)
        seed_person(db_path, UNNAMED, UNNAMED_NAME)
        seed_tag(db_path, A_TAG, TAG_NAME)
        seed_tag(db_path, SHUT_TAG, SHUT_TAG_NAME)
        seed_tag(db_path, MARK_TAG, MARK_TAG_NAME)
        seed_site(db_path, A_SITE, SITE_NAME)
        seed_username(db_path, A_USERNAME, A_SITE, USERNAME_NAME)
        seed_username(db_path, HER_USERNAME, A_SITE, HER_USERNAME_NAME)
        seed_collection(db_path, A_COLLECTION, COLLECTION_NAME, holding=OPEN_FILE)
        seed_photo_set(db_path, A_PHOTO_SET, PHOTO_SET_NAME, holding=OPEN_FILE)
        seed_song(db_path, A_SONG, SONG_NAME, holding=OPEN_FILE)
        write_rows(
            db_path,
            [
                (_ALSO_IN_COLLECTION, (A_COLLECTION, SHUT_FILE)),
                (_ALSO_IN_PHOTO_SET, (A_PHOTO_SET, SHUT_FILE)),
                (_ALSO_ON_SONG, (SHUT_FILE, A_SONG)),
                (_USERNAME_BELONGS_TO, (UNNAMED, HER_USERNAME)),
                (_A_FACE, (OPEN_FACE, OPEN_FILE, SUBJECT, "matched")),
                (_A_FACE, (SHUT_FACE, SHUT_FILE, SUBJECT, "matched")),
                (_A_FACE, (AGREED_FACE, OPEN_FILE, SUBJECT, "confirmed")),
                (_GAVE_UP, (OPEN_FILE,)),
                (_GAVE_UP, (SHUT_FILE,)),
            ],
        )
        set_app_setting(db_path, "faces.enabled", "true")
        seed_loop(db_path, OPEN_MARK, OPEN_FILE)
        seed_loop(db_path, SHUT_MARK, SHUT_FILE)
        write_rows(
            db_path,
            [
                (_MARK_TAGGED, (OPEN_MARK, MARK_TAG)),
                (_MARK_TAGGED, (SHUT_MARK, MARK_TAG)),
                (_MARK_TAGGED, (OPEN_MARK, A_TAG)),
                (_MARK_TAGGED, (SHUT_MARK, A_TAG)),
            ],
        )
        for asset_id in (OPEN_FILE, SHUT_FILE):
            for person_id in (SUBJECT, PARTNER):
                attach_person(db_path, asset_id, person_id)
            attach_tag(db_path, asset_id, A_TAG)
            attach_username(db_path, asset_id, A_USERNAME)
            attach_username(db_path, asset_id, HER_USERNAME)
        attach_person(db_path, SHUT_FILE, UNNAMED)
        attach_tag(db_path, SHUT_FILE, SHUT_TAG)

        user_id, token, csrf = establish_session(
            db_path, role="admin", username="counted-admin", password=PASSWORD
        )
        running.cookies.set(SESSION_COOKIE_NAME, token)
        running.headers[CSRF_HEADER_NAME] = csrf
        assert user_id
        hide_for_caller(running, "asset", SHUT_FILE)
        hide_for_caller(running, "person", UNNAMED)
        yield running


def _json(client: TestClient, path: str) -> Any:
    answer = client.get(path)
    assert answer.status_code == 200, f"{path} answered {answer.status_code}"
    return answer.json()


def _row(rows: list[dict[str, Any]], key: str, value: str) -> dict[str, Any]:
    for row in rows:
        if row.get(key) == value:
            return row
    return {}


@dataclass(frozen=True, slots=True)
class Drawn:
    what: str
    where: str
    number: Callable[[TestClient], int]
    listing: Callable[[TestClient], int]


_PAGE = "limit=200"


def _files_where(query: str) -> Callable[[TestClient], int]:
    return lambda client: len(_json(client, f"/api/assets?{query}&{_PAGE}")["items"])


COUNTS: tuple[Drawn, ...] = (
    Drawn(
        what="the number on a person's card, on the People wall",
        where="`whole` in _VISIBLE_PEOPLE (repository/entities.py)",
        number=lambda client: _row(
            _json(client, f"/api/people?prefix={SUBJECT_NAME}&{_PAGE}")["items"], "id", SUBJECT
        ).get("asset_count", 0),
        listing=_files_where(f"people={SUBJECT_NAME}"),
    ),
    Drawn(
        what="the number on a card of the Seen with tab",
        where="`counted` in _VISIBLE_PEOPLE (repository/wall_people.py), asked for by `count` (slices/people/router_people.py)",
        number=lambda client: _row(
            _json(client, f"/api/people?with_person={SUBJECT}&count=narrowed&{_PAGE}")["items"],
            "id",
            PARTNER,
        ).get("asset_count", 0),
        listing=_files_where(f"people={SUBJECT_NAME}&people={PARTNER_NAME}"),
    ),
    Drawn(
        what="the number on a concealed person's card",
        where="`:reveal_named` in _VISIBLE_PEOPLE: the row goes, so the number must be nought",
        number=lambda client: _row(
            _json(client, f"/api/people?prefix={UNNAMED_NAME}&{_PAGE}")["items"], "id", UNNAMED
        ).get("asset_count", 0),
        listing=lambda client: 0,
    ),
    Drawn(
        what="the number on a tag's card",
        where="`whole` in _VISIBLE_TAGS (repository/entities.py)",
        number=lambda client: _row(_json(client, f"/api/tags?{_PAGE}")["items"], "id", A_TAG).get(
            "asset_count", 0
        ),
        listing=_files_where(f"tags={TAG_NAME}"),
    ),
    Drawn(
        what="the number on a collection's card",
        where="`whole` in _VISIBLE_COLLECTIONS (repository/entities.py)",
        number=lambda client: _row(
            _json(client, f"/api/collections?{_PAGE}")["items"], "id", A_COLLECTION
        ).get("item_count", 0),
        listing=_files_where(f"collections={COLLECTION_NAME}"),
    ),
    Drawn(
        what="the number on a Photo Set's card",
        where="`whole` in _VISIBLE_PHOTO_SETS (repository/entities.py)",
        number=lambda client: _row(
            _json(client, f"/api/photo-sets?{_PAGE}")["items"], "id", A_PHOTO_SET
        ).get("item_count", 0),
        listing=_files_where(f"photo_sets={PHOTO_SET_NAME}"),
    ),
    Drawn(
        what="the number on a song's card",
        where="`whole` in _VISIBLE_SONGS (repository/entities.py)",
        number=lambda client: _row(_json(client, f"/api/songs?{_PAGE}")["items"], "id", A_SONG).get(
            "item_count", 0
        ),
        listing=_files_where(f"songs={A_SONG}"),
    ),
    Drawn(
        what="the files on a Site's card",
        where="`whole` in _VISIBLE_SITES (repository/entities.py)",
        number=lambda client: _row(_json(client, f"/api/sites?{_PAGE}")["items"], "id", A_SITE).get(
            "asset_count", 0
        ),
        listing=_files_where(f"sites={SITE_NAME}"),
    ),
    Drawn(
        what="the people on a Site's card",
        where="the site card's People cell, `_CARD_COUNTS` (repository/entities.py)",
        number=lambda client: _row(_json(client, f"/api/sites?{_PAGE}")["items"], "id", A_SITE).get(
            "people_count", 0
        ),
        listing=lambda client: len(_json(client, f"/api/people?site={A_SITE}&{_PAGE}")["items"]),
    ),
    Drawn(
        what="the number on a username's card",
        where="`whole` in _VISIBLE_USERNAMES (repository/entities.py)",
        number=lambda client: _row(
            _json(client, f"/api/usernames?{_PAGE}")["items"], "id", A_USERNAME
        ).get("asset_count", 0),
        listing=lambda client: len(
            _json(client, f"/api/assets?username={A_USERNAME}&{_PAGE}")["items"]
        ),
    ),
    Drawn(
        what="a concealed person's name, on the username that belongs to them",
        where="`:reveal_named` on `pe.name` in _VISIBLE_USERNAMES (repository/entities.py)",
        number=lambda client: sum(
            1
            for row in _json(client, f"/api/usernames?{_PAGE}")["items"]
            if row.get("person_name") == UNNAMED_NAME or row.get("person_id") == UNNAMED
        ),
        listing=lambda client: 0,
    ),
    Drawn(
        what="Files, on a person's tab strip",
        where="visible_assets, at limit=1 (slices/related/router.py)",
        number=lambda client: _json(client, f"/api/related/person/{SUBJECT}")["files"],
        listing=_files_where(f"people={SUBJECT_NAME}"),
    ),
    Drawn(
        what="Tags, on a person's tab strip",
        where="list_tags, at limit=1 (slices/related/router.py)",
        number=lambda client: _json(client, f"/api/related/person/{SUBJECT}")["tags"],
        listing=lambda client: len(_json(client, f"/api/tags?person={SUBJECT}&{_PAGE}")["items"]),
    ),
    Drawn(
        what="Collections, on a person's tab strip",
        where="list_collections, at limit=1 (slices/related/router.py)",
        number=lambda client: _json(client, f"/api/related/person/{SUBJECT}")["collections"],
        listing=lambda client: len(
            _json(client, f"/api/collections?person={SUBJECT}&{_PAGE}")["items"]
        ),
    ),
    Drawn(
        what="Photo Sets, on a person's tab strip",
        where="list_photo_sets, at limit=1 (slices/related/router.py)",
        number=lambda client: _json(client, f"/api/related/person/{SUBJECT}")["photo_sets"],
        listing=lambda client: len(
            _json(client, f"/api/photo-sets?person={SUBJECT}&{_PAGE}")["items"]
        ),
    ),
    Drawn(
        what="Sites, on a person's tab strip",
        where="list_sites, at limit=1 (slices/related/router.py)",
        number=lambda client: _json(client, f"/api/related/person/{SUBJECT}")["sites"],
        listing=lambda client: len(_json(client, f"/api/sites?person={SUBJECT}&{_PAGE}")["items"]),
    ),
    Drawn(
        what="Seen with, on a person's tab strip",
        where="`_people` (slices/related/router.py)",
        number=lambda client: _json(client, f"/api/related/person/{SUBJECT}")["people"],
        listing=lambda client: len(
            _json(client, f"/api/people?with_person={SUBJECT}&{_PAGE}")["items"]
        ),
    ),
    Drawn(
        what="a facet row under the grid's People dimension",
        where="facet_query (repository/assets.py)",
        number=lambda client: _row(
            _json(client, "/api/assets/facets?facet=people")["values"], "label", SUBJECT_NAME
        ).get("count", 0),
        listing=_files_where(f"people={SUBJECT}"),
    ),
    Drawn(
        what="the faces on a person's card, on People Sift can recognize",
        where="Store.face_bands, over viewer_entity_counts kind face_band (slices/faces)",
        number=lambda client: _row(
            _json(client, f"/api/faces/identified/people?{_PAGE}")["people"], "person_id", SUBJECT
        ).get("size", 0),
        listing=lambda client: len(
            _json(client, f"/api/faces/identified/people/{SUBJECT}?{_PAGE}")["items"]
        ),
    ),
    Drawn(
        what="the faces Sift matched on its own, on the same card",
        where="Store.face_bands, the 'matched' band (slices/faces)",
        number=lambda client: _row(
            _json(client, f"/api/faces/identified/people?{_PAGE}")["people"], "person_id", SUBJECT
        ).get("matched", 0),
        listing=lambda client: len(
            _json(client, f"/api/faces/identified/people/{SUBJECT}?attribution=matched&{_PAGE}")[
                "items"
            ]
        ),
    ),
    Drawn(
        what="the files a product gave up on, on the Importing pane",
        where="`_left_out_count` (slices/importing/router.py), Repository.count_visible",
        number=lambda client: _row(
            _json(client, "/api/importing/build")["rows"], "key", "thumbnails"
        ).get("cannot", 0),
        listing=_files_where("left_out=thumbnails"),
    ),
)


_CARDS = (
    ("person", f"/api/people?prefix={SUBJECT_NAME}&{_PAGE}", SUBJECT, "person"),
    ("tag", f"/api/tags?{_PAGE}", A_TAG, "tag"),
    ("tag", f"/api/tags?{_PAGE}", SHUT_TAG, "tag"),
    ("tag", f"/api/tags?{_PAGE}", MARK_TAG, "tag"),
    ("site", f"/api/sites?{_PAGE}", A_SITE, "site"),
    ("collection", f"/api/collections?{_PAGE}", A_COLLECTION, "collection"),
    ("photo_set", f"/api/photo-sets?{_PAGE}", A_PHOTO_SET, "photo_set"),
    ("song", f"/api/songs?{_PAGE}", A_SONG, "song"),
)

_WALL_OF_TAB = {
    "photo_sets": "/api/photo-sets",
    "loops": "/api/loops",
    "tags": "/api/tags",
    "sites": "/api/sites",
    "sites_within": "/api/sites",
    "collections": "/api/collections",
    "people": "/api/people",
    "songs": "/api/songs",
}


def _card_cells(client: TestClient, wall: str, object_id: str) -> dict[str, int]:
    return dict(_row(_json(client, wall)["items"], "id", object_id).get("counts") or {})


def _card_cell(wall: str, object_id: str, tab: str) -> Callable[[TestClient], int]:
    return lambda client: _card_cells(client, wall, object_id).get(tab, -1)


def _related_wall(tab: str, word: str, object_id: str) -> Callable[[TestClient], int]:
    asked = "parent" if tab == "sites_within" else word
    return lambda client: len(
        _json(client, f"{_WALL_OF_TAB[tab]}?{asked}={object_id}&{_PAGE}")["items"]
    )


COUNTS = COUNTS + tuple(
    Drawn(
        what=f"the {tab} cell on a {kind}'s card",
        where=(
            "_CARD_COUNTS (repository/entities.py), over viewer_pair_counts and the partner"
            " totals they keep, viewer_partner_counts (visibility.py)"
        ),
        number=_card_cell(wall, object_id, tab),
        listing=_related_wall(tab, word, object_id),
    )
    for kind, wall, object_id, word in _CARDS
    for tab in CARD_TABS[kind]
)


def _size_of(client: TestClient, asset_id: str) -> int:
    return int(_json(client, f"/api/assets/{asset_id}")["size_bytes"] or 0)


def _bytes_where(query: str) -> Callable[[TestClient], int]:
    return lambda client: sum(
        _size_of(client, one["id"])
        for one in _json(client, f"/api/assets?{query}&{_PAGE}")["items"]
    )


def _card_size(wall: str, key: str, value: str) -> Callable[[TestClient], int]:
    return lambda client: int(
        _row(_json(client, f"{wall}{_PAGE}")["items"], key, value).get("size_bytes") or 0
    )


SIZES: tuple[Drawn, ...] = (
    Drawn(
        what="the size on a person's card, on the People wall",
        where="`whole` in _VISIBLE_PEOPLE, off viewer_entity_counts (repository/entities.py)",
        number=_card_size(f"/api/people?prefix={SUBJECT_NAME}&", "id", SUBJECT),
        listing=_bytes_where(f"people={SUBJECT_NAME}"),
    ),
    Drawn(
        what="the size on a card of the Seen with tab",
        where="`counted` in _VISIBLE_PEOPLE (repository/wall_people.py), asked for by `count` (slices/people/router_people.py)",
        number=_card_size(f"/api/people?with_person={SUBJECT}&count=narrowed&", "id", PARTNER),
        listing=_bytes_where(f"people={SUBJECT_NAME}&people={PARTNER_NAME}"),
    ),
    Drawn(
        what="the size on a tag's card",
        where="`whole` in _VISIBLE_TAGS (repository/entities.py)",
        number=_card_size("/api/tags?", "id", A_TAG),
        listing=_bytes_where(f"tags={TAG_NAME}"),
    ),
    Drawn(
        what="the size on a collection's card",
        where="`whole` in _VISIBLE_COLLECTIONS (repository/entities.py)",
        number=_card_size("/api/collections?", "id", A_COLLECTION),
        listing=_bytes_where(f"collections={COLLECTION_NAME}"),
    ),
    Drawn(
        what="the size on a Photo Set's card",
        where="`whole` in _VISIBLE_PHOTO_SETS (repository/entities.py)",
        number=_card_size("/api/photo-sets?", "id", A_PHOTO_SET),
        listing=_bytes_where(f"photo_sets={PHOTO_SET_NAME}"),
    ),
    Drawn(
        what="the size on a song's card",
        where="`whole` in _VISIBLE_SONGS (repository/entities.py)",
        number=_card_size("/api/songs?", "id", A_SONG),
        listing=_bytes_where(f"songs={A_SONG}"),
    ),
    Drawn(
        what="the size on a Site's card",
        where="`whole` in _VISIBLE_SITES (repository/entities.py)",
        number=_card_size("/api/sites?", "id", A_SITE),
        listing=_bytes_where(f"sites={SITE_NAME}"),
    ),
    Drawn(
        what="the size on a username's card",
        where="`whole` in _VISIBLE_USERNAMES (repository/entities.py)",
        number=_card_size("/api/usernames?", "id", A_USERNAME),
        listing=_bytes_where(f"username={A_USERNAME}"),
    ),
    Drawn(
        what="the size beside Files, on a person's tab strip and hover card",
        where="visible_assets, at limit=1 (slices/related/router.py)",
        number=lambda client: int(_json(client, f"/api/related/person/{SUBJECT}")["files_bytes"]),
        listing=_bytes_where(f"people={SUBJECT_NAME}"),
    ),
    Drawn(
        what="the size beside Browse's own count",
        where="viewer_stats, read by visible_assets (repository/store.py)",
        number=lambda client: int(_json(client, f"/api/assets?{_PAGE}")["total_bytes"]),
        listing=lambda client: sum(
            _size_of(client, one["id"]) for one in _json(client, f"/api/assets?{_PAGE}")["items"]
        ),
    ),
    Drawn(
        what="the size beside a narrowed Browse's count",
        where="assets_count_query (repository/assets.py)",
        number=lambda client: int(
            _json(client, f"/api/assets?tags={TAG_NAME}&{_PAGE}")["total_bytes"]
        ),
        listing=_bytes_where(f"tags={TAG_NAME}"),
    ),
)


def test_every_card_carries_its_cells(client: TestClient) -> None:
    for kind, wall, object_id, _word in _CARDS:
        assert set(_card_cells(client, wall, object_id)) == set(CARD_TABS[kind]), kind


def _disagreements(client: TestClient) -> list[str]:
    return [
        f"{drawn.what}: the screen says {number}, the list holds {held} ({drawn.where})"
        for drawn in (*COUNTS, *SIZES)
        for number, held in [(drawn.number(client), drawn.listing(client))]
        if number != held
    ]


def test_a_locked_vault_takes_a_concealed_file_out_of_every_count(client: TestClient) -> None:
    assert _disagreements(client) == []


def test_a_locked_vault_counts_what_a_placeholder_shows(client: TestClient) -> None:
    applied = client.put("/api/settings", json={"values": {"vault.concealment": "placeholder"}})
    assert applied.status_code == 204, "the concealment mode could not be set"
    assert _disagreements(client) == []


def test_every_size_is_said_and_is_the_open_files_alone(client: TestClient) -> None:
    shown = _json(client, f"/api/assets?{_PAGE}")["items"]
    assert [file["id"] for file in shown] == [OPEN_FILE]
    one = _size_of(client, OPEN_FILE)
    assert one > 0
    said = {drawn.what: drawn.number(client) for drawn in SIZES}
    assert said == dict.fromkeys(said, one), said


COVERS = (
    ("a tag's card", "/api/tags?limit=200", "items", A_TAG),
    ("a Site's card", "/api/sites?limit=200", "items", A_SITE),
    ("a person's card", f"/api/people?prefix={SUBJECT_NAME}&limit=200", "items", SUBJECT),
    ("a collection's card", "/api/collections?limit=200", "items", A_COLLECTION),
    ("a Photo Set's card", "/api/photo-sets?limit=200", "items", A_PHOTO_SET),
    ("a song's card", "/api/songs?limit=200", "items", A_SONG),
)

_COVERS_ONTO = (
    "UPDATE tags SET cover_asset_id = ? WHERE id = ?",
    "UPDATE sites SET cover_asset_id = ? WHERE id = ?",
    "UPDATE people SET cover_asset_id = ? WHERE id = ?",
    "UPDATE collections SET cover_asset_id = ? WHERE id = ?",
    "UPDATE photo_sets SET cover_asset_id = ? WHERE id = ?",
    "UPDATE songs SET cover_asset_id = ? WHERE id = ?",
)


def test_no_card_wears_a_concealed_file_as_its_picture(client: TestClient) -> None:
    applied = client.put("/api/settings", json={"values": {"vault.concealment": "placeholder"}})
    assert applied.status_code == 204, "the concealment mode could not be set"
    db_path = Path(client.app.state.database.path)  # type: ignore[attr-defined]
    write_rows(
        db_path,
        [
            (statement, (SHUT_FILE, object_id))
            for statement, (_what, _path, _key, object_id) in zip(_COVERS_ONTO, COVERS, strict=True)
        ],
    )
    wearing = [
        what
        for what, path, key, object_id in COVERS
        if _row(_json(client, path)[key], "id", object_id).get("cover_asset_id") == SHUT_FILE
    ]
    assert wearing == [], (
        f"{wearing} name a file in a locked vault as their picture. A card cannot draw a lock, so "
        f"what the screen gets is an address that answers 404. Gate the cover on `:reveal_named`, "
        f"which is the flag the walls that do not do this already read."
    )


_A_REFERENCE = (
    "INSERT INTO face_references (id, person_id, crop_digest, embedding, quality, origin,"
    " recognizer, created_at) VALUES (?, ?, ?, x'00', 1.0, 'added', 'seeded', 0)"
)
_A_DECISION = (
    "INSERT INTO workbench_decisions (id, queue, title, detail, payload, decided_at, verb,"
    " actor_kind, object_kind, object_id) VALUES (?, 'identified', ?, ?, '{}', ?, 'linked', 'sift',"
    " 'person', ?)"
)
_ABOUT = "INSERT INTO workbench_decision_subjects (decision_id, kind, subject_id) VALUES (?, ?, ?)"
OPEN_DECISION = "01KZCNTDDEC1S10N0PEN000000"
SHUT_DECISION = "01KZCNTDDEC1S10NSHVT000000"
NAMED_DECISION = "01KZCNTDDEC1S10NNAMED00000"
OPEN_JOB = "01KZCNTDJ0B0PEN00000000000"
SHUT_JOB = "01KZCNTDJ0BSHVT00000000000"


@pytest.mark.parametrize("mode", ["fully_gone", "placeholder"])
def test_no_admin_screen_names_what_a_shut_vault_holds_back(client: TestClient, mode: str) -> None:
    applied = client.put("/api/settings", json={"values": {"vault.concealment": mode}})
    assert applied.status_code == 204, "the concealment mode could not be set"
    db_path = Path(client.app.state.database.path)  # type: ignore[attr-defined]
    write_rows(
        db_path,
        [
            (_A_REFERENCE, ("01KZCNTDREF0PEN00000000000", SUBJECT, "open-digest")),
            (_A_REFERENCE, ("01KZCNTDREFSHVT00000000000", UNNAMED, "shut-digest")),
            (
                _A_DECISION,
                (OPEN_DECISION, f"Recognized as {SUBJECT_NAME}", "in open.mp4", 3, SUBJECT),
            ),
            (_ABOUT, (OPEN_DECISION, "asset", OPEN_FILE)),
            (
                _A_DECISION,
                (SHUT_DECISION, "Recognized in the sealed reel", "in shut.mp4", 2, PARTNER),
            ),
            (_ABOUT, (SHUT_DECISION, "asset", SHUT_FILE)),
            (_A_DECISION, (NAMED_DECISION, f"Recognized as {UNNAMED_NAME}", "", 1, UNNAMED)),
        ],
    )
    seed_job(db_path, OPEN_JOB, state="done", job_type="thumbnail", payload={"asset_id": OPEN_FILE})
    seed_job(db_path, SHUT_JOB, state="done", job_type="thumbnail", payload={"asset_id": SHUT_FILE})
    queue = part_of_app(client.app, QUEUE)  # type: ignore[arg-type]
    client.portal.call(queue.prune_settled)  # type: ignore[union-attr]

    piles = [one["name"] for one in client.get("/api/workbench").json()["queues"]]
    assert piles

    screens = {
        "People Sift can recognize": client.get("/api/faces/known").text,
        "the reference counts": client.get("/api/faces/references/strength").text,
        "the board": client.get("/api/workbench", params={"only": piles}).text,
        "the decisions record": client.get("/api/ledger", params={"decisions": "true"}).text,
        "the task list": client.get("/api/jobs?limit=200&type=thumbnail").text,
    }
    held_back = (UNNAMED_NAME, "sealed reel", "shut.mp4", SHUT_FILE, UNNAMED)
    leaks = [(where, one) for where, text in screens.items() for one in held_back if one in text]
    assert leaks == [], f"a shut vault is named on an admin screen: {leaks}"

    assert SUBJECT_NAME in screens["People Sift can recognize"]
    assert SUBJECT in screens["the reference counts"]
    assert SUBJECT_NAME in screens["the decisions record"]
    assert "open.mp4" in screens["the task list"]
