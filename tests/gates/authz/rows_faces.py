# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from tests.gates.authz.seeds import (
    A_DELETABLE_COLLECTION,
    A_DELETABLE_PHOTO_SET,
    A_DELETABLE_SITE,
    A_DELETABLE_SONG,
    A_FACE,
    A_LOOP,
    A_MERGED_SONG,
    A_PERSON,
    A_SONG,
    FAILED_JOB,
    Case,
    Policy,
)

ROWS: dict[tuple[str, str], Case] = {
    ("GET", "/api/faces/groups"): Case(Policy.ADMIN),
    ("GET", "/api/faces/{track_id}/crop"): Case(Policy.AUTHENTICATED, params={"track_id": A_FACE}),
    ("POST", "/api/faces/{track_id}/confirm"): Case(Policy.ADMIN, params={"track_id": A_FACE}),
    ("POST", "/api/faces/{track_id}/reject"): Case(Policy.ADMIN, params={"track_id": A_FACE}),
    ("POST", "/api/faces/groups/{pile_id}/ignore"): Case(
        Policy.ADMIN, params={"pile_id": "01HX0000000000000000000009"}
    ),
    ("GET", "/api/faces/groups/{pile_id}"): Case(
        Policy.ADMIN, params={"pile_id": "01HX0000000000000000000009"}
    ),
    ("GET", "/api/faces/groups/{pile_id}/tracks"): Case(
        Policy.ADMIN,
        params={"pile_id": "01HX0000000000000000000009"},
        answers_anyway=404,
    ),
    ("GET", "/api/faces/identified/people"): Case(Policy.ADMIN),
    ("GET", "/api/faces/to-check"): Case(Policy.ADMIN),
    ("GET", "/api/faces/identified/people/{person_id}"): Case(
        Policy.ADMIN, params={"person_id": A_PERSON}
    ),
    ("GET", "/api/faces/{track_id}/cover"): Case(Policy.AUTHENTICATED, params={"track_id": A_FACE}),
    ("GET", "/api/people/{person_id}/recognition"): Case(
        Policy.AUTHENTICATED, params={"person_id": A_PERSON}
    ),
    ("GET", "/api/faces/references/strength"): Case(Policy.ADMIN),
    ("GET", "/api/faces/work-left"): Case(Policy.ADMIN),
    ("POST", "/api/faces/name"): Case(Policy.ADMIN),
    ("POST", "/api/faces/accept"): Case(Policy.ADMIN),
    ("POST", "/api/faces/set-aside"): Case(Policy.ADMIN),
    ("POST", "/api/faces/different-people"): Case(
        Policy.ADMIN, body={"person_id": A_PERSON, "other_person_id": "no-such-person"}
    ),
    ("POST", "/api/faces/look-alikes/{person_id}/confirm"): Case(
        Policy.ADMIN, params={"person_id": A_PERSON}
    ),
    ("POST", "/api/faces/look-alikes/{person_id}/reject"): Case(
        Policy.ADMIN, params={"person_id": A_PERSON}
    ),
    ("POST", "/api/faces/naming"): Case(
        Policy.ADMIN, body={"person_id": A_PERSON, "asset_ids": ["no-such-file"]}
    ),
    ("POST", "/api/faces/may-be/{person_id}/confirm"): Case(
        Policy.ADMIN,
        params={"person_id": A_PERSON},
        body={"pile_ids": ["no-such-group"], "track_ids": ["no-such-face"]},
    ),
    ("POST", "/api/faces/may-be/{person_id}/reject"): Case(
        Policy.ADMIN,
        params={"person_id": A_PERSON},
        body={"pile_ids": ["no-such-group"], "track_ids": ["no-such-face"]},
    ),
    ("POST", "/api/faces/people/{person_id}/confirm-matches"): Case(
        Policy.ADMIN, params={"person_id": A_PERSON}
    ),
    ("POST", "/api/faces/people/{person_id}/reject-named"): Case(
        Policy.ADMIN, params={"person_id": A_PERSON}
    ),
    ("POST", "/api/faces/move"): Case(Policy.ADMIN),
    ("POST", "/api/faces/remove"): Case(Policy.ADMIN),
    ("POST", "/api/faces/regroup"): Case(Policy.ADMIN),
    ("POST", "/api/faces/groups/{pile_id}/restore"): Case(
        Policy.ADMIN, params={"pile_id": "01HX0000000000000000000009"}
    ),
    ("GET", "/api/tidy"): Case(Policy.ADMIN),
    ("POST", "/api/tidy/survey"): Case(Policy.ADMIN),
    ("GET", "/api/tidy/{name}/files"): Case(Policy.ADMIN, params={"name": "gone-files"}),
    ("POST", "/api/tidy/{name}"): Case(Policy.ADMIN, params={"name": "stranded-assets"}),
    ("POST", "/api/tidy/database/optimize"): Case(Policy.ADMIN),
    ("GET", "/api/faces/settings"): Case(Policy.ADMIN),
    ("POST", "/api/faces/weights/fetch"): Case(Policy.ADMIN),
    ("POST", "/api/faces/scan"): Case(Policy.ADMIN),
    ("GET", "/api/faces/starters"): Case(Policy.ADMIN),
    ("POST", "/api/faces/starters"): Case(Policy.ADMIN),
    ("GET", "/api/faces/known"): Case(Policy.ADMIN),
    ("POST", "/api/faces/packs/import"): Case(Policy.ADMIN),
    ("GET", "/api/faces/packs"): Case(Policy.ADMIN),
    ("DELETE", "/api/faces/packs/{pack_id}"): Case(
        Policy.ADMIN, params={"pack_id": "no-such-pack"}, answers_anyway=404
    ),
    ("GET", "/api/faces/subscriptions"): Case(Policy.ADMIN),
    ("POST", "/api/faces/subscriptions"): Case(
        Policy.ADMIN,
        body={"name": "Sample set", "address": "https://faces.example/set.zip"},
        answers_anyway=409,
    ),
    ("PATCH", "/api/faces/subscriptions/{subscription_id}"): Case(
        Policy.ADMIN,
        params={"subscription_id": "no-such-subscription"},
        body={"paused": True},
        answers_anyway=404,
    ),
    ("POST", "/api/faces/subscriptions/{subscription_id}/check"): Case(
        Policy.ADMIN, params={"subscription_id": "no-such-subscription"}, answers_anyway=404
    ),
    ("DELETE", "/api/faces/subscriptions/{subscription_id}"): Case(
        Policy.ADMIN, params={"subscription_id": "no-such-subscription"}, answers_anyway=404
    ),
    ("GET", "/api/faces/fingerprints/offers"): Case(Policy.ADMIN),
    ("GET", "/api/faces/fingerprints/waiting"): Case(Policy.ADMIN),
    ("DELETE", "/api/faces/fingerprints/waiting/{entry_id}"): Case(
        Policy.ADMIN, params={"entry_id": "no-such-entry"}, answers_anyway=404
    ),
    ("POST", "/api/faces/fingerprints/{entry_id}/person"): Case(
        Policy.ADMIN, params={"entry_id": "no-such-entry"}
    ),
    ("POST", "/api/faces/references/folder"): Case(Policy.ADMIN),
    ("POST", "/api/faces/references/folder/path"): Case(Policy.ADMIN, body={"path": "/nowhere"}),
    ("GET", "/api/faces/references/folder/{job_id}/left-out"): Case(
        Policy.ADMIN, params={"job_id": FAILED_JOB}
    ),
    ("POST", "/api/faces/packs/export"): Case(Policy.ADMIN),
    ("POST", "/api/faces/forget"): Case(Policy.ADMIN, destructive=True),
    ("DELETE", "/api/people/{person_id}"): Case(
        Policy.ADMIN, params={"person_id": A_PERSON}, destructive=True
    ),
    ("DELETE", "/api/collections/{collection_id}"): Case(
        Policy.ADMIN, params={"collection_id": A_DELETABLE_COLLECTION}, destructive=True
    ),
    ("DELETE", "/api/photo-sets/{photo_set_id}"): Case(
        Policy.ADMIN, params={"photo_set_id": A_DELETABLE_PHOTO_SET}, destructive=True
    ),
    ("DELETE", "/api/songs/{song_id}"): Case(
        Policy.ADMIN, params={"song_id": A_DELETABLE_SONG}, destructive=True
    ),
    ("POST", "/api/songs/merge"): Case(
        Policy.ADMIN, body={"into": A_SONG, "songs": [A_MERGED_SONG]}, destructive=True
    ),
    ("POST", "/api/loops/forget"): Case(
        Policy.AUTHENTICATED, body={"loop_ids": [A_LOOP]}, destructive=True
    ),
    ("DELETE", "/api/sites/{site_id}"): Case(
        Policy.ADMIN, params={"site_id": A_DELETABLE_SITE}, destructive=True
    ),
}
