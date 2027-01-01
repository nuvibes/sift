# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable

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
    db_path,
    make_person,
    read,
    sign_in,
    write,
)


def _make_site(client: TestClient, name: str) -> str:
    response = client.post("/api/sites", json={"name": name})
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


def _username(client: TestClient, site_id: str, name: str, *, number: str | None = None) -> str:
    username_id = new_id()
    write(
        db_path(client),
        [
            (
                "INSERT INTO usernames (id, site_id, name, number, created_at)"
                " VALUES (?, ?, ?, ?, 0)",
                (username_id, site_id, name, number),
            )
        ],
    )
    return username_id


def _alias(client: TestClient, site_id: str, alias: str) -> None:
    write(
        db_path(client),
        [
            (
                "INSERT INTO site_aliases (id, site_id, alias, alias_sort) VALUES (?, ?, ?, ?)",
                (new_id(), site_id, alias, alias.casefold()),
            )
        ],
    )


def _attribute(client: TestClient, asset_id: str, username_id: str) -> None:
    write(
        db_path(client),
        [
            (
                "INSERT OR IGNORE INTO asset_usernames (asset_id, username_id) VALUES (?, ?)",
                (asset_id, username_id),
            )
        ],
    )


def _weigh(client: TestClient, losing: str, keeping: str) -> dict[str, object]:
    answer = client.post("/api/sites/weigh-merge", json={"sites": [losing], "into": keeping})
    assert answer.status_code == 200, answer.text
    return dict(answer.json())


def _merge(client: TestClient, losing: str, keeping: str):  # type: ignore[no-untyped-def]
    return client.post("/api/sites/merge", json={"sites": [losing], "into": keeping})


def test_a_twinned_username_keeps_its_files(client: TestClient, library: Library) -> None:
    sign_in(client)
    keep = _make_site(client, "PMVHaven")
    gone = _make_site(client, "pmv-haven")
    twin = _username(client, keep, "jane")
    doomed = _username(client, gone, "jane")
    _attribute(client, library.shared, doomed)
    _attribute(client, library.private, twin)

    assert _merge(client, gone, keep).status_code == 200

    held = read(
        db_path(client),
        "SELECT au.asset_id FROM asset_usernames au JOIN usernames u ON u.id = au.username_id"
        " WHERE u.site_id = ? ORDER BY au.asset_id",
        (keep,),
    )
    assert sorted(str(row["asset_id"]) for row in held) == sorted([library.shared, library.private])


def test_a_twinned_username_pours_what_it_knew_into_the_survivor(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    keep = _make_site(client, "Site A")
    gone = _make_site(client, "Site B")
    jane = make_person(client, "Jane")
    _username(client, keep, "jane")
    doomed = _username(client, gone, "jane")
    write(
        db_path(client),
        [("UPDATE usernames SET person_id = ? WHERE id = ?", (jane, doomed))],
    )

    assert _merge(client, gone, keep).status_code == 200

    rows = read(db_path(client), "SELECT person_id FROM usernames WHERE site_id = ?", (keep,))
    assert [row["person_id"] for row in rows] == [jane]


def test_a_twin_takes_the_losers_number_together_with_how_it_was_learned(
    client: TestClient,
) -> None:
    sign_in(client)
    keep = _make_site(client, "Site A")
    gone = _make_site(client, "Site B")
    bare = _username(client, keep, "jane")
    doomed = _username(client, gone, "jane", number="31415926")
    known = _username(client, keep, "ilva", number="111")
    rival = _username(client, gone, "ilva", number="222")
    write(
        db_path(client),
        [
            (
                "UPDATE usernames SET number_via = 'metadata', number_agreed = 3 WHERE id = ?",
                (doomed,),
            ),
            (
                "UPDATE usernames SET number_via = 'typed', number_agreed = NULL WHERE id = ?",
                (known,),
            ),
            (
                "UPDATE usernames SET number_via = 'metadata', number_agreed = 9 WHERE id = ?",
                (rival,),
            ),
        ],
    )

    assert _merge(client, gone, keep).status_code == 200

    rows = read(
        db_path(client),
        "SELECT id, number, number_via, number_agreed FROM usernames WHERE site_id = ?",
        (keep,),
    )
    said = {
        str(row["id"]): (row["number"], row["number_via"], row["number_agreed"]) for row in rows
    }
    assert said == {bare: ("31415926", "metadata", 3), known: ("111", "typed", None)}


def test_a_username_with_no_twin_simply_changes_sites(client: TestClient) -> None:
    sign_in(client)
    keep = _make_site(client, "Site A")
    gone = _make_site(client, "Site B")
    moving = _username(client, gone, "someone-else")

    assert _merge(client, gone, keep).status_code == 200

    rows = read(db_path(client), "SELECT id, site_id FROM usernames", ())
    assert [(str(row["id"]), str(row["site_id"])) for row in rows] == [(moving, keep)]


def test_a_twin_matched_by_NUMBER_rather_than_username_is_still_folded(
    client: TestClient,
) -> None:
    sign_in(client)
    keep = _make_site(client, "Site A")
    gone = _make_site(client, "Site B")
    _username(client, keep, "old-name", number="4242")
    _username(client, gone, "new-name", number="4242")

    assert _merge(client, gone, keep).status_code == 200

    rows = read(db_path(client), "SELECT name FROM usernames WHERE site_id = ?", (keep,))
    assert [str(row["name"]) for row in rows] == ["old-name"]


def test_the_labels_of_a_merged_network_move_to_the_survivor(client: TestClient) -> None:
    sign_in(client)
    keep = _make_site(client, "Keeper")
    gone = _make_site(client, "Network")
    label = _make_site(client, "Label")
    write(db_path(client), [("UPDATE sites SET parent_id = ? WHERE id = ?", (gone, label))])

    assert _merge(client, gone, keep).status_code == 200

    rows = read(db_path(client), "SELECT parent_id FROM sites WHERE id = ?", (label,))
    assert rows[0]["parent_id"] == keep


def test_a_site_never_becomes_its_own_parent(client: TestClient) -> None:
    sign_in(client)
    label = _make_site(client, "Label")
    network = _make_site(client, "Network")
    write(db_path(client), [("UPDATE sites SET parent_id = ? WHERE id = ?", (network, label))])

    assert _merge(client, network, label).status_code == 200

    rows = read(db_path(client), "SELECT parent_id FROM sites WHERE id = ?", (label,))
    assert rows[0]["parent_id"] is None


def _give_a_login(client: TestClient, site_id: str) -> None:
    write(
        db_path(client),
        [
            (
                "INSERT INTO site_connections (id, site_id, status, updated_at)"
                " VALUES (?, ?, 'ready', 0)",
                (new_id(), site_id),
            )
        ],
    )


def test_two_logins_refuse_the_merge_rather_than_choosing_one(client: TestClient) -> None:
    sign_in(client)
    keep = _make_site(client, "Site A")
    gone = _make_site(client, "Site B")
    _give_a_login(client, keep)
    _give_a_login(client, gone)

    answer = _merge(client, gone, keep)

    assert answer.status_code == 409
    assert "Delete the cookies of one Site first" in answer.json()["detail"]
    assert client.get(f"/api/sites/{gone}").status_code == 200


def test_one_login_moves_to_the_survivor(client: TestClient) -> None:
    sign_in(client)
    keep = _make_site(client, "Site A")
    gone = _make_site(client, "Site B")
    _give_a_login(client, gone)

    assert _merge(client, gone, keep).status_code == 200

    rows = read(db_path(client), "SELECT site_id FROM site_connections", ())
    assert [row["site_id"] for row in rows] == [keep]


def test_a_merge_counts_only_the_files_the_site_kept_gained(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    kept, first, second = (_make_site(client, name) for name in ("Keeper", "Goner", "Another"))
    for site, name in ((kept, "jane"), (first, "jane"), (second, "wren")):
        username = _username(client, site, name)
        _attribute(client, library.shared, username)
        if site != kept:
            _attribute(client, library.private, username)

    merged = client.post("/api/sites/merge", json={"sites": [first, second], "into": kept})
    assert merged.status_code == 200, merged.text

    said = {
        str(row["name"]): json.loads(str(row["payload"]))["files"]
        for row in read(
            db_path(client),
            "SELECT s.name AS name, d.payload AS payload FROM workbench_decisions d"
            " JOIN workbench_decision_subjects s ON s.decision_id = d.id AND s.kind = 'site'"
            " WHERE d.verb = 'merged'",
            (),
        )
    }
    assert said == {"Goner": 1, "Another": 0}


def test_weighing_counts_what_would_move_and_writes_nothing(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    keep = _make_site(client, "Keeper")
    gone = _make_site(client, "Goner")
    username = _username(client, gone, "jane")
    _attribute(client, library.shared, username)
    _alias(client, gone, "GN")

    weighed = _weigh(client, gone, keep)

    assert (weighed["from_name"], weighed["into_name"]) == ("Goner", "Keeper")
    assert weighed["files"] == 1
    assert weighed["usernames"] == 1
    assert weighed["aliases"] == 1
    assert client.get(f"/api/sites/{gone}").status_code == 200


def test_the_name_that_goes_becomes_an_also_known_as(client: TestClient) -> None:
    sign_in(client)
    keep = _make_site(client, "Keeper")
    gone = _make_site(client, "Goner")

    assert _merge(client, gone, keep).status_code == 200

    rows = read(db_path(client), "SELECT alias FROM site_aliases WHERE site_id = ?", (keep,))
    assert [str(row["alias"]) for row in rows] == ["Goner"]


def test_a_survivor_already_holding_that_alias_does_not_gain_a_second(
    client: TestClient,
) -> None:
    sign_in(client)
    keep = _make_site(client, "Keeper")
    gone = _make_site(client, "Goner")
    _alias(client, keep, "goner")

    assert _merge(client, gone, keep).status_code == 200

    rows = read(db_path(client), "SELECT alias FROM site_aliases WHERE site_id = ?", (keep,))
    assert [str(row["alias"]) for row in rows] == ["goner"]


def test_the_survivors_blanks_are_filled_and_what_it_knows_is_left_alone(
    client: TestClient,
) -> None:
    from sift.slices.people.site_merge import _RECORD_ROW

    sign_in(client)
    keep = _make_site(client, "Keeper")
    gone = _make_site(client, "Goner")
    link = "INSERT INTO site_links (id, site_id, url, label, created_at) VALUES (?, ?, ?, NULL, 0)"
    write(
        db_path(client),
        [
            (link, (new_id(), gone, "https://goner.example")),
            (link, (new_id(), keep, "https://keeper.example")),
            ("UPDATE sites SET notes = 'worth keeping' WHERE id = ?", (gone,)),
        ],
    )

    assert _merge(client, gone, keep).status_code == 200

    rows = read(db_path(client), _RECORD_ROW, (keep,))
    assert (rows[0]["site_url"], rows[0]["notes"]) == ("https://keeper.example", "worth keeping")
    links = read(
        db_path(client), "SELECT url FROM site_links WHERE site_id = ? ORDER BY id", (keep,)
    )
    assert [one["url"] for one in links] == ["https://keeper.example", "https://goner.example"]


def test_a_folder_suggestion_naming_the_old_site_is_rewritten(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    keep = _make_site(client, "Keeper")
    gone = _make_site(client, "Goner")
    write(
        db_path(client),
        [
            (
                "INSERT INTO folder_claims"
                " (id, folder_id, kind, name_key, proposed, site, evidence, created_at)"
                " VALUES (?, ?, 'site', 'goner', 'Goner', 'Goner', 'by_hand', 0)",
                (new_id(), library.folder),
            )
        ],
    )

    assert _merge(client, gone, keep).status_code == 200

    rows = read(db_path(client), "SELECT site FROM folder_claims", ())
    assert [str(row["site"]) for row in rows] == ["Keeper"]


def test_a_site_cannot_be_merged_into_itself(client: TestClient) -> None:
    sign_in(client)
    only = _make_site(client, "Only")

    assert _merge(client, only, only).status_code == 409
    assert client.get(f"/api/sites/{only}").status_code == 200


def test_an_id_that_names_nothing_is_a_404_either_way(client: TestClient) -> None:
    sign_in(client)
    keep = _make_site(client, "Keeper")

    assert _merge(client, NEVER_EXISTED, keep).status_code == 404
    assert _merge(client, keep, NEVER_EXISTED).status_code == 404


def test_a_guest_cannot_merge_sites(client: TestClient) -> None:
    sign_in(client)
    keep = _make_site(client, "Keeper")
    gone = _make_site(client, "Goner")
    sign_in(client, role="guest", who="two")

    assert _merge(client, gone, keep).status_code in (401, 403)


def test_the_list_of_tables_is_read_out_of_the_statements(client: TestClient) -> None:
    from sift.slices.people.site_merge import tables_that_move

    moved = tables_that_move()

    assert {"usernames", "sites", "site_connections", "site_aliases"} <= moved
    assert all(name and not name.isspace() for name in moved)


def test_every_table_naming_a_site_is_one_this_merge_touches(client: TestClient) -> None:
    from sift.slices.people.site_merge import tables_that_move

    naming_a_site = {
        str(row["name"])
        for row in read(
            db_path(client),
            "SELECT m.name AS name FROM sqlite_master m"
            " WHERE m.type = 'table' AND m.sql LIKE '%REFERENCES sites%'",
        )
    }

    assert naming_a_site, "the schema walk found no tables at all, so it proves nothing"
    assert naming_a_site <= tables_that_move(), (
        f"these point at a site and the merge does not touch them: "
        f"{sorted(naming_a_site - tables_that_move())}"
    )


def _direct(client: TestClient, work: Callable[[Database], Awaitable[object]]) -> object:
    path = db_path(client)

    async def run() -> object:
        database = Database(path, readers=1)
        await database.connect()
        try:
            return await work(database)
        finally:
            await database.close()

    return asyncio.run(run())


def _access(database: Database) -> Repository:
    return Repository(database, ContentStore(database, get_settings()))


def test_weighing_a_merge_naming_a_site_that_is_not_there_answers_with_nothing(
    client: TestClient,
) -> None:
    from sift.slices.people.site_merge import weigh

    sign_in(client)
    real = _make_site(client, "Somewhere")

    async def both(database: Database) -> object:
        return (
            await weigh(database, losing=NEVER_EXISTED, keeping=real),
            await weigh(database, losing=real, keeping=NEVER_EXISTED),
        )

    assert _direct(client, both) == (None, None)


def test_weighing_a_SET_that_cannot_be_weighed_answers_with_nothing(client: TestClient) -> None:
    from sift.slices.people.site_merge import weigh_many

    sign_in(client)
    real = _make_site(client, "Somewhere")
    other = _make_site(client, "Elsewhere")

    async def three(database: Database) -> object:
        return (
            await weigh_many(database, losing=[real, real], keeping=real),
            await weigh_many(database, losing=[other], keeping=NEVER_EXISTED),
            await weigh_many(database, losing=[NEVER_EXISTED], keeping=real),
        )

    assert _direct(client, three) == (None, None, None)


def test_merging_a_SET_that_cannot_be_merged_writes_nothing_and_says_so(
    client: TestClient,
) -> None:
    from sift.slices.people.site_merge import merge_many

    sign_in(client)
    real = _make_site(client, "Somewhere")

    async def two(database: Database) -> object:
        return (
            await merge_many(
                database, _access(database), losing=[real], keeping=real, actor=Actor.sift("stash")
            ),
            await merge_many(
                database,
                _access(database),
                losing=[NEVER_EXISTED],
                keeping=real,
                actor=Actor.sift("stash"),
            ),
        )

    assert _direct(client, two) == (None, None)
    assert len(read(db_path(client), "SELECT id FROM sites")) == 1


def test_a_set_that_cannot_be_finished_leaves_every_site_where_it_was(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sift.slices.people import site_merge

    sign_in(client)
    keeping = _make_site(client, "Somewhere")
    first = _make_site(client, "Elsewhere")
    second = _make_site(client, "Nowhere")
    username = _username(client, first, "someone")

    monkeypatch.setattr(site_merge, "_REMOVE", "SELECT id FROM sites WHERE id = ? AND 1 = 0")
    real = site_merge._one_into
    folded: list[str] = []

    async def counted(connection, *, losing, keeping, name):  # type: ignore[no-untyped-def]
        folded.append(losing)
        return await real(connection, losing=losing, keeping=keeping, name=name)

    monkeypatch.setattr(site_merge, "_one_into", counted)

    async def attempt(database: Database) -> object:
        try:
            await site_merge.merge_many(
                database,
                _access(database),
                losing=[first, second],
                keeping=keeping,
                actor=Actor.sift("stash"),
            )
        except site_merge._PartialMerge:
            return "refused"
        return "committed"

    assert _direct(client, attempt) == "refused"
    assert folded == [first], "the guard refused the first fold, inside the transaction"

    still = read(db_path(client), "SELECT site_id FROM usernames WHERE id = ?", (username,))
    assert still and still[0]["site_id"] == first, "half a merge was committed"
    assert len(read(db_path(client), "SELECT id FROM sites")) == 3


def test_the_weigh_names_what_moves_and_whose_it_was(client: TestClient) -> None:
    sign_in(client)
    keep = _make_site(client, "Keeper")
    gone = _make_site(client, "Goner")
    network = _make_site(client, "Another Studio")
    label = _make_site(client, "Marrowvale Studio")
    _username(client, gone, "janedoe")
    _alias(client, gone, "GN")
    write(
        db_path(client),
        [
            (
                "INSERT INTO site_links (id, site_id, url, created_at)"
                " VALUES (?, ?, 'https://goner.example', 0)",
                (new_id(), gone),
            ),
            ("UPDATE sites SET parent_id = ? WHERE id = ?", (gone, label)),
            (
                "UPDATE sites SET parent_id = ?, notes = 'worth keeping' WHERE id = ?",
                (network, gone),
            ),
        ],
    )

    weighed = _weigh(client, gone, keep)

    assert weighed["usernames_named"] == [{"name": "janedoe", "where": "Goner", "whose": "Goner"}]
    assert weighed["aliases_named"] == [{"name": "GN", "where": None, "whose": "Goner"}]
    assert weighed["links_named"] == [
        {"name": "https://goner.example", "where": None, "whose": "Goner"}
    ]
    assert weighed["children_named"] == [
        {"name": "Marrowvale Studio", "where": None, "whose": "Goner"}
    ]
    assert weighed["filled"] == [
        {
            "key": "address",
            "label": "Web address",
            "value": "https://goner.example",
            "whose": "Goner",
        },
        {"key": "details", "label": "Details", "value": "worth keeping", "whose": "Goner"},
        {"key": "parent", "label": "Part of", "value": "Another Studio", "whose": "Goner"},
    ]
    assert weighed["facts"] == 3


def test_the_weigh_does_not_call_the_blank_row_a_username(client: TestClient) -> None:
    sign_in(client)
    keep = _make_site(client, "Keeper")
    gone = _make_site(client, "Goner")
    _username(client, gone, "")
    _username(client, gone, "janedoe")

    weighed = _weigh(client, gone, keep)

    assert weighed["usernames"] == 1
    assert weighed["usernames_named"] == [{"name": "janedoe", "where": "Goner", "whose": "Goner"}]


def test_the_weigh_names_exactly_the_boxes_the_merge_then_fills(client: TestClient) -> None:
    from sift.slices.people.site_merge import _RECORD_COLUMNS, _RECORD_ROW

    sign_in(client)
    keep = _make_site(client, "Keeper")
    gone = _make_site(client, "Goner")
    network = _make_site(client, "Another Studio")
    write(
        db_path(client),
        [
            (
                "INSERT INTO site_links (id, site_id, url, label, created_at)"
                " VALUES (?, ?, 'https://goner.example', NULL, 0)",
                (new_id(), gone),
            ),
            ("UPDATE sites SET notes = 'x', parent_id = ? WHERE id = ?", (network, gone)),
        ],
    )
    columns = [column for column, _ in _RECORD_COLUMNS]
    before = read(db_path(client), _RECORD_ROW, (keep,))[0]

    weighed = _weigh(client, gone, keep)
    assert _merge(client, gone, keep).status_code == 200

    after = read(db_path(client), _RECORD_ROW, (keep,))[0]
    changed = {column for column in columns if before[column] != after[column]}
    key_of = {key: column for column, key in _RECORD_COLUMNS}
    named = {key_of[str(one["key"])] for one in weighed["filled"]}  # type: ignore[attr-defined]
    assert named == changed == set(columns)


def test_the_survivor_is_never_counted_as_published_under_itself(client: TestClient) -> None:
    sign_in(client)
    network = _make_site(client, "Another Studio")
    label = _make_site(client, "Marrowvale Studio")
    write(db_path(client), [("UPDATE sites SET parent_id = ? WHERE id = ?", (network, label))])

    weighed = _weigh(client, network, label)

    assert weighed["children"] == 0
    assert weighed["children_named"] == []


def test_a_site_merge_takes_its_record_with_it(client: TestClient) -> None:
    sign_in(client)
    keep = _make_site(client, "Keeper")
    gone = _make_site(client, "Goner")
    _username(client, gone, "jane")
    about, done_with = new_id(), new_id()
    write(
        db_path(client),
        [
            (
                "INSERT INTO workbench_decisions (id, queue, title, detail, payload, decided_at,"
                " verb, actor_kind) VALUES (?, 'ledger', '', '', '', 1, 'edited', 'sift')",
                (about,),
            ),
            (
                "INSERT INTO workbench_decision_subjects (decision_id, kind, subject_id, name)"
                " VALUES (?, 'site', ?, NULL)",
                (about, gone),
            ),
            (
                "INSERT INTO workbench_decisions (id, queue, title, detail, payload, decided_at,"
                " verb, actor_kind, object_kind, object_id, object_name)"
                " VALUES (?, 'ledger', '', '', '', 2, 'downloaded', 'sift', 'site', ?, 'Goner')",
                (done_with, gone),
            ),
            (
                "INSERT INTO enrichment_runs (id, subject, local_id, box_id, at, automatic)"
                " VALUES (?, 'site', ?, 'some-box', 5, 0)",
                (new_id(), gone),
            ),
            (
                "INSERT INTO stash_box_undecided (subject, local_id, candidates, seen_at)"
                " VALUES ('site', ?, 2, 5)",
                (gone,),
            ),
        ],
    )

    assert _merge(client, gone, keep).status_code == 200

    path = db_path(client)
    assert read(
        path,
        "SELECT subject_id, name FROM workbench_decision_subjects WHERE decision_id = ?",
        (about,),
    ) == [{"subject_id": keep, "name": "Goner"}]
    assert read(path, "SELECT object_id FROM workbench_decisions WHERE id = ?", (done_with,)) == [
        {"object_id": keep}
    ]
    assert read(path, "SELECT local_id FROM enrichment_runs WHERE subject = 'site'") == [
        {"local_id": keep}
    ]
    assert read(path, "SELECT local_id FROM stash_box_undecided WHERE subject = 'site'") == [
        {"local_id": keep}
    ]
    (event,) = read(
        path,
        "SELECT s.subject_id AS gone, d.payload AS payload FROM workbench_decisions d"
        " JOIN workbench_decision_subjects s ON s.decision_id = d.id WHERE d.verb = 'merged'",
    )
    assert event["gone"] == gone
    assert json.loads(str(event["payload"]))["usernames"] == 1


def test_every_store_naming_a_thing_by_a_kind_word_is_followed_or_says_why(
    client: TestClient,
) -> None:
    import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel

    from sift.kernel.access.merged import NOT_FOLLOWED, tables_that_follow

    kind_worded = set()
    with sqlite3.connect(db_path(client)) as looking:
        tables = [
            str(name)
            for (name,) in looking.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND sql NOT LIKE 'CREATE VIRTUAL%'"
            )
        ]
        for table in tables:
            columns = {
                str(name)
                for (name,) in looking.execute("SELECT name FROM pragma_table_info(?)", (table,))
            }
            if columns & {"subject", "subject_kind", "object_kind", "object_type"} or (
                "kind" in columns and columns & {"subject_id", "object_id", "local_id", "opened_id"}
            ):
                kind_worded.add(table)

    assert {"enrichment_runs", "workbench_decisions", "opinions"} <= kind_worded, (
        "the walk found too little, so it proves nothing"
    )
    decided = tables_that_follow() | set(NOT_FOLLOWED)
    assert kind_worded <= decided, f"undecided: {sorted(kind_worded - decided)}"


def test_the_blanks_and_what_each_brings_answer_nothing_for_a_site_that_is_not_there(
    client: TestClient,
) -> None:
    from sift.slices.people.site_merge import _filled, _what_each_brings

    sign_in(client)
    real = _make_site(client, "Somewhere")

    async def reads(database: Database) -> object:
        return (
            await _filled(database, going=[real], keeping=NEVER_EXISTED),
            await _filled(database, going=[NEVER_EXISTED], keeping=real),
            await _what_each_brings(database, going=[NEVER_EXISTED], keeping=real),
        )

    assert _direct(client, reads) == (None, None, None)


def test_the_cover_is_named_as_coming_over_only_onto_a_site_that_has_none(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    keep = _make_site(client, "Keeper")
    gone = _make_site(client, "Goner")
    write(
        db_path(client),
        [("UPDATE sites SET cover_asset_id = ? WHERE id = ?", (library.shared, gone))],
    )

    onto_none = _weigh(client, gone, keep)
    write(
        db_path(client),
        [("UPDATE sites SET cover_asset_id = ? WHERE id = ?", (library.private, keep))],
    )
    onto_its_own = _weigh(client, gone, keep)

    assert [one["key"] for one in onto_none["filled"]] == ["cover"]  # type: ignore[attr-defined]
    assert onto_its_own["filled"] == []


def test_the_going_sites_chosen_picture_is_kept_over_the_frame_its_usernames_bring(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    keep = _make_site(client, "Keeper")
    gone = _make_site(client, "Goner")
    network = _make_site(client, "Network")
    write(db_path(client), [("UPDATE sites SET parent_id = ? WHERE id = ?", (network, keep))])
    _attribute(client, library.shared, _username(client, gone, "someone"))
    write(
        db_path(client),
        [
            (
                "UPDATE sites SET cover_asset_id = ?, cover_at_ms = 1500, cover_by_default = NULL"
                " WHERE id = ?",
                (library.private, gone),
            )
        ],
    )

    assert _merge(client, gone, keep).status_code == 200

    covers = {
        str(row["id"]): (row["cover_asset_id"], row["cover_at_ms"])
        for row in read(db_path(client), "SELECT id, cover_asset_id, cover_at_ms FROM sites", ())
    }
    assert covers[keep] == (library.private, 1500)
    assert covers[network] == (None, None)


def test_what_is_kept_by_id_follows_the_site(client: TestClient, library: Library) -> None:
    sign_in(client)
    going = _make_site(client, "Riverbend")
    staying = _make_site(client, "Harbour Films")
    write(
        db_path(client),
        [
            (
                "INSERT INTO downloads (id, url, url_hash, state, site_id, created_at)"
                " VALUES ('d-site', 'https://example.test/b', 'h-site', 'done', ?, 0)",
                (going,),
            ),
            (
                "INSERT INTO download_sites (key, site_id, filed_at) VALUES ('riverbend', ?, 0)",
                (going,),
            ),
            (
                "INSERT INTO watermark_reads (asset_id, text, site, site_id, confidence, read_at)"
                " VALUES (?, 'riverbend', 'Riverbend', ?, 0.9, 0)",
                (library.shared, going),
            ),
        ],
    )

    assert _merge(client, going, staying).status_code == 200

    (download,) = read(db_path(client), "SELECT site_id FROM downloads WHERE id = 'd-site'")
    (key,) = read(db_path(client), "SELECT site_id FROM download_sites WHERE key = 'riverbend'")
    (reading,) = read(
        db_path(client), "SELECT site_id FROM watermark_reads WHERE asset_id = ?", (library.shared,)
    )
    assert download["site_id"] == key["site_id"] == reading["site_id"] == staying


def test_a_filter_kept_by_id_follows_the_site(client: TestClient) -> None:
    sign_in(client)
    going = _make_site(client, "Riverbend")
    staying = _make_site(client, "Harbour Films")
    (user,) = read(db_path(client), "SELECT id FROM users LIMIT 1")
    write(
        db_path(client),
        [
            (
                "INSERT INTO saved_searches (id, user_id, kind, name, query, created_at)"
                " VALUES ('s-site', ?, 'asset', 'Kept', ?, 0)",
                (user["id"], f"sites={going}&media=video"),
            ),
            (
                "INSERT INTO theater_arrangements (id, user_id, name, layout, created_at,"
                " updated_at) VALUES ('w-site', ?, 'Wall', 'side_by_side', 0, 0)",
                (user["id"],),
            ),
            (
                "INSERT INTO theater_cells (arrangement_id, position, source, media_kind, ordering,"
                " end_behaviour, volume) VALUES ('w-site', 0, ?, 'video', 'shuffle', 'once', 0)",
                (f"sites:{going}",),
            ),
        ],
    )

    assert _merge(client, going, staying).status_code == 200

    (kept,) = read(db_path(client), "SELECT query FROM saved_searches WHERE id = 's-site'")
    (cell,) = read(
        db_path(client), "SELECT source FROM theater_cells WHERE arrangement_id = 'w-site'"
    )
    assert kept["query"] == f"sites={staying}&media=video"
    assert cell["source"] == f"sites:{staying}"
