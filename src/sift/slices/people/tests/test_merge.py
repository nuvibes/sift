# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from sift.kernel.access import Repository
from sift.kernel.config import get_settings
from sift.kernel.content import ContentStore
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.ledger import Actor
from sift.slices.people.tests.conftest import (
    NEVER_EXISTED,
    Library,
    assign,
    db_path,
    grant_on,
    grants_naming,
    make_person,
    make_username,
    read,
    sign_in,
    write,
)


def _weigh(client: TestClient, losing: str, keeping: str) -> dict[str, object]:
    answer = client.post("/api/people/weigh-merge", json={"people": [losing], "into": keeping})
    assert answer.status_code == 200, answer.text
    return dict(answer.json())


def _merge(client: TestClient, losing: str, keeping: str):  # type: ignore[no-untyped-def]
    return client.post("/api/people/merge", json={"people": [losing], "into": keeping})


def test_weighing_counts_what_would_move_and_writes_nothing(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    jane = make_person(client, "Jane")
    doe = make_person(client, "Jane Doe")
    assign(client, [library.shared], [jane])
    client.post(f"/api/people/{jane}/aliases", json={"alias": "JD"})

    weighed = _weigh(client, jane, doe)

    assert (weighed["from_name"], weighed["into_name"]) == ("Jane", "Jane Doe")
    assert weighed["files"] == 1
    assert weighed["aliases"] == 1
    assert client.get(f"/api/people/{jane}").status_code == 200
    assert [one["id"] for one in client.get(f"/api/assets/{library.shared}/people").json()] == [
        jane
    ]


def test_a_merge_moves_what_it_counted_and_removes_the_one_left_empty(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    jane = make_person(client, "Jane")
    doe = make_person(client, "Jane Doe")
    assign(client, [library.shared], [jane])

    answer = _merge(client, jane, doe)

    assert answer.status_code == 200, answer.text
    assert answer.json()["files"] == 1
    assert client.get(f"/api/people/{jane}").status_code == 404
    assert [one["id"] for one in client.get(f"/api/assets/{library.shared}/people").json()] == [doe]


def _record(client: TestClient, person_id: str) -> dict[str, object]:
    return dict(client.get(f"/api/people/{person_id}").json().get("record") or {})


def test_what_the_one_that_goes_KNEW_is_not_deleted_with_their_row(
    client: TestClient,
) -> None:
    sign_in(client)
    known = make_person(client, "Jane")
    bare = make_person(client, "Jane Doe")
    saved = client.put(
        f"/api/people/{known}",
        json={
            "name": "Jane",
            "record": {"birth_date": "1992-06-30", "country": "US", "hair_color": "AUBURN"},
        },
    )
    assert saved.status_code == 200, saved.text

    weighed = _weigh(client, known, bare)
    assert weighed["facts"] == 3, "the confirm screen has to say what would be gained"

    answer = _merge(client, known, bare)
    assert answer.status_code == 200, answer.text

    kept = _record(client, bare)
    assert kept["birth_date"] == "1992-06-30"
    assert kept["country"] == "US"
    assert kept["hair_color"] == "AUBURN"


def test_what_the_survivor_already_knows_is_never_overwritten(
    client: TestClient,
) -> None:
    sign_in(client)
    going = make_person(client, "Jane")
    staying = make_person(client, "Jane Doe")
    client.put(
        f"/api/people/{going}",
        json={"name": "Jane", "record": {"hair_color": "AUBURN", "ethnicity": "CAUCASIAN"}},
    )
    client.put(
        f"/api/people/{staying}",
        json={"name": "Jane Doe", "record": {"hair_color": "BLONDE"}},
    )

    assert _weigh(client, going, staying)["facts"] == 1, "only the blank one is gained"
    _merge(client, going, staying)

    kept = _record(client, staying)
    assert kept["hair_color"] == "BLONDE", "the survivor's own answer stands"
    assert kept["ethnicity"] == "CAUCASIAN", "and the blank one is filled"


def test_the_name_that_goes_becomes_an_also_known_as_on_the_survivor(
    client: TestClient,
) -> None:
    sign_in(client)
    jane = make_person(client, "Jane")
    doe = make_person(client, "Jane Doe")

    _merge(client, jane, doe)

    aliases = client.get(f"/api/people/{doe}/aliases").json()
    assert [one["alias"] for one in aliases] == ["Jane"]


def test_a_name_the_survivor_already_answers_to_is_not_written_twice(
    client: TestClient,
) -> None:
    sign_in(client)
    lower = make_person(client, "jane doe")
    upper = make_person(client, "Jane Doe")

    _merge(client, upper, lower)

    assert client.get(f"/api/people/{lower}/aliases").json() == []


def test_an_alias_the_survivor_already_holds_is_not_written_twice(
    client: TestClient,
) -> None:
    sign_in(client)
    jane = make_person(client, "Jane")
    doe = make_person(client, "Jane Doe")
    client.post(f"/api/people/{doe}/aliases", json={"alias": "Jane"})

    _merge(client, jane, doe)

    assert [one["alias"] for one in client.get(f"/api/people/{doe}/aliases").json()] == ["Jane"]


def test_the_aliases_of_the_one_that_goes_come_across(client: TestClient) -> None:
    sign_in(client)
    jane = make_person(client, "Jane")
    doe = make_person(client, "Jane Doe")
    client.post(f"/api/people/{jane}/aliases", json={"alias": "JD"})

    _merge(client, jane, doe)

    assert sorted(one["alias"] for one in client.get(f"/api/people/{doe}/aliases").json()) == [
        "JD",
        "Jane",
    ]


def test_a_file_both_of_them_were_on_is_not_carried_twice(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    jane = make_person(client, "Jane")
    doe = make_person(client, "Jane Doe")
    assign(client, [library.shared], [jane, doe])

    answer = _merge(client, jane, doe)

    assert answer.status_code == 200, answer.text
    assert [one["id"] for one in client.get(f"/api/assets/{library.shared}/people").json()] == [doe]


def test_a_merge_keeps_the_attribution_a_person_made_over_the_one_sift_guessed(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    jane = make_person(client, "Jane")
    doe = make_person(client, "Jane Doe")
    assign(client, [library.shared], [jane, doe])
    write(
        db_path(client),
        [
            (
                "UPDATE asset_people SET source = 'faces' WHERE person_id = ? AND asset_id = ?",
                (doe, library.shared),
            )
        ],
    )

    def sources() -> dict[str, object]:
        rows = read(
            db_path(client),
            "SELECT person_id, source FROM asset_people WHERE asset_id = ?",
            (library.shared,),
        )
        return {str(row["person_id"]): row["source"] for row in rows}

    assert sources() == {jane: None, doe: "faces"}

    answer = _merge(client, jane, doe)

    assert answer.status_code == 200, answer.text
    assert sources() == {doe: None}, "the Person's own decision, not Sift's guess"


def test_a_grant_naming_the_person_who_goes_is_forgotten_rather_than_moved(
    client: TestClient, library: Library
) -> None:
    guest = sign_in(client, "guest", who="two")
    sign_in(client)
    jane = make_person(client, "Jane")
    doe = make_person(client, "Jane Doe")
    grant_on(client, "person", jane, guest)
    assert grants_naming(client, "person", jane)

    _merge(client, jane, doe)

    assert grants_naming(client, "person", jane) == []
    assert grants_naming(client, "person", doe) == []


def test_several_are_folded_into_one_in_a_single_act(client: TestClient, library: Library) -> None:
    sign_in(client)
    keeping = make_person(client, "Jane Doe")
    first = make_person(client, "Jane")
    second = make_person(client, "J. Doe")
    assign(client, [library.shared], [first])

    answer = client.post(
        "/api/people/merge", json={"people": [first, second, keeping], "into": keeping}
    )

    assert answer.status_code == 200, answer.text
    assert answer.json()["files"] == 1, "the counts are added up over the whole set"
    assert client.get(f"/api/people/{first}").status_code == 404
    assert client.get(f"/api/people/{second}").status_code == 404
    assert client.get(f"/api/people/{keeping}").status_code == 200
    aliases = {one["alias"] for one in client.get(f"/api/people/{keeping}/aliases").json()}
    assert aliases == {"Jane", "J. Doe"}


def test_folding_several_leaves_nothing_half_done(client: TestClient, library: Library) -> None:
    sign_in(client)
    keeping = make_person(client, "Jane Doe")
    real = make_person(client, "Jane")
    assign(client, [library.shared], [real])

    answer = client.post(
        "/api/people/merge", json={"people": [real, NEVER_EXISTED], "into": keeping}
    )

    assert answer.status_code == 404
    assert client.get(f"/api/people/{real}").status_code == 200, "nothing was written"
    assert [one["id"] for one in client.get(f"/api/assets/{library.shared}/people").json()] == [
        real
    ]


def test_somebody_cannot_be_merged_into_themselves(client: TestClient) -> None:
    sign_in(client)
    jane = make_person(client, "Jane")

    assert _merge(client, jane, jane).status_code == 409
    assert (
        client.post("/api/people/weigh-merge", json={"people": [jane], "into": jane}).status_code
        == 409
    )


def test_a_merge_naming_somebody_who_is_not_there_is_a_404(client: TestClient) -> None:
    sign_in(client)
    jane = make_person(client, "Jane")

    assert _merge(client, jane, NEVER_EXISTED).status_code == 404
    assert _merge(client, NEVER_EXISTED, jane).status_code == 404
    assert (
        client.post(
            "/api/people/weigh-merge", json={"people": [jane], "into": NEVER_EXISTED}
        ).status_code
        == 404
    )


def test_a_merge_naming_somebody_the_vault_is_concealing_is_a_404(client: TestClient) -> None:
    sign_in(client)
    jane = make_person(client, "Jane")
    hidden = make_person(client, "Hidden One", vault=True)

    assert _merge(client, hidden, jane).status_code == 404
    assert (
        client.post("/api/people/weigh-merge", json={"people": [hidden], "into": jane}).status_code
        == 404
    )

    assert _still_there(client, hidden), "the concealed person was folded in and then refused"


def test_a_guest_may_neither_weigh_a_merge_nor_take_one(client: TestClient) -> None:
    sign_in(client)
    jane = make_person(client, "Jane")
    doe = make_person(client, "Jane Doe")
    sign_in(client, "guest", who="two")

    assert (
        client.post("/api/people/weigh-merge", json={"people": [jane], "into": doe}).status_code
        == 403
    )
    assert _merge(client, jane, doe).status_code == 403


def test_weighing_a_merge_naming_nobody_answers_with_nothing(client: TestClient) -> None:
    import asyncio

    from sift.slices.people.merge import merge_many, weigh

    sign_in(client)
    jane = make_person(client, "Jane")
    path = db_path(client)

    async def run() -> tuple[object, object, object]:
        database = Database(path, readers=1)
        await database.connect()
        try:
            return (
                await weigh(database, losing=NEVER_EXISTED, keeping=jane),
                await weigh(database, losing=jane, keeping=NEVER_EXISTED),
                await merge_many(
                    database,
                    _access(database),
                    losing=[jane],
                    keeping=NEVER_EXISTED,
                    actor=Actor.sift("stash"),
                ),
            )
        finally:
            await database.close()

    assert asyncio.run(run()) == (None, None, None)


def test_the_tables_a_merge_moves_are_read_out_of_the_statements_that_move_them(
    client: TestClient,
) -> None:
    from sift.slices.people.merge import tables_that_move

    moved = tables_that_move()

    assert "asset_people" in moved
    assert "usernames" in moved
    assert all(name and not name.isspace() for name in moved)


def _still_there(client: TestClient, person_id: str) -> bool:
    import asyncio

    path = db_path(client)

    async def run() -> bool:
        database = Database(path, readers=1)
        await database.connect()
        try:
            found = await database.fetch_one("SELECT id FROM people WHERE id = ?", (person_id,))
            return found is not None
        finally:
            await database.close()

    return asyncio.run(run())


def _access(database: Database) -> Repository:
    return Repository(database, ContentStore(database, get_settings()))


def test_weighing_a_set_that_names_only_the_survivor_answers_with_nothing(
    client: TestClient,
) -> None:
    import asyncio

    from sift.slices.people.merge import weigh_many

    sign_in(client)
    jane = make_person(client, "Jane")
    path = db_path(client)

    async def run() -> object:
        database = Database(path, readers=1)
        await database.connect()
        try:
            return await weigh_many(database, losing=[jane, jane], keeping=jane)
        finally:
            await database.close()

    assert asyncio.run(run()) is None


def test_weighing_a_set_where_one_of_them_is_not_there_answers_with_nothing(
    client: TestClient,
) -> None:
    import asyncio

    from sift.slices.people.merge import weigh_many

    sign_in(client)
    jane = make_person(client, "Jane")
    doe = make_person(client, "Jane Doe")
    path = db_path(client)

    async def run() -> object:
        database = Database(path, readers=1)
        await database.connect()
        try:
            return await weigh_many(database, losing=[jane, NEVER_EXISTED], keeping=doe)
        finally:
            await database.close()

    assert asyncio.run(run()) is None


def test_a_set_that_cannot_be_finished_is_rolled_back_whole(client: TestClient) -> None:
    import asyncio

    from sift.slices.people import merge as merge_module

    sign_in(client)
    jane = make_person(client, "Jane")
    doe = make_person(client, "Jane Doe")
    keeper = make_person(client, "The Survivor")
    path = db_path(client)
    real = merge_module._one_into
    seen: list[str] = []

    async def refuse_the_second(  # type: ignore[no-untyped-def]
        connection, *, losing: str, keeping: str, name: str, covered: bool = False
    ):
        seen.append(losing)
        if len(seen) == 1:
            return await real(
                connection, losing=losing, keeping=keeping, name=name, covered=covered
            )
        return []

    async def run() -> object:
        database = Database(path, readers=1)
        await database.connect()
        try:
            return await merge_module.merge_many(
                database,
                _access(database),
                losing=[jane, doe],
                keeping=keeper,
                actor=Actor.sift("stash"),
            )
        finally:
            await database.close()

    merge_module._one_into = refuse_the_second
    try:
        with pytest.raises(merge_module._PartialMerge):
            asyncio.run(run())
    finally:
        merge_module._one_into = real

    still_here = {
        str(one["id"]) for one in client.get("/api/people", params={"limit": 50}).json()["items"]
    }
    assert {jane, doe, keeper} <= still_here


def test_the_weigh_names_what_moves_and_whose_it_was(client: TestClient) -> None:
    sign_in(client)
    going = make_person(client, "Jane")
    keeping = make_person(client, "Jane Doe")
    username = make_username(client, "Another Studio", "janedoe")
    write(
        db_path(client),
        [
            ("UPDATE usernames SET person_id = ? WHERE id = ?", (going, username)),
            (
                "INSERT INTO people_links (id, person_id, url, site_id, created_at)"
                " VALUES (?, ?, 'https://another.example/janedoe',"
                " (SELECT id FROM sites WHERE name = 'Another Studio'), 0)",
                (new_id(), going),
            ),
        ],
    )
    client.post(f"/api/people/{going}/aliases", json={"alias": "JD"})
    saved = client.put(
        f"/api/people/{going}", json={"name": "Jane", "record": {"birth_date": "1998-04-02"}}
    )
    assert saved.status_code == 200, saved.text

    weighed = _weigh(client, going, keeping)

    assert weighed["usernames_named"] == [
        {"name": "janedoe", "where": "Another Studio", "whose": "Jane"}
    ]
    assert weighed["aliases_named"] == [{"name": "JD", "where": None, "whose": "Jane"}]
    assert weighed["links_named"] == [{"name": "Another Studio", "where": None, "whose": "Jane"}]
    assert weighed["filled"] == [
        {"key": "birth_date", "label": "Birthdate", "value": "1998-04-02", "whose": "Jane"}
    ]
    assert weighed["facts"] == 1


def test_the_weigh_names_exactly_the_boxes_the_merge_then_fills(
    client: TestClient, library: Library
) -> None:
    from sift.slices.people.merge import _RECORD_COLUMNS

    sign_in(client)
    going = make_person(client, "Jane")
    keeping = make_person(client, "Jane Doe")
    columns = [column for column, _ in _RECORD_COLUMNS]
    write(
        db_path(client),
        [
            (
                "UPDATE people SET disambiguation = 'x', gender = 'x', birth_date = '1990-01-01',"
                " country = 'US', ethnicity = 'x', eye_color = 'x', hair_color = 'x',"
                " height_cm = 170, measurements = 'x', breast_type = 'x',"
                " career_start_year = 2010, career_end_year = 2020, tattoos = '[\"rose\"]',"
                " piercings = '[\"ring\", \"stud\"]', notes = 'x', cover_asset_id = ? WHERE id = ?",
                (library.shared, going),
            )
        ],
    )
    wanted = ", ".join([*columns, "cover_asset_id"])
    before = read(db_path(client), f"SELECT {wanted} FROM people WHERE id = ?", (keeping,))[0]  # noqa: S608

    weighed = _weigh(client, going, keeping)
    assert _merge(client, going, keeping).status_code == 200

    after = read(db_path(client), f"SELECT {wanted} FROM people WHERE id = ?", (keeping,))[0]  # noqa: S608
    changed = {column for column in before if before[column] != after[column]}
    key_of = {key: column for column, key in _RECORD_COLUMNS} | {"cover": "cover_asset_id"}
    named = {key_of[str(one["key"])] for one in weighed["filled"]}  # type: ignore[attr-defined]
    assert named == changed
    assert weighed["facts"] == len(changed)
    height = next(one for one in weighed["filled"] if one["key"] == "height_cm")  # type: ignore[attr-defined]
    assert height["value"] == "170 cm"
    pierced = next(one for one in weighed["filled"] if one["key"] == "piercings")  # type: ignore[attr-defined]
    assert pierced["value"] == "ring, stud"


def test_where_two_going_know_the_same_thing_the_first_named_fills_it_once(
    client: TestClient,
) -> None:
    sign_in(client)
    keeping = make_person(client, "Jane Doe")
    first = make_person(client, "Jane")
    second = make_person(client, "J. Doe")
    for one, name, when in ((first, "Jane", "1990-01-01"), (second, "J. Doe", "1991-02-02")):
        client.put(f"/api/people/{one}", json={"name": name, "record": {"birth_date": when}})

    answer = client.post(
        "/api/people/weigh-merge", json={"people": [first, second], "into": keeping}
    )

    assert answer.status_code == 200, answer.text
    assert answer.json()["facts"] == 1
    assert answer.json()["filled"] == [
        {"key": "birth_date", "label": "Birthdate", "value": "1990-01-01", "whose": "Jane"}
    ]


def test_every_table_naming_a_person_is_one_this_merge_touches(client: TestClient) -> None:
    from sift.slices.people.merge import tables_that_move

    naming_a_person = {
        str(row["name"])
        for row in read(
            db_path(client),
            "SELECT m.name AS name FROM sqlite_master m"
            " WHERE m.type = 'table' AND m.sql LIKE '%REFERENCES people%'",
        )
    }

    assert len(naming_a_person) >= 10, "the schema walk found too few tables, so it proves nothing"
    assert naming_a_person <= tables_that_move(), (
        f"these point at a person and the merge does not touch them: "
        f"{sorted(naming_a_person - tables_that_move())}"
    )


def test_a_merge_forgets_that_either_ones_starter_pictures_were_refused(
    client: TestClient,
) -> None:
    sign_in(client)
    going = make_person(client, "Jane")
    keeping = make_person(client, "Jane Doe")
    write(
        db_path(client),
        [
            (
                "INSERT INTO face_starter_refusals (person_id, recognizer, pictures, refused_at)"
                " VALUES (?, 'test-recognizer', 2, 0)",
                (one,),
            )
            for one in (going, keeping)
        ],
    )

    assert _merge(client, going, keeping).status_code == 200

    assert read(db_path(client), "SELECT person_id FROM face_starter_refusals") == []


def test_a_merge_carries_the_group_proposals_to_the_survivor(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    going = make_person(client, "Jane")
    keeping = make_person(client, "Jane Doe")
    moved, shared = new_id(), new_id()
    write(
        db_path(client),
        [
            (
                "INSERT INTO face_piles (id, status, centroid, size, created_at, updated_at)"
                " VALUES (?, 'open', x'00', 1, 0, 0)",
                (pile,),
            )
            for pile in (moved, shared)
        ]
        + [
            (
                "INSERT INTO face_pile_proposals (pile_id, person_id, reason, folder_id, files,"
                " of_files, state, created_at, updated_at)"
                " VALUES (?, ?, 'folder', ?, 1, 1, 'pending', 0, 0)",
                (pile, person, library.folder),
            )
            for pile, person in ((moved, going), (shared, going), (shared, keeping))
        ],
    )

    assert _merge(client, going, keeping).status_code == 200

    left = read(
        db_path(client),
        "SELECT pile_id, person_id FROM face_pile_proposals ORDER BY pile_id, person_id",
    )
    assert left == [{"pile_id": pile, "person_id": keeping} for pile in sorted((moved, shared))]


def test_a_merge_carries_who_is_somebody_else_to_the_survivor(client: TestClient) -> None:
    sign_in(client)
    going = make_person(client, "Jane")
    keeping = make_person(client, "Jane Doe")
    ada, bea, cy, dot = (make_person(client, name) for name in ("Ada", "Bea", "Cy", "Dot"))
    pairs = {
        "only-hers": (going, ada),
        "hers-too": (going, bea),
        "the-survivors": (keeping, bea),
        "the-two": (going, keeping),
        "nobody-here": (cy, dot),
    }
    write(
        db_path(client),
        [
            (
                "INSERT INTO face_pair_answers"
                " (id, person_id, other_person_id, answer, answered_at)"
                " VALUES (?, ?, ?, 'different', 0)",
                (name, *sorted(pair)),
            )
            for name, pair in pairs.items()
        ],
    )

    assert _merge(client, going, keeping).status_code == 200

    left = read(
        db_path(client),
        "SELECT id, person_id, other_person_id FROM face_pair_answers ORDER BY id",
    )
    assert [(row["id"], (row["person_id"], row["other_person_id"])) for row in left] == [
        ("nobody-here", tuple(sorted((cy, dot)))),
        ("only-hers", tuple(sorted((keeping, ada)))),
        ("the-survivors", tuple(sorted((keeping, bea)))),
    ]


def test_a_merge_carries_a_folder_taken_back_to_the_survivor(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    going = make_person(client, "Jane")
    keeping = make_person(client, "Jane Doe")
    only_theirs = new_id()
    write(
        db_path(client),
        [
            (
                "INSERT INTO folders (id, root_id, parent_id, rel_path, name)"
                " VALUES (?, ?, ?, 'clips/older', 'older')",
                (only_theirs, library.root, library.folder),
            )
        ]
        + [
            (
                "INSERT INTO folder_refusals (folder_id, person_id, created_at) VALUES (?, ?, 0)",
                (folder, person),
            )
            for folder, person in (
                (only_theirs, going),
                (library.folder, going),
                (library.folder, keeping),
            )
        ],
    )

    assert _merge(client, going, keeping).status_code == 200

    left = read(
        db_path(client),
        "SELECT folder_id, person_id FROM folder_refusals ORDER BY folder_id",
    )
    assert left == [
        {"folder_id": folder, "person_id": keeping}
        for folder in sorted((only_theirs, library.folder))
    ]


def test_a_merge_carries_the_remembered_refusals_to_the_survivor(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    going = make_person(client, "Jane")
    keeping = make_person(client, "Jane Doe")
    write(
        db_path(client),
        [
            (
                "INSERT INTO face_rejected (id, asset_id, person_id, embedding, recognizer,"
                " created_at) VALUES (?, ?, ?, x'00', 'test-recognizer', 0)",
                (new_id(), library.shared, going),
            )
        ],
    )

    assert _merge(client, going, keeping).status_code == 200

    assert read(db_path(client), "SELECT person_id FROM face_rejected") == [{"person_id": keeping}]


def test_a_merge_tells_every_screen_once_it_has_landed(client: TestClient) -> None:
    import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel

    from sift.kernel import changes

    sign_in(client)
    jane = make_person(client, "Jane")
    doe = make_person(client, "Jane Doe")
    path = db_path(client)
    heard: list[tuple[str, bool]] = []

    def still_there() -> bool:
        with sqlite3.connect(path) as looking:
            return (
                looking.execute("SELECT 1 FROM people WHERE id = ?", (jane,)).fetchone() is not None
            )

    class Listening(changes.ChangeBus):
        def publish(self, audience, about, *, picture=False):  # type: ignore[no-untyped-def]
            heard.append((str(about), still_there()))
            super().publish(audience, about)

    was = changes._LISTENER
    changes.listens(Listening())
    try:
        assert _merge(client, jane, doe).status_code == 200
    finally:
        changes.listens(was)

    assert ("library", False) in heard, heard


def _ledger(client: TestClient, statements: list[tuple[str, tuple[object, ...]]]) -> None:
    write(db_path(client), statements)


def test_the_record_follows_the_person_going_with_the_name_they_had(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    jane = make_person(client, "Jane")
    doe = make_person(client, "Jane Doe")
    about, named, nameless = new_id(), new_id(), new_id()
    _ledger(
        client,
        [
            (
                "INSERT INTO workbench_decisions (id, queue, title, detail, payload, decided_at,"
                " verb, actor_kind) VALUES (?, 'ledger', '', '', '', 1, 'edited', 'sift')",
                (about,),
            ),
            (
                "INSERT INTO workbench_decision_subjects (decision_id, kind, subject_id, name)"
                " VALUES (?, 'person', ?, 'Jane')",
                (about, jane),
            ),
            (
                "INSERT INTO workbench_decisions (id, queue, title, detail, payload, decided_at,"
                " verb, actor_kind) VALUES (?, 'ledger', '', '', '', 2, 'edited', 'sift')",
                (nameless,),
            ),
            (
                "INSERT INTO workbench_decision_subjects (decision_id, kind, subject_id, name)"
                " VALUES (?, 'person', ?, NULL)",
                (nameless, jane),
            ),
            (
                "INSERT INTO workbench_decisions (id, queue, title, detail, payload, decided_at,"
                " verb, actor_kind, object_kind, object_id, object_name)"
                " VALUES (?, 'ledger', '', '', '', 3, 'linked', 'sift', 'person', ?, NULL)",
                (named, jane),
            ),
            (
                "INSERT INTO workbench_decision_subjects (decision_id, kind, subject_id, name)"
                " VALUES (?, 'asset', ?, NULL)",
                (named, library.shared),
            ),
            (
                "INSERT INTO enrichment_runs (id, subject, local_id, box_id, at, automatic)"
                " VALUES (?, 'person', ?, 'some-box', 5, 0)",
                (new_id(), jane),
            ),
            (
                "INSERT INTO stash_box_undecided (subject, local_id, candidates, seen_at)"
                " VALUES ('person', ?, 2, 5)",
                (jane,),
            ),
        ],
    )

    assert _merge(client, jane, doe).status_code == 200

    path = db_path(client)
    subjects = read(
        path,
        "SELECT decision_id, subject_id, name FROM workbench_decision_subjects"
        " WHERE kind = 'person' AND decision_id IN (?, ?)",
        (about, nameless),
    )
    assert {(one["subject_id"], one["name"]) for one in subjects} == {(doe, "Jane")}
    assert len(subjects) == 2
    (done_with,) = read(
        path, "SELECT object_id, object_name FROM workbench_decisions WHERE id = ?", (named,)
    )
    assert done_with == {"object_id": doe, "object_name": "Jane"}
    assert read(path, "SELECT local_id FROM enrichment_runs WHERE box_id = 'some-box'") == [
        {"local_id": doe}
    ]
    assert read(path, "SELECT local_id FROM stash_box_undecided WHERE subject = 'person'") == [
        {"local_id": doe}
    ]


def test_the_merge_event_says_what_came_over(client: TestClient, library: Library) -> None:

    sign_in(client)
    jane = make_person(client, "Jane")
    doe = make_person(client, "Jane Doe")
    assign(client, [library.shared], [jane])
    client.put(f"/api/people/{jane}", json={"name": "Jane", "record": {"birth_date": "1990-01-01"}})

    assert _merge(client, jane, doe).status_code == 200

    (event,) = read(
        db_path(client),
        "SELECT d.payload AS payload, d.object_id AS object_id FROM workbench_decisions d"
        " JOIN workbench_decision_subjects s ON s.decision_id = d.id"
        " WHERE d.verb = 'merged' AND s.kind = 'person' AND s.subject_id = ?",
        (jane,),
    )
    assert event["object_id"] == doe
    brought = json.loads(str(event["payload"]))
    assert brought["files"] == 1
    assert brought["filled"] == ["birth_date"]


def test_a_merge_counts_only_the_files_the_one_kept_gained(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    kept, first, second = (make_person(client, name) for name in ("Jane Doe", "Jane", "J. Doe"))
    assign(client, [library.shared], [kept, first, second])
    assign(client, [library.private], [first, second])

    merged = client.post("/api/people/merge", json={"people": [first, second], "into": kept})
    assert merged.status_code == 200, merged.text

    said = {
        str(row["name"]): json.loads(str(row["payload"]))["files"]
        for row in read(
            db_path(client),
            "SELECT s.name AS name, d.payload AS payload FROM workbench_decisions d"
            " JOIN workbench_decision_subjects s ON s.decision_id = d.id AND s.kind = 'person'"
            " WHERE d.verb = 'merged'",
        )
    }
    assert said == {"Jane": 1, "J. Doe": 0}


def test_the_survivors_page_says_what_came_over_and_whose_acts_they_were(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    jane = make_person(client, "Jane")
    doe = make_person(client, "Jane Doe")
    assign(client, [library.shared], [jane])
    client.put(f"/api/people/{jane}", json={"name": "Jane", "record": {"birth_date": "1990-01-01"}})

    assert _merge(client, jane, doe).status_code == 200
    events = client.get(f"/api/people/{doe}/history").json()["items"]

    (merged,) = [one for one in events if one["what"] == "You merged Jane into Jane Doe"]
    (fold,) = merged["detail"]
    assert fold["words"] == "Brought over"
    assert [one["name"] for one in fold["entries"]] == ["1 file", "birthdate filled in"]
    theirs = [
        one["what"] for one in events if one["what"].endswith(", when Jane Doe was called Jane")
    ]
    assert theirs, [one["what"] for one in events]
    assert not [
        one for one in events if one["what"].endswith(", when Jane Doe was called Jane Doe")
    ]


def test_what_came_over_is_named_five_and_then_counted(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    jane = make_person(client, "Jane")
    doe = make_person(client, "Jane Doe")
    username = make_username(client, "Another Studio", "janedoe")
    seaside, poolside = new_id(), new_id()
    write(
        db_path(client),
        [
            ("UPDATE usernames SET person_id = ? WHERE id = ?", (jane, username)),
            (
                "INSERT INTO people_links (id, person_id, url, site_id, created_at)"
                " VALUES (?, ?, 'https://another.example/janedoe',"
                " (SELECT id FROM sites WHERE name = 'Another Studio'), 0)",
                (new_id(), jane),
            ),
            (
                "INSERT INTO tags (id, name, name_sort, created_at) VALUES (?, 'seaside', 'seaside', 0),"
                " (?, 'poolside', 'poolside', 0)",
                (seaside, poolside),
            ),
            (
                "INSERT INTO person_tags (person_id, tag_id) VALUES (?, ?), (?, ?), (?, ?)",
                (jane, seaside, jane, poolside, doe, poolside),
            ),
        ],
    )
    for alias in ("Wren", "Ash", "Bay", "Cove", "Dune", "Elm", "Fern"):
        client.post(f"/api/people/{jane}/aliases", json={"alias": alias})

    assert _merge(client, jane, doe).status_code == 200
    events = client.get(f"/api/people/{doe}/history").json()["items"]

    (merged,) = [one for one in events if one["what"] == "You merged Jane into Jane Doe"]
    (fold,) = merged["detail"]
    assert [one["name"] for one in fold["entries"]] == [
        "1 username (janedoe on Another Studio)",
        "7 other names (Ash, Bay, Cove, Dune, Elm and 2 more)",
        "1 link (Another Studio)",
        "1 Tag (seaside)",
    ]


def test_the_blanks_and_what_each_brings_answer_nothing_for_somebody_who_is_not_there(
    client: TestClient,
) -> None:
    import asyncio

    from sift.slices.people.merge import _filled, _what_each_brings

    sign_in(client)
    jane = make_person(client, "Jane")
    path = db_path(client)

    async def run() -> tuple[object, object, object]:
        database = Database(path, readers=1)
        await database.connect()
        try:
            return (
                await _filled(database, going=[jane], keeping=NEVER_EXISTED),
                await _filled(database, going=[NEVER_EXISTED], keeping=jane),
                await _what_each_brings(database, going=[NEVER_EXISTED], keeping=jane),
            )
        finally:
            await database.close()

    assert asyncio.run(run()) == (None, None, None)


def test_the_cover_is_named_as_coming_over_only_onto_somebody_who_has_none(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    going = make_person(client, "Jane")
    keeping = make_person(client, "Jane Doe")
    write(
        db_path(client),
        [("UPDATE people SET cover_asset_id = ? WHERE id = ?", (library.shared, going))],
    )

    onto_none = _weigh(client, going, keeping)
    write(
        db_path(client),
        [("UPDATE people SET cover_asset_id = ? WHERE id = ?", (library.private, keeping))],
    )
    onto_their_own = _weigh(client, going, keeping)

    assert [one["key"] for one in onto_none["filled"]] == ["cover"]  # type: ignore[attr-defined]
    assert onto_their_own["filled"] == []


@pytest.mark.parametrize(
    ("stored", "said"),
    [
        ('["rose, left wrist", "star"]', "rose, left wrist, star"),
        ("rose on the left wrist", "rose on the left wrist"),
        ('{"not": "a list"}', '{"not": "a list"}'),
    ],
)
def test_a_list_of_names_is_said_as_a_list_and_anything_else_as_stored(
    stored: str, said: str
) -> None:
    from sift.kernel.records import Kind as RecordKind
    from sift.slices.people.merge import fill_value

    assert fill_value(RecordKind.NAMES, stored) == said


def test_a_value_too_long_for_its_line_is_cut_with_an_ellipsis() -> None:
    from sift.slices.people.merge import _VALUE_AT_MOST, fill_value

    said = fill_value(None, "word " * 100)

    assert len(said) <= _VALUE_AT_MOST
    assert said.endswith("\u2026")
    assert fill_value(None, "short") == "short"


def test_a_download_kept_for_the_person_going_follows_them(client: TestClient) -> None:
    sign_in(client)
    jane = make_person(client, "Jane")
    doe = make_person(client, "Jane Doe")
    write(
        db_path(client),
        [
            (
                "INSERT INTO downloads (id, url, url_hash, state, person_id, created_at)"
                " VALUES ('d-merge', 'https://example.test/a', 'h-merge', 'done', ?, 0)",
                (jane,),
            )
        ],
    )

    assert _merge(client, jane, doe).status_code == 200

    (row,) = read(db_path(client), "SELECT person_id FROM downloads WHERE id = 'd-merge'")
    assert row["person_id"] == doe


def test_a_cover_nobody_chose_is_not_carried_and_the_survivor_gets_its_own(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    jane = make_person(client, "Jane")
    doe = make_person(client, "Jane Doe")
    write(
        db_path(client),
        [("UPDATE assets SET media_type = 'image' WHERE id = ?", (library.shared,))],
    )
    assign(client, [library.shared], [jane])
    (before,) = read(
        db_path(client), "SELECT cover_asset_id, cover_by_default FROM people WHERE id = ?", (jane,)
    )
    assert before["cover_asset_id"] == before["cover_by_default"] == library.shared

    assert _merge(client, jane, doe).status_code == 200

    (after,) = read(
        db_path(client), "SELECT cover_asset_id, cover_by_default FROM people WHERE id = ?", (doe,)
    )
    assert after["cover_asset_id"] == library.shared
    assert after["cover_by_default"] == library.shared, "it arrived as a chosen cover"
    (event,) = read(
        db_path(client),
        "SELECT d.payload AS payload FROM workbench_decisions d"
        " JOIN workbench_decision_subjects s ON s.decision_id = d.id"
        " WHERE d.verb = 'merged' AND s.kind = 'person' AND s.subject_id = ?",
        (jane,),
    )
    assert "cover" not in json.loads(str(event["payload"]))["filled"]


def test_a_cover_somebody_chose_is_carried_and_said(client: TestClient, library: Library) -> None:
    sign_in(client)
    jane = make_person(client, "Jane")
    doe = make_person(client, "Jane Doe")
    write(
        db_path(client),
        [("UPDATE assets SET media_type = 'image' WHERE id = ?", (library.shared,))],
    )
    assign(client, [library.shared], [jane])
    write(
        db_path(client),
        [("UPDATE people SET cover_by_default = NULL WHERE id = ?", (jane,))],
    )

    assert _merge(client, jane, doe).status_code == 200

    (after,) = read(
        db_path(client), "SELECT cover_asset_id, cover_by_default FROM people WHERE id = ?", (doe,)
    )
    assert after["cover_asset_id"] == library.shared
    assert after["cover_by_default"] is None
    (event,) = read(
        db_path(client),
        "SELECT d.payload AS payload FROM workbench_decisions d"
        " JOIN workbench_decision_subjects s ON s.decision_id = d.id"
        " WHERE d.verb = 'merged' AND s.kind = 'person' AND s.subject_id = ?",
        (jane,),
    )
    assert "cover" in json.loads(str(event["payload"]))["filled"]
