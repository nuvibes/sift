# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from tests.gates.authz.seeds import (
    A_COLLECTION,
    A_DECISION,
    A_FOLDER,
    A_LINK,
    A_LOOP,
    A_MERGED_SONG,
    A_PERSON,
    A_PHOTO_SET,
    A_SITE,
    A_SONG,
    A_TAG,
    A_USERNAME,
    AN_ALIAS,
    AN_ASSET,
    Case,
    Policy,
)

ROWS: dict[tuple[str, str], Case] = {
    ("GET", "/api/tags"): Case(Policy.AUTHENTICATED),
    ("POST", "/api/tags"): Case(Policy.ADMIN),
    ("GET", "/api/tags/{tag_id}"): Case(Policy.AUTHENTICATED, params={"tag_id": A_TAG}),
    ("GET", "/api/tags/{tag_id}/history"): Case(Policy.AUTHENTICATED, params={"tag_id": A_TAG}),
    ("PUT", "/api/tags/{tag_id}"): Case(Policy.ADMIN, params={"tag_id": A_TAG}),
    ("POST", "/api/tags/renames/{event_id}/undo"): Case(
        Policy.ADMIN, params={"event_id": A_DECISION}, answers_anyway=404
    ),
    ("POST", "/api/photo-sets/changes/{event_id}/undo"): Case(
        Policy.ADMIN, params={"event_id": A_DECISION}, answers_anyway=404
    ),
    ("DELETE", "/api/tags/{tag_id}"): Case(
        Policy.ADMIN, params={"tag_id": A_TAG}, destructive=True
    ),
    ("PUT", "/api/tags/{tag_id}/cover"): Case(Policy.ADMIN, params={"tag_id": A_TAG}),
    ("POST", "/api/tags/{tag_id}/cover-picture"): Case(Policy.ADMIN, params={"tag_id": A_TAG}),
    ("GET", "/api/tags/{tag_id}/cover"): Case(Policy.AUTHENTICATED, params={"tag_id": A_TAG}),
    ("PUT", "/api/tags/{tag_id}/vault"): Case(Policy.AUTHENTICATED, params={"tag_id": A_TAG}),
    ("PUT", "/api/tags/{tag_id}/favorite"): Case(Policy.AUTHENTICATED, params={"tag_id": A_TAG}),
    ("PUT", "/api/tags/{tag_id}/rating"): Case(Policy.AUTHENTICATED, params={"tag_id": A_TAG}),
    ("PUT", "/api/tags/{tag_id}/pin"): Case(Policy.AUTHENTICATED, params={"tag_id": A_TAG}),
    ("POST", "/api/assets/tags"): Case(Policy.ADMIN),
    ("GET", "/api/assets/{asset_id}/tags"): Case(
        Policy.AUTHENTICATED, params={"asset_id": AN_ASSET}
    ),
    ("PUT", "/api/assets/{asset_id}/rating"): Case(
        Policy.AUTHENTICATED, params={"asset_id": AN_ASSET}
    ),
    ("PUT", "/api/assets/{asset_id}/favorite"): Case(
        Policy.AUTHENTICATED, params={"asset_id": AN_ASSET}
    ),
    ("PUT", "/api/assets/{asset_id}/o-count"): Case(
        Policy.AUTHENTICATED, params={"asset_id": AN_ASSET}, body={"change": "up"}
    ),
    ("PUT", "/api/assets/{asset_id}/pin"): Case(
        Policy.AUTHENTICATED, params={"asset_id": AN_ASSET}, body={"pinned": True}
    ),
    ("POST", "/api/assets/rating"): Case(
        Policy.AUTHENTICATED, body={"asset_ids": [AN_ASSET], "rating": 3}
    ),
    ("POST", "/api/assets/favorite"): Case(
        Policy.AUTHENTICATED, body={"asset_ids": [AN_ASSET], "favorite": True}
    ),
    ("POST", "/api/assets/pin"): Case(
        Policy.AUTHENTICATED, body={"asset_ids": [AN_ASSET], "pinned": True}
    ),
    ("GET", "/api/people"): Case(Policy.AUTHENTICATED),
    ("POST", "/api/people"): Case(Policy.ADMIN),
    ("GET", "/api/people/{person_id}"): Case(Policy.AUTHENTICATED, params={"person_id": A_PERSON}),
    ("PUT", "/api/people/{person_id}"): Case(Policy.ADMIN, params={"person_id": A_PERSON}),
    ("PUT", "/api/people/{person_id}/vault"): Case(
        Policy.AUTHENTICATED, params={"person_id": A_PERSON}
    ),
    ("PUT", "/api/people/{person_id}/favorite"): Case(
        Policy.AUTHENTICATED, params={"person_id": A_PERSON}
    ),
    ("PUT", "/api/people/{person_id}/rating"): Case(
        Policy.AUTHENTICATED, params={"person_id": A_PERSON}
    ),
    ("PUT", "/api/people/{person_id}/pin"): Case(
        Policy.AUTHENTICATED, params={"person_id": A_PERSON}
    ),
    ("GET", "/api/people/{person_id}/tags"): Case(
        Policy.AUTHENTICATED, params={"person_id": A_PERSON}
    ),
    ("POST", "/api/people/{person_id}/tags"): Case(Policy.ADMIN, params={"person_id": A_PERSON}),
    ("PUT", "/api/people/{person_id}/cover"): Case(Policy.ADMIN, params={"person_id": A_PERSON}),
    ("POST", "/api/people/{person_id}/cover-picture"): Case(
        Policy.ADMIN, params={"person_id": A_PERSON}
    ),
    ("GET", "/api/people/{person_id}/cover"): Case(
        Policy.AUTHENTICATED, params={"person_id": A_PERSON}
    ),
    ("GET", "/api/people/resolve"): Case(Policy.AUTHENTICATED),
    ("GET", "/api/people/{person_id}/links"): Case(
        Policy.AUTHENTICATED, params={"person_id": A_PERSON}
    ),
    ("POST", "/api/people/{person_id}/links"): Case(
        Policy.ADMIN,
        params={"person_id": A_PERSON},
    ),
    ("DELETE", "/api/people/{person_id}/links/{link_id}"): Case(
        Policy.ADMIN, params={"person_id": A_PERSON, "link_id": A_LINK}
    ),
    ("GET", "/api/people/{person_id}/history"): Case(
        Policy.AUTHENTICATED, params={"person_id": A_PERSON}
    ),
    ("GET", "/api/people/{person_id}/history/{event_id}/files"): Case(
        Policy.AUTHENTICATED,
        params={"person_id": A_PERSON, "event_id": A_DECISION},
        answers_anyway=404,
    ),
    ("GET", "/api/sites/{site_id}/history"): Case(Policy.AUTHENTICATED, params={"site_id": A_SITE}),
    ("GET", "/api/sites/{site_id}/history/{event_id}/files"): Case(
        Policy.AUTHENTICATED,
        params={"site_id": A_SITE, "event_id": A_DECISION},
        answers_anyway=404,
    ),
    ("GET", "/api/people/{person_id}/aliases"): Case(
        Policy.AUTHENTICATED, params={"person_id": A_PERSON}
    ),
    ("POST", "/api/people/{person_id}/aliases"): Case(Policy.ADMIN, params={"person_id": A_PERSON}),
    ("GET", "/api/people/{person_id}/notes"): Case(
        Policy.AUTHENTICATED, params={"person_id": A_PERSON}
    ),
    ("DELETE", "/api/people/{person_id}/aliases/{alias_id}"): Case(
        Policy.ADMIN, params={"person_id": A_PERSON, "alias_id": AN_ALIAS}
    ),
    ("GET", "/api/assets/{asset_id}/people"): Case(
        Policy.AUTHENTICATED, params={"asset_id": AN_ASSET}
    ),
    ("POST", "/api/assets/people"): Case(Policy.ADMIN),
    ("POST", "/api/assets/sites"): Case(Policy.ADMIN),
    ("GET", "/api/assets/{asset_id}/filings"): Case(
        Policy.AUTHENTICATED, params={"asset_id": AN_ASSET}
    ),
    ("DELETE", "/api/assets/{asset_id}/filings/{username_id}"): Case(
        Policy.ADMIN, params={"asset_id": AN_ASSET, "username_id": A_USERNAME}
    ),
    ("GET", "/api/records/fields"): Case(Policy.AUTHENTICATED),
    ("GET", "/api/collections"): Case(Policy.AUTHENTICATED),
    ("POST", "/api/collections"): Case(Policy.AUTHENTICATED),
    ("GET", "/api/collections/{collection_id}"): Case(
        Policy.AUTHENTICATED, params={"collection_id": A_COLLECTION}
    ),
    ("GET", "/api/collections/{collection_id}/history"): Case(
        Policy.AUTHENTICATED, params={"collection_id": A_COLLECTION}
    ),
    ("GET", "/api/collections/{collection_id}/history/{event_id}/files"): Case(
        Policy.AUTHENTICATED,
        params={"collection_id": A_COLLECTION, "event_id": A_DECISION},
        answers_anyway=404,
    ),
    ("GET", "/api/collections/{collection_id}/made-by"): Case(
        Policy.AUTHENTICATED, params={"collection_id": A_COLLECTION}
    ),
    ("PUT", "/api/collections/{collection_id}"): Case(
        Policy.ADMIN, params={"collection_id": A_COLLECTION}, body={"name": "renamed"}
    ),
    ("PUT", "/api/collections/{collection_id}/vault"): Case(
        Policy.AUTHENTICATED, params={"collection_id": A_COLLECTION}
    ),
    ("PUT", "/api/collections/{collection_id}/favorite"): Case(
        Policy.AUTHENTICATED, params={"collection_id": A_COLLECTION}
    ),
    ("PUT", "/api/collections/{collection_id}/rating"): Case(
        Policy.AUTHENTICATED, params={"collection_id": A_COLLECTION}
    ),
    ("PUT", "/api/collections/{collection_id}/pin"): Case(
        Policy.AUTHENTICATED, params={"collection_id": A_COLLECTION}
    ),
    ("GET", "/api/collections/{collection_id}/tags"): Case(
        Policy.AUTHENTICATED, params={"collection_id": A_COLLECTION}
    ),
    ("POST", "/api/collections/{collection_id}/tags"): Case(
        Policy.ADMIN, params={"collection_id": A_COLLECTION}
    ),
    ("GET", "/api/collections/{collection_id}/items"): Case(
        Policy.AUTHENTICATED, params={"collection_id": A_COLLECTION}
    ),
    ("POST", "/api/collections/{collection_id}/items"): Case(
        Policy.ADMIN,
        params={"collection_id": A_COLLECTION},
        body={"asset_ids": [AN_ASSET], "action": "add"},
    ),
    ("GET", "/api/collections/{collection_id}/cover"): Case(
        Policy.AUTHENTICATED, params={"collection_id": A_COLLECTION}
    ),
    ("PUT", "/api/collections/{collection_id}/cover"): Case(
        Policy.ADMIN, params={"collection_id": A_COLLECTION}, body={}
    ),
    ("POST", "/api/collections/{collection_id}/cover-picture"): Case(
        Policy.ADMIN, params={"collection_id": A_COLLECTION}
    ),
    ("GET", "/api/photo-sets"): Case(Policy.AUTHENTICATED),
    ("POST", "/api/photo-sets"): Case(Policy.ADMIN),
    ("POST", "/api/photo-sets/from-folders"): Case(Policy.ADMIN),
    ("GET", "/api/photo-sets/zips"): Case(Policy.ADMIN, query={"folder": "a-folder"}),
    ("GET", "/api/photo-sets/{photo_set_id}"): Case(
        Policy.AUTHENTICATED, params={"photo_set_id": A_PHOTO_SET}
    ),
    ("GET", "/api/photo-sets/{photo_set_id}/history"): Case(
        Policy.AUTHENTICATED, params={"photo_set_id": A_PHOTO_SET}
    ),
    ("GET", "/api/photo-sets/{photo_set_id}/history/{event_id}/files"): Case(
        Policy.AUTHENTICATED,
        params={"photo_set_id": A_PHOTO_SET, "event_id": A_DECISION},
        answers_anyway=404,
    ),
    ("GET", "/api/photo-sets/{photo_set_id}/made-by"): Case(
        Policy.AUTHENTICATED, params={"photo_set_id": A_PHOTO_SET}
    ),
    ("PUT", "/api/photo-sets/{photo_set_id}"): Case(
        Policy.ADMIN, params={"photo_set_id": A_PHOTO_SET}
    ),
    ("PUT", "/api/photo-sets/{photo_set_id}/notes"): Case(
        Policy.ADMIN, params={"photo_set_id": A_PHOTO_SET}
    ),
    ("GET", "/api/photo-sets/{photo_set_id}/cover"): Case(
        Policy.AUTHENTICATED, params={"photo_set_id": A_PHOTO_SET}
    ),
    ("PUT", "/api/photo-sets/{photo_set_id}/cover"): Case(
        Policy.ADMIN, params={"photo_set_id": A_PHOTO_SET}
    ),
    ("POST", "/api/photo-sets/{photo_set_id}/cover-picture"): Case(
        Policy.ADMIN, params={"photo_set_id": A_PHOTO_SET}
    ),
    ("PUT", "/api/photo-sets/{photo_set_id}/vault"): Case(
        Policy.AUTHENTICATED, params={"photo_set_id": A_PHOTO_SET}
    ),
    ("PUT", "/api/photo-sets/{photo_set_id}/favorite"): Case(
        Policy.AUTHENTICATED, params={"photo_set_id": A_PHOTO_SET}
    ),
    ("PUT", "/api/photo-sets/{photo_set_id}/rating"): Case(
        Policy.AUTHENTICATED, params={"photo_set_id": A_PHOTO_SET}
    ),
    ("PUT", "/api/photo-sets/{photo_set_id}/pin"): Case(
        Policy.AUTHENTICATED, params={"photo_set_id": A_PHOTO_SET}
    ),
    ("POST", "/api/photo-sets/{photo_set_id}/items"): Case(
        Policy.ADMIN, params={"photo_set_id": A_PHOTO_SET}
    ),
    ("GET", "/api/photo-sets/{photo_set_id}/tags"): Case(
        Policy.AUTHENTICATED, params={"photo_set_id": A_PHOTO_SET}
    ),
    ("POST", "/api/photo-sets/{photo_set_id}/tags"): Case(
        Policy.ADMIN, params={"photo_set_id": A_PHOTO_SET}
    ),
    ("GET", "/api/songs"): Case(Policy.AUTHENTICATED),
    ("GET", "/api/songs/facets"): Case(Policy.AUTHENTICATED, query={"facet": "created"}),
    ("POST", "/api/songs"): Case(Policy.ADMIN),
    ("GET", "/api/songs/{song_id}"): Case(Policy.AUTHENTICATED, params={"song_id": A_SONG}),
    ("GET", "/api/songs/{song_id}/history"): Case(Policy.AUTHENTICATED, params={"song_id": A_SONG}),
    ("GET", "/api/songs/{song_id}/history/{event_id}/files"): Case(
        Policy.AUTHENTICATED,
        params={"song_id": A_SONG, "event_id": A_DECISION},
        answers_anyway=404,
    ),
    ("GET", "/api/songs/{song_id}/made-by"): Case(Policy.AUTHENTICATED, params={"song_id": A_SONG}),
    ("PUT", "/api/songs/{song_id}"): Case(Policy.ADMIN, params={"song_id": A_SONG}),
    ("PUT", "/api/songs/{song_id}/notes"): Case(Policy.ADMIN, params={"song_id": A_SONG}),
    ("GET", "/api/songs/{song_id}/cover"): Case(Policy.AUTHENTICATED, params={"song_id": A_SONG}),
    ("PUT", "/api/songs/{song_id}/cover"): Case(Policy.ADMIN, params={"song_id": A_SONG}),
    ("POST", "/api/songs/{song_id}/cover-picture"): Case(Policy.ADMIN, params={"song_id": A_SONG}),
    ("PUT", "/api/songs/{song_id}/favorite"): Case(
        Policy.AUTHENTICATED, params={"song_id": A_SONG}
    ),
    ("PUT", "/api/songs/{song_id}/rating"): Case(Policy.AUTHENTICATED, params={"song_id": A_SONG}),
    ("PUT", "/api/songs/{song_id}/pin"): Case(Policy.AUTHENTICATED, params={"song_id": A_SONG}),
    ("POST", "/api/songs/{song_id}/files"): Case(Policy.ADMIN, params={"song_id": A_SONG}),
    ("PUT", "/api/songs/{song_id}/vault"): Case(Policy.AUTHENTICATED, params={"song_id": A_SONG}),
    ("PUT", "/api/songs/{song_id}/artists"): Case(Policy.ADMIN, params={"song_id": A_SONG}),
    ("PUT", "/api/artists/{artist_id}"): Case(Policy.ADMIN, params={"artist_id": A_SONG}),
    ("POST", "/api/songs/weigh-merge"): Case(
        Policy.ADMIN, body={"into": A_SONG, "songs": [A_MERGED_SONG]}
    ),
    ("GET", "/api/loops"): Case(Policy.AUTHENTICATED),
    ("POST", "/api/loops"): Case(Policy.AUTHENTICATED),
    ("GET", "/api/loops/{loop_id}"): Case(Policy.AUTHENTICATED, params={"loop_id": A_LOOP}),
    ("PUT", "/api/loops/{loop_id}"): Case(Policy.ADMIN, params={"loop_id": A_LOOP}, body={}),
    ("GET", "/api/loops/{loop_id}/thumb"): Case(Policy.AUTHENTICATED, params={"loop_id": A_LOOP}),
    ("GET", "/api/loops/{loop_id}/tags"): Case(Policy.AUTHENTICATED, params={"loop_id": A_LOOP}),
    ("POST", "/api/loops/{loop_id}/tags"): Case(Policy.ADMIN, params={"loop_id": A_LOOP}),
    ("GET", "/api/related/{kind}/{entity_id}"): Case(
        Policy.AUTHENTICATED, params={"kind": "person", "entity_id": A_PERSON}
    ),
    ("GET", "/api/vault"): Case(Policy.AUTHENTICATED),
    ("POST", "/api/vault/unlock"): Case(Policy.AUTHENTICATED),
    ("POST", "/api/vault/lock"): Case(Policy.AUTHENTICATED),
    ("PUT", "/api/assets/{asset_id}/vault"): Case(
        Policy.AUTHENTICATED, params={"asset_id": AN_ASSET}
    ),
    ("POST", "/api/assets/vault"): Case(
        Policy.AUTHENTICATED, body={"asset_ids": [AN_ASSET], "vault": False}
    ),
    ("PUT", "/api/folders/{folder_id}/vault"): Case(
        Policy.AUTHENTICATED, params={"folder_id": A_FOLDER}
    ),
    ("GET", "/api/usernames"): Case(Policy.AUTHENTICATED),
    ("PUT", "/api/usernames/{username_id}"): Case(Policy.ADMIN, params={"username_id": A_USERNAME}),
    ("POST", "/api/usernames/{username_id}/person"): Case(
        Policy.ADMIN,
        params={"username_id": A_USERNAME},
        body={"person_id": A_PERSON},
    ),
    ("DELETE", "/api/usernames/{username_id}/person"): Case(
        Policy.ADMIN, params={"username_id": A_USERNAME}, destructive=True
    ),
    ("GET", "/api/sites"): Case(Policy.AUTHENTICATED),
    ("POST", "/api/sites"): Case(Policy.ADMIN),
    ("GET", "/api/sites/{site_id}"): Case(Policy.AUTHENTICATED, params={"site_id": A_SITE}),
    ("PUT", "/api/sites/{site_id}"): Case(Policy.ADMIN, params={"site_id": A_SITE}),
    ("PUT", "/api/sites/{site_id}/vault"): Case(Policy.AUTHENTICATED, params={"site_id": A_SITE}),
    ("PUT", "/api/sites/{site_id}/favorite"): Case(
        Policy.AUTHENTICATED, params={"site_id": A_SITE}
    ),
    ("PUT", "/api/sites/{site_id}/rating"): Case(Policy.AUTHENTICATED, params={"site_id": A_SITE}),
    ("PUT", "/api/sites/{site_id}/pin"): Case(Policy.AUTHENTICATED, params={"site_id": A_SITE}),
    ("GET", "/api/sites/{site_id}/tags"): Case(Policy.AUTHENTICATED, params={"site_id": A_SITE}),
    ("POST", "/api/sites/{site_id}/tags"): Case(Policy.ADMIN, params={"site_id": A_SITE}),
    ("GET", "/api/sites/{site_id}/cover"): Case(Policy.AUTHENTICATED, params={"site_id": A_SITE}),
    ("PUT", "/api/sites/{site_id}/cover"): Case(Policy.ADMIN, params={"site_id": A_SITE}),
    ("POST", "/api/sites/{site_id}/cover-picture"): Case(Policy.ADMIN, params={"site_id": A_SITE}),
    ("PUT", "/api/sites/{site_id}/details"): Case(Policy.ADMIN, params={"site_id": A_SITE}),
    ("GET", "/api/sites/icons/{slug}"): Case(Policy.AUTHENTICATED, params={"slug": "onlyfans"}),
    ("GET", "/api/sites/icons/for"): Case(Policy.AUTHENTICATED, query={"host": "onlyfans.com"}),
    ("GET", "/api/search/suggest"): Case(Policy.AUTHENTICATED),
    ("GET", "/api/search/parse"): Case(Policy.AUTHENTICATED),
    ("GET", "/api/search/named"): Case(Policy.AUTHENTICATED),
    ("GET", "/api/search/names-now"): Case(Policy.AUTHENTICATED),
    ("POST", "/api/search/history"): Case(Policy.AUTHENTICATED),
    ("DELETE", "/api/search/history"): Case(Policy.AUTHENTICATED),
    ("POST", "/api/search/opened"): Case(Policy.AUTHENTICATED),
    ("GET", "/api/search/saved"): Case(Policy.AUTHENTICATED),
    ("POST", "/api/search/saved"): Case(Policy.AUTHENTICATED),
    ("DELETE", "/api/search/saved/{saved_id}"): Case(
        Policy.AUTHENTICATED, params={"saved_id": "01HX0000000000000000000091"}
    ),
    ("PATCH", "/api/search/saved/{saved_id}"): Case(
        Policy.AUTHENTICATED, params={"saved_id": "01HX0000000000000000000091"}
    ),
    ("PUT", "/api/search/saved/{saved_id}/opens-with"): Case(
        Policy.AUTHENTICATED,
        params={"saved_id": "01HX0000000000000000000091"},
        body={"wall": "favorites"},
        answers_anyway=404,
    ),
}
