# SPDX-License-Identifier: AGPL-3.0-or-later
"""A guest is told a name only where it is on something shared with them.

A library where every name below is on private files only, beside a person whose other files ARE
shared, two guests and an admin. Every GET a guest may call (`MATRIX`), with each value of its
enumerated parameters and a probe typed into its boxes, is asked as a guest, and no answer may hold
one of the names. Then the admin and the first guest act, and the second guest's answers must be
what they were, but for the fields `MOVES_ANYWAY` lists with why.
"""

from __future__ import annotations

import json
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from sift.kernel import changes
from sift.kernel.access.entity_facets import ADMIN_ENTITY_FACETS, ENTITY_FACETS
from sift.kernel.access.repository.asset_facets import ADMIN_FACETS, FACETS, FACETS_RENAMED
from sift.kernel.audience import Audience
from sift.kernel.changes import About
from sift.kernel.http import CSRF_HEADER_NAME, SESSION_COOKIE_NAME
from sift.slices.search.filter_facets import SUGGESTED_FIELDS
from sift.testing.auth import establish_session
from sift.testing.authz import booted
from sift.testing.library import (
    attach_person,
    attach_tag,
    attach_username,
    seed_asset,
    seed_collection,
    seed_folder,
    seed_loop,
    seed_person,
    seed_photo_set,
    seed_root,
    seed_site,
    seed_song,
    seed_tag,
    seed_username,
    share_folder,
    write_rows,
)
from tests.gates.authz.seeds import Policy
from tests.gates.test_authz_matrix import MATRIX, fill

pytestmark = [pytest.mark.gate, pytest.mark.integration]

ROOT = "01HXQ000000000000000000R01"
TOP = "01HXQ000000000000000000F01"
SHARED_FOLDER = "01HXQ000000000000000000F02"
PRIVATE_FOLDER = "01HXQ000000000000000000F03"
COPY_FOLDER = "01HXQ000000000000000000F04"
LONELY_FOLDER = "01HXQ000000000000000000F05"
SHARED = "01HXQ000000000000000000A10"
PRIVATE = "01HXQ000000000000000000A20"
LONELY = "01HXQ000000000000000000A30"
PERSON = "01HXQ000000000000000000P01"
PRIVATE_PERSON = "01HXQ000000000000000000P02"
SITE = "01HXQ000000000000000000S01"
PRIVATE_SITE = "01HXQ000000000000000000S02"
USERNAME = "01HXQ000000000000000000U01"
PRIVATE_USERNAME = "01HXQ000000000000000000U02"
TAG = "01HXQ000000000000000000T01"
PRIVATE_TAG = "01HXQ000000000000000000T02"
COLLECTION = "01HXQ000000000000000000C01"
PRIVATE_COLLECTION = "01HXQ000000000000000000C02"
PHOTO_SET = "01HXQ000000000000000000E01"
PRIVATE_PHOTO_SET = "01HXQ000000000000000000E02"
SONG = "01HXQ000000000000000000M01"
PRIVATE_SONG = "01HXQ000000000000000000M02"
LOOP = "01HXQ000000000000000000L01"

#: Each name a guest may not be told, all on private files only.
MARKERS = (
    "zqfolderprivate",
    "zqcopyplace",
    "zqfolderlonely",
    "zqcopyname",
    "zqfileprivate",
    "zqpersonprivate",
    "zqsiteprivate",
    "zqusernameprivate",
    "zqtagprivate",
    "zqcollectionprivate",
    "zqphotosetprivate",
    "zqsongprivate",
)

#: What a guest IS told, so a library a guest sees nothing of cannot pass.
SHOWN = ("openperson", "openclip")

#: The ids a route's path names, for a thing of this library the guests are shown.
IDS = {
    "asset_id": SHARED,
    "person_id": PERSON,
    "site_id": SITE,
    "username_id": USERNAME,
    "tag_id": TAG,
    "collection_id": COLLECTION,
    "photo_set_id": PHOTO_SET,
    "song_id": SONG,
    "loop_id": LOOP,
    "folder_id": SHARED_FOLDER,
}

#: The text typed into a box: the start every marker shares.
PROBE = "zq"
_TYPED = frozenset({"q", "prefix", "match", "term", "query", "text"})

#: The routes whose `facet` names one column of a wall, by the wall's own subject.
_ENTITY_WALLS = {
    "/api/people/facets": "person",
    "/api/sites/facets": "site",
    "/api/tags/facets": "tag",
    "/api/collections/facets": "collection",
    "/api/photo-sets/facets": "photo_set",
    "/api/songs/facets": "song",
}

#: Fields of an answer that move for a reason other than another User's act, and why.
MOVES_ANYWAY: dict[str, str] = {
    "now": "the clock",
    "server_time": "the clock",
    "seconds_ago": "the clock: since the asker gave their own password",
}

#: Answers that move by design whoever acts, and why.
ANSWERS_THAT_MOVE = {"/api/assets/random": "a file drawn at random"}


def _seed(db_path: Path, tmp_path: Path) -> None:
    library, cache = tmp_path / "library", tmp_path / "cache"
    seed_root(db_path, ROOT, folder_id=TOP, path=library)
    for folder, place in (
        (SHARED_FOLDER, "sharedplace"),
        (PRIVATE_FOLDER, "zqfolderprivate"),
        (COPY_FOLDER, "zqcopyplace"),
        (LONELY_FOLDER, "zqfolderlonely"),
    ):
        seed_folder(db_path, folder, root_id=ROOT, parent_id=TOP, rel_path=place)
    for asset, folder, name in (
        (SHARED, SHARED_FOLDER, "sharedplace/openclip.mp4"),
        (PRIVATE, PRIVATE_FOLDER, "zqfolderprivate/zqfileprivate.mp4"),
        (LONELY, LONELY_FOLDER, "zqfolderlonely/lonelyclip.mp4"),
    ):
        seed_asset(
            db_path,
            asset,
            root_id=ROOT,
            folder_id=folder,
            root_path=library,
            cache_dir=cache,
            filename=name.rsplit("/", 1)[1],
            rel_path=name,
        )
    seed_person(db_path, PERSON, "Openperson")
    seed_person(db_path, PRIVATE_PERSON, "Zqpersonprivate")
    seed_site(db_path, SITE, "opensite")
    seed_site(db_path, PRIVATE_SITE, "zqsiteprivate")
    seed_username(db_path, USERNAME, SITE, "openuser")
    seed_username(db_path, PRIVATE_USERNAME, PRIVATE_SITE, "zqusernameprivate")
    seed_tag(db_path, TAG, "opentag")
    seed_tag(db_path, PRIVATE_TAG, "zqtagprivate")
    seed_collection(db_path, COLLECTION, "opencollection", holding=SHARED)
    seed_collection(db_path, PRIVATE_COLLECTION, "zqcollectionprivate", holding=PRIVATE)
    seed_photo_set(db_path, PHOTO_SET, "openphotoset", holding=SHARED)
    seed_photo_set(db_path, PRIVATE_PHOTO_SET, "zqphotosetprivate", holding=PRIVATE)
    seed_song(db_path, SONG, "opensong", holding=SHARED)
    seed_song(db_path, PRIVATE_SONG, "zqsongprivate", holding=PRIVATE)
    seed_loop(db_path, LOOP, SHARED, name="openloop")
    for asset in (SHARED, PRIVATE):
        attach_person(db_path, asset, PERSON)
    attach_person(db_path, PRIVATE, PRIVATE_PERSON)
    attach_username(db_path, SHARED, USERNAME)
    attach_username(db_path, PRIVATE, PRIVATE_USERNAME)
    attach_tag(db_path, SHARED, TAG)
    attach_tag(db_path, PRIVATE, PRIVATE_TAG)
    write_rows(
        db_path,
        [
            # The private username and tag on the person, Site and things the guests ARE shown.
            (
                "UPDATE usernames SET person_id = ? WHERE id IN (?, ?)",
                (PERSON, USERNAME, PRIVATE_USERNAME),
            ),
            (
                "INSERT INTO person_tags (person_id, tag_id, added_at) VALUES (?, ?, 0)",
                (PERSON, PRIVATE_TAG),
            ),
            (
                "INSERT INTO site_tags (site_id, tag_id, added_at) VALUES (?, ?, 0)",
                (SITE, PRIVATE_TAG),
            ),
            (
                "INSERT INTO collection_tags (collection_id, tag_id, added_at) VALUES (?, ?, 0)",
                (COLLECTION, PRIVATE_TAG),
            ),
            (
                "INSERT INTO photo_set_tags (photo_set_id, tag_id) VALUES (?, ?)",
                (PHOTO_SET, PRIVATE_TAG),
            ),
            ("INSERT INTO loop_tags (loop_id, tag_id) VALUES (?, ?)", (LOOP, PRIVATE_TAG)),
            # A second copy of the shared file, in a folder nobody shared, under another name.
            (
                "INSERT INTO asset_locations (id, asset_id, root_id, folder_id, rel_path, filename,"
                " first_seen_at, last_seen_at) VALUES (?, ?, ?, ?, ?, ?, 5, 5)",
                (
                    "01HXQ000000000000000000X01",
                    SHARED,
                    ROOT,
                    COPY_FOLDER,
                    "zqcopyplace/zqcopyname.mp4",
                    "zqcopyname.mp4",
                ),
            ),
        ],
    )
    (library / "zqcopyplace").mkdir(parents=True, exist_ok=True)
    (library / "zqcopyplace" / "zqcopyname.mp4").write_bytes(b"seeded bytes")


class Library:
    """The booted app and a client signed in as each of its three Users."""

    def __init__(self, client: TestClient) -> None:
        self.app = client
        self.db_path = client.app.state.database.path  # type: ignore[attr-defined]
        self.admin = self._signed_in(client, "admin", "admin")
        self.guest = self._signed_in(TestClient(client.app), "guest", "zz-first")
        self.other = self._signed_in(TestClient(client.app), "guest", "zz-second")

    def _signed_in(self, client: TestClient, role: str, name: str) -> TestClient:
        user_id, token, csrf = establish_session(
            self.db_path, role=role, username=name, password="Gate-Test-Passw0rd!"
        )
        if role != "admin":
            share_folder(self.db_path, SHARED_FOLDER, user_id, grant_id="01HXQ" + user_id[5:])
            write_rows(
                self.db_path,
                [
                    (
                        "INSERT INTO acl_grants (id, object_type, object_id, subject_user_id,"
                        " effect, created_at) VALUES (?, 'item', ?, ?, 'share', 0)",
                        ("01HXQI" + user_id[6:], LONELY, user_id),
                    )
                ],
            )
        client.cookies.set(SESSION_COOKIE_NAME, token)
        client.headers[CSRF_HEADER_NAME] = csrf
        client.user_id = user_id  # type: ignore[attr-defined]
        return client


@pytest.fixture(scope="module")
def library(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Library]:
    with booted(tmp_path_factory.mktemp("told"), _seed) as client:
        yield Library(client)


def _enumerated(path: str) -> list[dict[str, str]]:
    """The values of a route's enumerated parameters, one ask each, beside the plain ask."""
    asks: list[dict[str, str]] = [{}]
    if path == "/api/assets/facets":
        asks += [
            {"facet": one} for one in sorted((set(FACETS) | set(FACETS_RENAMED)) - ADMIN_FACETS)
        ]
        asks += [{"facet": "folder", "match": PROBE}, {"facet": "in", "q": PROBE}]
    if path == "/api/assets/facets/columns":
        asks.append({"facet": sorted(set(FACETS) - ADMIN_FACETS)})  # type: ignore[dict-item]
    if path in _ENTITY_WALLS:
        subject = _ENTITY_WALLS[path]
        for facet in sorted(set(ENTITY_FACETS[subject]) - ADMIN_ENTITY_FACETS):
            asks += [{"facet": facet}, {"facet": facet, "match": PROBE}]
    if path == "/api/search/suggest":
        asks += [{"field": str(one), "prefix": PROBE} for one in sorted(SUGGESTED_FIELDS)]
        asks += [{"q": PROBE}, {"q": "filename:" + PROBE}, {"q": "in:" + PROBE}]
    return asks


#: Routes left out, and why.
_NOT_ASKED = {
    # The bytes of a video, after a wait for a segment no worker here builds.
    "/api/assets/{asset_id}/hls/{segment}": "video bytes",
}

#: Each kind of thing a related wall is asked of, with the thing of that kind the guests are shown.
_RELATED = {
    "person": PERSON,
    "site": SITE,
    "tag": TAG,
    "collection": COLLECTION,
    "photo_set": PHOTO_SET,
    "song": SONG,
}


def _filled(path: str, params: Mapping[str, str]) -> list[str]:
    """The route's addresses in this library: each kind of a related wall, else one."""
    given = {**params, **{key: value for key, value in IDS.items() if key in params}}
    if "entity_id" in params:
        return [
            fill(path, {**given, "kind": kind, "entity_id": one}) for kind, one in _RELATED.items()
        ]
    return [fill(path, given)]


def _asks() -> list[tuple[str, dict[str, Any]]]:
    """Every GET a guest may make, filled for this library, each enumerated value and probe."""
    found: list[tuple[str, dict[str, Any]]] = []
    for (method, path), case in sorted(MATRIX.items()):
        if method != "GET" or case.policy is not Policy.AUTHENTICATED or path in _NOT_ASKED:
            continue
        for filled in _filled(path, case.params):
            for extra in _enumerated(path):
                # A value an enumerated ask gives replaces the matrix's, and a typed box is its own.
                plain = {k: v for k, v in case.query.items() if k not in _TYPED or not extra}
                found.append((filled, {**plain, **extra}))
            found.append((filled, {**case.query, **{name: PROBE for name in _TYPED}}))
    return found


ASKS = _asks()


def _answer(client: TestClient, path: str, query: Mapping[str, Any]) -> tuple[int, bytes]:
    answer = client.get(path, params=query)
    return answer.status_code, answer.content


def test_no_answer_names_a_thing_on_private_files_only(library: Library) -> None:
    told: list[str] = []
    seen = b""
    for path, query in ASKS:
        status, body = _answer(library.guest, path, query)
        text = body.lower()
        seen += text if status == 200 else b""
        told += [f"{path} {query} -> {marker}" for marker in MARKERS if marker.encode() in text]
    assert not told, "\n".join(told)
    for name in SHOWN:
        assert name.encode() in seen, name
    # Nor does a guest's filter find a file by a name, a username or a folder they are not shown.
    for typed in (
        "filename:zqcopyname",
        "in:zqcopyplace",
        "in:zqfolderlonely",
        "people:zqusernameprivate",
    ):
        assert library.guest.get("/api/assets", params={"q": typed}).json()["total"] == 0, typed
    for typed in ("filename:openclip", "people:openuser"):
        assert library.guest.get("/api/assets", params={"q": typed}).json()["total"] == 1, typed


def _comparable(body: bytes) -> object:
    """An answer with the fields that move anyway taken out; bytes where it is not JSON."""
    try:
        parsed = json.loads(body)
    except ValueError:
        return body

    def strip(value: object) -> object:
        if isinstance(value, dict):
            return {k: strip(v) for k, v in value.items() if k not in MOVES_ANYWAY}
        if isinstance(value, list):
            return [strip(one) for one in value]
        return value

    return strip(parsed)


def _everything(client: TestClient) -> dict[str, object]:
    return {
        f"{path} {sorted(query.items())}": (status, _comparable(body))
        for path, query in ASKS
        if path not in ANSWERS_THAT_MOVE
        for status, body in [_answer(client, path, query)]
    }


def test_another_users_acts_move_nothing_a_guest_reads(
    library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A change that may concern a guest is held to the end of its stretch, here never reached.
    monkeypatch.setattr(changes, "COALESCE_SECONDS", 1e12)
    before = _everything(library.other)
    admin, guest = library.admin, library.guest
    for client in (admin, guest):
        for asset in (SHARED, PRIVATE):
            client.post(f"/api/assets/{asset}/view", json={"watch_ms": 5000, "ended": True})
            client.put(f"/api/assets/{asset}/favorite", json={"favorite": True})
            client.put(f"/api/assets/{asset}/rating", json={"rating": 4})
    # An admin's Loop on a shared file is the guests' to see; on a private one it is not.
    admin.post("/api/loops", json={"asset_id": PRIVATE, "start_ms": 0, "end_ms": 900})
    guest.post("/api/loops", json={"asset_id": SHARED, "start_ms": 0, "end_ms": 900})
    made = admin.post("/api/collections", json={"name": "zqmadelater"})
    assert made.status_code in (200, 201), made.text
    admin.post(f"/api/collections/{made.json()['id']}/items", json={"asset_ids": [PRIVATE]})
    admin.post("/api/assets/tags", json={"asset_ids": [PRIVATE], "tag_ids": [TAG]})
    seed_asset(
        library.db_path,
        "01HXQ000000000000000000A90",
        root_id=ROOT,
        folder_id=PRIVATE_FOLDER,
        root_path=Path(str(library.db_path)).parent / "arrived",
        cache_dir=Path(str(library.db_path)).parent / "arrived-cache",
        filename="arrived.mp4",
    )
    # A still drawn for somebody else's picker on a shared file is not the picture its tile shows.
    write_rows(
        library.db_path,
        [
            (
                "INSERT INTO derivatives (id, asset_id, kind, rel_cache_path, params, size_bytes,"
                " content_hash, created_at) VALUES (?, ?, 'thumb', 'x.jpg', ?, 1, 'later', 0)",
                ("01HXQ000000000000000000D90", SHARED, '{"at_ms": 400}'),
            )
        ],
    )
    guests = frozenset({str(library.guest.user_id), str(library.other.user_id)})  # type: ignore[attr-defined]
    changes.announce_now(Audience(frozenset(), every_admin=True, maybe=guests), About.ARRIVALS)
    after = _everything(library.other)
    moved = sorted(key for key in before if before[key] != after.get(key))
    assert not moved, "\n".join(moved)
