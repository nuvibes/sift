# SPDX-License-Identifier: AGPL-3.0-or-later
"""Sharing, from the panel that makes a grant to the screen that changes because of it.

The engine underneath these tests has its own exhaustive suite. So what is checked here is
deliberately not the resolution rules again. It is the join: that a grant made through this
endpoint is the same grant the resolver reads, that it applies to the very next request rather
than the next sign-in, and that the two regressions worth naming hold once grants can actually be
produced.

Those two are default-deny (a guest sees what was shared and nothing else) and restrict-wins (a
restrict inside a shared scope removes access). Both are the ones that would silently stop being
true the moment a share could be made for real, which is exactly what this slice makes possible.
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from sift.testing.auth import TEST_PIN, give_pin

from .conftest import Library, Reach, db_path, sign_in, visible_ids, write

pytestmark = [pytest.mark.integration]


def _share(client: TestClient, **body: object) -> int:
    return int(client.put("/api/sharing", json=body).status_code)


def _revoke(client: TestClient, **body: object) -> int:
    return int(client.post("/api/sharing/revoke", json=body).status_code)


# --- default-deny, and the first grant that has ever undone it -----------------------------------


def test_a_guest_starts_seeing_nothing_at_all(client: TestClient, library: Library) -> None:
    """The default, and the reason the model is three-valued. Files arrive on their own (scans,
    watched folders, downloads), so anything but fail-closed would show a guest a new file before
    an admin had seen it themselves."""
    sign_in(client, "guest")

    assert visible_ids(client) == []


def test_sharing_one_item_shows_that_item_and_nothing_else(
    client: TestClient, library: Library
) -> None:
    """The whole feature, and the regression that matters most: sharing must reveal exactly what
    was shared. A share that leaked its neighbours would be indistinguishable on the sharer's own
    screen, where everything is visible anyway."""
    guest_id = sign_in(client, "guest")
    sign_in(client, "admin")

    assert (
        _share(
            client,
            object_type="item",
            object_id=library.first,
            subject_user_id=guest_id,
            effect="share",
        )
        == 200
    )

    sign_in(client, "guest")
    assert visible_ids(client) == [library.first]


def test_sharing_a_folder_reaches_what_is_inside_it(client: TestClient, library: Library) -> None:
    """The physical axis. A folder is the shape a library already has on disk, so sharing one has
    to carry its contents rather than being a label on a directory."""
    guest_id = sign_in(client, "guest")
    sign_in(client, "admin")

    _share(
        client,
        object_type="folder",
        object_id=library.folder,
        subject_user_id=guest_id,
        effect="share",
    )

    sign_in(client, "guest")
    assert sorted(visible_ids(client)) == sorted([library.first, library.second])


def test_sharing_a_person_reaches_only_what_they_are_in(
    client: TestClient, library: Library
) -> None:
    """The logical axis, and the one that only works because silence is not a no. Under a
    two-valued model every logical share would be a no-op: it could only reveal things already
    visible, and to a guest nothing is."""
    guest_id = sign_in(client, "guest")
    sign_in(client, "admin")

    _share(
        client,
        object_type="person",
        object_id=library.person,
        subject_user_id=guest_id,
        effect="share",
    )

    sign_in(client, "guest")
    assert visible_ids(client) == [library.first]


def test_a_restrict_inside_a_share_takes_it_back(client: TestClient, library: Library) -> None:
    """Fail-closed, and the reason Restrict exists at all.

    Default-deny already keeps a guest out of everything, so Restrict's one job is to be a
    guarantee: never this, whatever else gets shared later, and no share made anywhere reaches in.
    Here the folder is shared and one clip inside it is restricted, and the restricted one is gone
    while its neighbour stays.
    """
    guest_id = sign_in(client, "guest")
    sign_in(client, "admin")
    _share(
        client,
        object_type="folder",
        object_id=library.folder,
        subject_user_id=guest_id,
        effect="share",
    )

    _share(
        client,
        object_type="item",
        object_id=library.first,
        subject_user_id=guest_id,
        effect="restrict",
    )

    sign_in(client, "guest")
    assert visible_ids(client) == [library.second]


def test_revoking_applies_to_the_very_next_request(client: TestClient, library: Library) -> None:
    """Not at the next sign-in, and not when a month-long session expires. Nothing about a
    permission is carried in the session, so the guest's next call is already answered by the
    absence of the row."""
    guest_id = sign_in(client, "guest")
    sign_in(client, "admin")
    _share(
        client,
        object_type="item",
        object_id=library.first,
        subject_user_id=guest_id,
        effect="share",
    )
    sign_in(client, "guest")
    assert visible_ids(client) == [library.first]

    sign_in(client, "admin")
    assert (
        _revoke(
            client,
            object_type="item",
            object_id=library.first,
            subject_user_id=guest_id,
            effect="share",
        )
        == 200
    )

    sign_in(client, "guest")
    assert visible_ids(client) == []


def test_sharing_the_same_thing_twice_is_one_grant(client: TestClient, library: Library) -> None:
    """The control says what the state should be, not what to change, so pressing it twice is one
    decision made twice rather than an error or a second row."""
    guest_id = sign_in(client, "guest")
    sign_in(client, "admin")
    body = {
        "object_type": "item",
        "object_id": library.first,
        "subject_user_id": guest_id,
        "effect": "share",
    }

    client.put("/api/sharing", json=body)
    second = client.put("/api/sharing", json=body)

    assert second.status_code == 200
    assert len(second.json()["grants"]) == 1


def test_revoking_something_never_granted_is_not_an_error(
    client: TestClient, library: Library
) -> None:
    guest_id = sign_in(client, "guest")
    sign_in(client, "admin")

    assert (
        _revoke(
            client,
            object_type="item",
            object_id=library.first,
            subject_user_id=guest_id,
            effect="share",
        )
        == 200
    )


# --- who this is shared with ---------------------------------------------------------------------


def test_the_panel_lists_both_effects_with_the_names_beside_them(
    client: TestClient, library: Library
) -> None:
    """A share is easy to make and easy to forget, and nobody revokes what they were never shown.
    The name rides along because a user id is not something anybody recognizes."""
    first_guest = sign_in(client, "guest", username="sharing-first")
    second_guest = sign_in(client, "guest", username="sharing-second")
    sign_in(client, "admin")
    _share(
        client,
        object_type="folder",
        object_id=library.folder,
        subject_user_id=first_guest,
        effect="share",
    )
    _share(
        client,
        object_type="folder",
        object_id=library.folder,
        subject_user_id=second_guest,
        effect="restrict",
    )

    panel = client.get(
        "/api/sharing", params={"object_type": "folder", "object_id": library.folder}
    )

    assert panel.status_code == 200
    assert {(row["username"], row["effect"]) for row in panel.json()} == {
        ("sharing-first", "share"),
        ("sharing-second", "restrict"),
    }


def test_something_nobody_was_given_reads_back_empty(client: TestClient, library: Library) -> None:
    """Private is the default for everything in a library. An empty panel is the ordinary answer,
    not a missing object and not an error."""
    sign_in(client, "admin")

    panel = client.get("/api/sharing", params={"object_type": "item", "object_id": library.second})

    assert panel.status_code == 200
    assert panel.json() == []


def test_the_share_control_is_offered_every_account(client: TestClient) -> None:
    """Admins included, and marked as such. The picker greys them out rather than leaving them off,
    so an admin looking for somebody can tell "not a user here" from "a user this control
    cannot do anything about"."""
    sign_in(client, "guest")
    sign_in(client, "admin")

    listed = client.get("/api/sharing/users")

    assert listed.status_code == 200
    assert {(row["username"], row["role"]) for row in listed.json()} == {
        ("sharing-admin", "admin"),
        ("sharing-guest", "guest"),
    }


# --- grants that could never mean anything -------------------------------------------------------


def test_sharing_with_an_admin_is_refused_rather_than_stored(
    client: TestClient, library: Library
) -> None:
    """The row would do nothing: an admin is let past the access rules entirely, so neither effect
    reaches them. A stored restrict would be the worse half: the panel would report something
    walled off from an admin that was not."""
    admin_id = sign_in(client, "admin")

    assert (
        _share(
            client,
            object_type="item",
            object_id=library.first,
            subject_user_id=admin_id,
            effect="restrict",
        )
        == 409
    )


def test_sharing_with_an_account_that_does_not_exist_is_refused(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")

    assert (
        _share(
            client,
            object_type="item",
            object_id=library.first,
            subject_user_id="01HX0000000000000000000404",
            effect="share",
        )
        == 404
    )


def test_a_grant_stored_the_wrong_way_round_is_refused(
    client: TestClient, library: Library
) -> None:
    """The global object names nothing; everything else names something. Either mistake produces a
    row that sits in the table doing nothing while the panel reports it as in force, and an inert
    restrict is a promise that was never kept."""
    guest_id = sign_in(client, "guest")
    sign_in(client, "admin")

    assert (
        _share(
            client,
            object_type="global",
            object_id=library.first,
            subject_user_id=guest_id,
            effect="share",
        )
        == 422
    )
    assert (
        _share(
            client,
            object_type="folder",
            object_id=None,
            subject_user_id=guest_id,
            effect="share",
        )
        == 422
    )


def test_asking_the_panel_about_a_shape_that_cannot_exist_is_refused(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")

    asked = client.get("/api/sharing", params={"object_type": "folder"})

    assert asked.status_code == 422


def test_revoking_a_shape_that_cannot_exist_is_refused(
    client: TestClient, library: Library
) -> None:
    guest_id = sign_in(client, "guest")
    sign_in(client, "admin")

    assert (
        _revoke(
            client,
            object_type="global",
            object_id=library.first,
            subject_user_id=guest_id,
            effect="share",
        )
        == 422
    )


def test_a_kind_of_thing_that_is_not_shareable_is_refused_at_the_edge(
    client: TestClient, library: Library
) -> None:
    """The list of things a grant can name is closed. A typo becomes a 422 here rather than a row
    naming a kind of object nothing will ever look for."""
    guest_id = sign_in(client, "guest")
    sign_in(client, "admin")

    assert (
        _share(
            client,
            object_type="playlist",
            object_id=library.first,
            subject_user_id=guest_id,
            effect="share",
        )
        == 422
    )


# --- the user going away -------------------------------------------------------------------------


def test_deleting_a_guest_takes_their_grants_with_them(
    client: TestClient, library: Library
) -> None:
    """The one side of the access model a foreign key can carry, and it does: the subject of a
    grant really is a row in the users table. What a grant *points at* is the polymorphic side
    that cannot cascade, which is why deleting an item clears its grants by hand.
    """
    sign_in(client, "admin")
    created = client.post(
        "/api/auth/users",
        json={"username": "temporary", "password": "A-Sharing-Test-Passw0rd!"},
    )
    guest_id = created.json()["id"]
    _share(
        client,
        object_type="folder",
        object_id=library.folder,
        subject_user_id=guest_id,
        effect="share",
    )

    client.delete(f"/api/auth/users/{guest_id}")

    panel = client.get(
        "/api/sharing", params={"object_type": "folder", "object_id": library.folder}
    )
    assert panel.json() == []


# --- who may reach any of it ---------------------------------------------------------------------


def test_a_guest_cannot_read_who_else_something_is_shared_with(
    client: TestClient, library: Library
) -> None:
    """Admin-only for the reads as well as the writes. Who else has access is somebody else's
    access, and a guest able to ask it could enumerate the other users one object at a time."""
    guest_id = sign_in(client, "guest")
    sign_in(client, "admin")
    _share(
        client,
        object_type="folder",
        object_id=library.folder,
        subject_user_id=guest_id,
        effect="share",
    )

    sign_in(client, "guest")

    assert (
        client.get(
            "/api/sharing", params={"object_type": "folder", "object_id": library.folder}
        ).status_code
        == 403
    )
    assert client.get("/api/sharing/users").status_code == 403


def test_a_guest_cannot_share_anything_with_themselves(
    client: TestClient, library: Library
) -> None:
    """The request the interface never makes, refused by the server anyway. Without this a guest
    who was shared one clip could hand themselves the whole library."""
    guest_id = sign_in(client, "guest")

    assert (
        _share(
            client,
            object_type="global",
            object_id=None,
            subject_user_id=guest_id,
            effect="share",
        )
        == 403
    )
    assert (
        _revoke(
            client,
            object_type="item",
            object_id=library.first,
            subject_user_id=guest_id,
            effect="restrict",
        )
        == 403
    )
    sign_in(client, "guest")
    assert visible_ids(client) == []


def test_sharing_something_restricted_replaces_the_restrict(
    client: TestClient, library: Library
) -> None:
    """The two are mutually exclusive on one object for one user, and the newer one wins.

    Both together resolve to Restricted (a restrict beats every share), so a share stored
    underneath one does nothing for as long as it sits there, and then quietly takes effect the day
    the restrict is lifted. That is a decision nobody made, arriving much later. Saying "share this
    with them" now means exactly that, whatever was said before.
    """
    guest = sign_in(client, "guest", username="sharing-swap-one")
    sign_in(client, "admin")
    _share(
        client,
        object_type="folder",
        object_id=library.folder,
        subject_user_id=guest,
        effect="restrict",
    )

    _share(
        client,
        object_type="folder",
        object_id=library.folder,
        subject_user_id=guest,
        effect="share",
    )

    panel = client.get(
        "/api/sharing", params={"object_type": "folder", "object_id": library.folder}
    )
    assert [row["effect"] for row in panel.json()] == ["share"]


def test_restricting_something_shared_replaces_the_share(
    client: TestClient, library: Library
) -> None:
    """And the other direction, which is the one that matters for a promise: a Restrict must not
    leave a share sitting underneath it, waiting to come back the day it is lifted."""
    guest = sign_in(client, "guest", username="sharing-swap-two")
    sign_in(client, "admin")
    _share(
        client,
        object_type="folder",
        object_id=library.folder,
        subject_user_id=guest,
        effect="share",
    )

    _share(
        client,
        object_type="folder",
        object_id=library.folder,
        subject_user_id=guest,
        effect="restrict",
    )

    panel = client.get(
        "/api/sharing", params={"object_type": "folder", "object_id": library.folder}
    )
    assert [row["effect"] for row in panel.json()] == ["restrict"]


def test_the_panel_can_say_where_a_grant_came_from(client: TestClient, library: Library) -> None:
    """The read behind "why is this shared when I never shared it".

    A file inside a folder, carrying a tag, has three places a decision could have been made and no
    way to tell which from the answer alone. This lists every grant that reaches it and names the
    thing each was made on.
    """
    guest = sign_in(client, "guest", username="sharing-why")
    sign_in(client, "admin")
    _share(
        client,
        object_type="folder",
        object_id=library.folder,
        subject_user_id=guest,
        effect="share",
    )
    _share(
        client, object_type="tag", object_id=library.tag, subject_user_id=guest, effect="restrict"
    )
    _share(
        client, object_type="item", object_id=library.first, subject_user_id=guest, effect="share"
    )

    found = client.get(
        "/api/sharing/sources", params={"object_type": "item", "object_id": library.first}
    )
    assert found.status_code == 200

    said = {(row["effect"], row["source_type"], row["here"]) for row in found.json()}
    # From the folder it is in, from a tag it carries, and from the file itself.
    assert ("share", "folder", False) in said
    assert ("restrict", "tag", False) in said
    assert ("share", "item", True) in said
    # And each one that is not the file itself is NAMED, or the line cannot be read.
    named = {row["source_type"]: row["source_name"] for row in found.json()}
    assert named["folder"] and named["tag"]


def test_where_it_came_from_names_only_what_reaches_this_file(
    client: TestClient, library: Library
) -> None:
    """The other half: a grant on something this file is not in must not appear.

    Without it the panel would list every decision in the library beside every file, which is the
    same as saying nothing.
    """
    guest = sign_in(client, "guest", username="sharing-elsewhere")
    sign_in(client, "admin")
    _share(
        client,
        object_type="person",
        object_id=library.person,
        subject_user_id=guest,
        effect="share",
    )

    # `second` is the clip with no person on it.
    found = client.get(
        "/api/sharing/sources", params={"object_type": "item", "object_id": library.second}
    ).json()
    assert [row for row in found if row["source_type"] == "person"] == []

    # ...and it does reach the one that IS theirs, so this is not passing on an empty answer.
    reaches = client.get(
        "/api/sharing/sources", params={"object_type": "item", "object_id": library.first}
    ).json()
    assert [row["source_type"] for row in reaches] == ["person"]


def test_a_restrict_sift_kept_says_which_folder_the_file_left(
    client: TestClient, library: Library
) -> None:
    """A file's own restrict that nobody made is told with the folder it came from; one somebody
    made is not."""
    guest = sign_in(client, "guest", username="sharing-kept")
    sign_in(client, "admin")
    _share(
        client,
        object_type="item",
        object_id=library.first,
        subject_user_id=guest,
        effect="restrict",
    )

    def said() -> list[object]:
        found = client.get(
            "/api/sharing/sources", params={"object_type": "item", "object_id": library.first}
        ).json()
        return [row["carried"] for row in found if row["here"]]

    assert said() == [None]
    write(
        db_path(client),
        [
            (
                "INSERT INTO held_carried (user_id, asset_id, held, at, through)"
                " VALUES (?, ?, 'restricted', 0, ?)",
                (guest, library.first, library.folder),
            )
        ],
    )
    assert said() == [{"kind": "folder", "id": library.folder, "name": "clips"}]


def test_where_it_came_from_is_an_admin_question(client: TestClient, library: Library) -> None:
    """A guest is told nothing about grants, including the ones about them, and least of all the
    shape of how their access was arranged."""
    guest = sign_in(client, "guest", username="sharing-nosy")
    sign_in(client, "admin")
    _share(
        client, object_type="item", object_id=library.first, subject_user_id=guest, effect="share"
    )

    sign_in(client, "guest", username="sharing-nosy")
    refused = client.get(
        "/api/sharing/sources", params={"object_type": "item", "object_id": library.first}
    )
    assert refused.status_code == 403


# --- and the other rule: what is CONCEALING this ------------------------------------------------


def _hidden_by(client: TestClient, object_type: str, object_id: str) -> list[dict[str, object]]:
    found = client.get(
        "/api/sharing/hidden-by", params={"object_type": object_type, "object_id": object_id}
    )
    assert found.status_code == 200, found.text
    return list(found.json())


def test_the_panel_can_say_which_folder_is_hiding_a_file(
    client: TestClient, library: Library
) -> None:
    """Hiding a folder hides what is in it, and the file can now say which folder.

    The reason this is worth an endpoint: the flag is on something that is not on the screen.
    Without it, finding out which of a file's folders, people or collections had been put away
    means taking them back out one at a time, while the file itself is invisible.
    """
    user_id = sign_in(client, "admin")
    give_pin(db_path(client), user_id)
    assert client.put(f"/api/folders/{library.folder}/vault", json={"vault": True}).status_code

    assert client.post("/api/vault/unlock", json={"pin": TEST_PIN}).status_code == 200
    said = _hidden_by(client, "item", library.first)

    assert [(row["source_type"], row["source_name"], row["here"]) for row in said] == [
        ("folder", "clips", False)
    ]


def test_a_file_nobody_has_hidden_says_nothing(client: TestClient, library: Library) -> None:
    """The half that stops the one above passing on a list that is never empty."""
    user_id = sign_in(client, "admin")
    give_pin(db_path(client), user_id)
    assert client.post("/api/vault/unlock", json={"pin": TEST_PIN}).status_code == 200

    assert _hidden_by(client, "item", library.first) == []


def test_what_is_hiding_a_file_is_not_said_while_the_vault_is_shut(
    client: TestClient, library: Library
) -> None:
    """The names ARE the secret.

    "Hidden by the person Wren Hale" tells somebody who never entered the PIN that Wren Hale
    exists, that she is being kept back, and that this file is hers, which is the whole of what
    concealment is for. Locked, the answer is the one the rest of the app gives: there is nothing
    here.
    """
    user_id = sign_in(client, "admin")
    give_pin(db_path(client), user_id)
    client.put(f"/api/folders/{library.folder}/vault", json={"vault": True})

    # Signed in as an admin, past every access rule there is, and still told nothing.
    assert _hidden_by(client, "item", library.first) == []

    # ...and it is the lock doing that, not an empty library.
    assert client.post("/api/vault/unlock", json={"pin": TEST_PIN}).status_code == 200
    assert _hidden_by(client, "item", library.first) != []


def test_what_is_hiding_something_is_asked_and_answered_per_account(
    client: TestClient, library: Library
) -> None:
    """Every user may ask, and each one is told only about what it hid itself.

    The one read in this slice that is not admin-only, because it is not about sharing: it explains
    why a file is off the CALLER's screen. A guest who has hidden nothing is told nothing, even
    where an admin has hidden the very folder the file sits in, answering with another user's
    reasons would hand over which things that user has out of sight.
    """
    sign_in(client, "guest", username="sharing-hidden-nosy")

    answered = client.get(
        "/api/sharing/hidden-by", params={"object_type": "item", "object_id": library.first}
    )
    assert answered.status_code == 200
    assert answered.json() == []


def test_where_it_came_from_answers_about_a_folder_too(
    client: TestClient, library: Library
) -> None:
    """A folder has a chain above it, so it is resolved by the folder read rather than the item one.

    Its own branch in `_reaches`, and the reason the route cannot just ask one question: a file, a
    folder and a tag are three different reads, and answering all three with the item read would
    report the wrong thing for two of them.
    """
    guest = sign_in(client, "guest", username="sharing-folder-why")
    sign_in(client, "admin")
    _share(
        client,
        object_type="folder",
        object_id=library.folder,
        subject_user_id=guest,
        effect="share",
    )

    said = client.get(
        "/api/sharing/sources", params={"object_type": "folder", "object_id": library.folder}
    )
    assert said.status_code == 200, said.text
    rows = said.json()
    assert [(row["source_type"], row["here"], row["decides"]) for row in rows] == [
        ("folder", True, True)
    ]


def test_where_it_came_from_answers_about_a_person(client: TestClient, library: Library) -> None:
    """A person has nothing above them, so the whole rule is "a restrict beats a share".

    The third branch, and the one that covers a tag, a collection and a site as well: they are all
    resolved the same way, by reading what this user holds and letting a restrict win.
    """
    guest = sign_in(client, "guest", username="sharing-person-why")
    sign_in(client, "admin")
    _share(
        client,
        object_type="person",
        object_id=library.person,
        subject_user_id=guest,
        effect="share",
    )

    shared = client.get(
        "/api/sharing/sources", params={"object_type": "person", "object_id": library.person}
    ).json()
    assert [(row["effect"], row["decides"]) for row in shared] == [("share", True)]

    # ...and a restrict beats a share made over everything, which is the only way a person can hold
    # two grants at the same time: a second grant on the SAME object replaces the first, so the losing share
    # has to come from somewhere broader.
    _share(
        client,
        object_type="person",
        object_id=library.person,
        subject_user_id=guest,
        effect="restrict",
    )
    _share(client, object_type="global", object_id=None, subject_user_id=guest, effect="share")

    both = client.get(
        "/api/sharing/sources", params={"object_type": "person", "object_id": library.person}
    ).json()
    assert {(row["source_type"], row["effect"], row["decides"]) for row in both} == {
        ("global", "share", False),
        ("person", "restrict", True),
    }


def test_a_turned_off_sign_in_changes_nothing_the_panel_says_is_set(
    client: TestClient, library: Library, reach: Reach
) -> None:
    """What reaches a thing, and which of it is in force, reads the same with the guest's sign-in
    off as on, and the list of guests says whose is off."""
    guest = sign_in(client, "guest", username="sharing-turned-off")
    sign_in(client, "admin")
    for kind, thing, effect in (
        ("person", library.person, "share"),
        ("folder", library.folder, "share"),
        ("tag", library.tag, "restrict"),
        ("site", reach.network, "share"),
        ("photo_set", reach.photo_set, "share"),
    ):
        assert (
            _share(
                client,
                object_type=kind,
                object_id=thing,
                subject_user_id=guest,
                effect=effect,
            )
            == 200
        )
    asked = (
        ("item", library.first),
        ("item", library.second),
        ("folder", library.folder),
        ("person", library.person),
        ("tag", library.tag),
        ("site", reach.network),
        ("photo_set", reach.photo_set),
    )

    def off() -> dict[str, bool]:
        return {one["id"]: one["disabled"] for one in client.get("/api/sharing/users").json()}

    before = {one: _sources(client, *one) for one in asked}
    assert ("tag", "seeded tag", True) in before["item", library.first]
    assert ("folder", True) in [(kind, told) for kind, _, told in before["item", library.second]]
    assert off()[guest] is False

    turned = client.put(f"/api/auth/users/{guest}/disabled", json={"disabled": True})
    assert turned.status_code == 200, turned.text

    assert {one: _sources(client, *one) for one in asked} == before
    assert [one for one, is_off in off().items() if is_off] == [guest]


# --- where a file's yes comes from, through the things above it -------------------------------


def _sources(client: TestClient, object_type: str, object_id: str) -> list[tuple[Any, ...]]:
    found = client.get(
        "/api/sharing/sources", params={"object_type": object_type, "object_id": object_id}
    )
    assert found.status_code == 200, found.text
    return [(row["source_type"], row["source_name"], row["decides"]) for row in found.json()]


def test_a_share_on_a_network_is_named_on_the_file_its_label_released(
    client: TestClient, library: Library, reach: Reach
) -> None:
    """A file is filed under its label, never the network above it, so the chain reads
    `sites.parent_id`; the label's own chain names the network too."""
    guest = sign_in(client, "guest", username="sources-network")
    sign_in(client, "admin")
    _share(
        client,
        object_type="site",
        object_id=reach.network,
        subject_user_id=guest,
        effect="share",
    )

    assert _sources(client, "item", library.second) == [("site", "seeded network", True)]
    assert _sources(client, "site", reach.label) == [("site", "seeded network", True)]


def test_the_sites_walls_sharing_column_counts_what_a_network_gives(
    client: TestClient, reach: Reach
) -> None:
    """The column and its filter say what each card's mark says: a label a network shares is
    shared, and one kept from the same guest is restricted and nothing else."""
    guest = sign_in(client, "guest", username="column-network")
    sign_in(client, "admin")

    def column() -> dict[str, int]:
        found = client.get("/api/sites/facets", params={"facet": "sharing"})
        assert found.status_code == 200, found.text
        return {row["value"]: row["count"] for row in found.json()["values"]}

    def filtered(word: str) -> set[str]:
        found = client.get("/api/sites", params={"sharing": word, "limit": 200})
        assert found.status_code == 200, found.text
        return {row["id"] for row in found.json()["items"]}

    def set_on(site: str, effect: str) -> None:
        _share(client, object_type="site", object_id=site, subject_user_id=guest, effect=effect)

    set_on(reach.network, "share")
    assert column() == {"shared": 2}
    assert filtered("shared") == {reach.network, reach.label}

    set_on(reach.label, "restrict")
    assert column() == {"shared": 1, "restricted": 1}
    assert filtered("shared") == {reach.network}
    assert filtered("restricted") == {reach.label}
    assert _sources(client, "site", reach.label) == [
        ("site", "seeded label", True),
        ("site", "seeded network", False),
    ]


def test_a_label_under_a_shared_network_is_shared_but_not_shared_here(
    client: TestClient, reach: Reach
) -> None:
    """The Sites wall's half of the same fact: the label's card says Shared, drawn HOLLOW.

    The repository tells the two apart (`_SITE_MARKS`: the label's own grants against every
    network above it), and the wire has to carry both halves: without the second, the label's card
    reads "this is the thing doing the controlling" over a share made on the network, a switch
    that is not there.
    """
    guest = sign_in(client, "guest", username="mark-network")
    sign_in(client, "admin")
    _share(
        client,
        object_type="site",
        object_id=reach.network,
        subject_user_id=guest,
        effect="share",
    )

    sites = {
        one["id"]: one for one in client.get("/api/sites", params={"limit": 200}).json()["items"]
    }
    assert (sites[reach.label]["shared"], sites[reach.label]["shared_here"]) == (True, False)
    assert (sites[reach.network]["shared"], sites[reach.network]["shared_here"]) == (True, True)


def test_a_share_on_a_photo_set_is_named_on_the_file_in_it(
    client: TestClient, library: Library, reach: Reach
) -> None:
    """A Photo Set can be shared, so the chain a file's grants are read from includes it."""
    guest = sign_in(client, "guest", username="sources-photo-set")
    sign_in(client, "admin")
    _share(
        client,
        object_type="photo_set",
        object_id=reach.photo_set,
        subject_user_id=guest,
        effect="share",
    )

    assert _sources(client, "item", library.first) == [("photo_set", "seeded set", True)]


def test_a_guest_s_own_collection_cannot_be_shared_with_another_guest(
    client: TestClient, library: Library
) -> None:
    """A guest's collection is theirs alone: a grant would hand one guest's shelf to another, so
    it is refused as no such collection, and nothing is stored or reaches the other guest."""
    owner = sign_in(client, "guest", username="shelf-owner")
    other = sign_in(client, "guest", username="shelf-other")
    shelf = "01HX0000000000000000SHELF1"
    write(
        db_path(client),
        [
            (
                "INSERT INTO collections (id, name, owner_id, created_at) VALUES (?, ?, ?, 0)",
                (shelf, "Kept for later", owner),
            )
        ],
    )
    sign_in(client, "admin")

    answer = client.put(
        "/api/sharing",
        json={
            "object_type": "collection",
            "object_id": shelf,
            "subject_user_id": other,
            "effect": "share",
        },
    )

    assert answer.status_code == 404, answer.text
    assert answer.json()["detail"] == "there's no such Collection"
    panel = client.get("/api/sharing", params={"object_type": "collection", "object_id": shelf})
    assert panel.status_code == 200 and panel.json() == []


# --- a thing that has gone ------------------------------------------------------------------------


@pytest.mark.parametrize("object_type", ["item", "folder", "tag", "person", "collection", "site"])
def test_sharing_something_that_has_gone_is_a_404_not_a_crash(
    client: TestClient, library: Library, object_type: str
) -> None:
    """A grant on a thing that is not there would record an act about nothing: the record refuses
    to write a subject it cannot name, and that refusal must not surface as a 500. The answer is
    that the thing has gone, in the kind's own word, before anything is written."""
    guest_id = sign_in(client, "guest")
    sign_in(client, "admin")
    gone = "01HX00000000000000000000GO"

    answer = client.put(
        "/api/sharing",
        json={
            "object_type": object_type,
            "object_id": gone,
            "subject_user_id": guest_id,
            "effect": "share",
        },
    )
    assert answer.status_code == 404, answer.text
    assert "there's no such" in answer.json()["detail"]
    assert (
        _revoke(
            client,
            object_type=object_type,
            object_id=gone,
            subject_user_id=guest_id,
            effect="share",
        )
        == 404
    )
