# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from tests.gates.authz.seeds import (
    A_DELETABLE_STASH_BOX,
    A_LINKED_PERSON,
    A_PERSON,
    A_SITE,
    A_STASH_BOX,
    AN_ASSET,
    ART_CREATOR,
    MERGE_FROM,
    MERGE_INTO,
    SITE_MERGE_FROM,
    SITE_MERGE_INTO,
    Case,
    Policy,
)

ROWS: dict[tuple[str, str], Case] = {
    ("POST", "/api/downloads"): Case(Policy.ADMIN),
    ("GET", "/api/downloads"): Case(Policy.ADMIN),
    ("GET", "/api/downloads/facets"): Case(Policy.ADMIN, query={"facet": "site"}),
    ("GET", "/api/downloads/glance"): Case(Policy.ADMIN),
    ("GET", "/api/downloads/place"): Case(
        Policy.ADMIN, query={"row": "01HX0000000000000000000009"}
    ),
    ("POST", "/api/downloads/seen"): Case(Policy.ADMIN),
    ("POST", "/api/downloads/{download_id}/cancel"): Case(
        Policy.ADMIN, params={"download_id": "01HX0000000000000000000009"}
    ),
    ("POST", "/api/downloads/{download_id}/anyway"): Case(
        Policy.ADMIN, params={"download_id": "01HX0000000000000000000009"}
    ),
    ("POST", "/api/downloads/bulk-preview"): Case(Policy.ADMIN),
    ("POST", "/api/downloads/bulk"): Case(Policy.ADMIN),
    ("POST", "/api/downloads/links"): Case(Policy.ADMIN),
    ("POST", "/api/downloads/{download_id}/retry"): Case(
        Policy.ADMIN, params={"download_id": "01HX0000000000000000000009"}
    ),
    ("POST", "/api/downloads/{download_id}/first"): Case(
        Policy.ADMIN, params={"download_id": "01HX0000000000000000000009"}
    ),
    ("POST", "/api/downloads/{download_id}/remove"): Case(
        Policy.ADMIN, params={"download_id": "01HX0000000000000000000009"}
    ),
    ("POST", "/api/downloads/{download_id}/pause"): Case(
        Policy.ADMIN, params={"download_id": "01HX0000000000000000000009"}
    ),
    ("POST", "/api/downloads/{download_id}/resume"): Case(
        Policy.ADMIN, params={"download_id": "01HX0000000000000000000009"}
    ),
    ("POST", "/api/downloads/{download_id}/restore"): Case(
        Policy.ADMIN, params={"download_id": "01HX0000000000000000000009"}, answers_anyway=404
    ),
    ("GET", "/api/supported-sites"): Case(Policy.ADMIN),
    ("GET", "/api/download-tools"): Case(Policy.ADMIN),
    ("POST", "/api/download-tools/latest"): Case(Policy.ADMIN),
    ("GET", "/api/site-options"): Case(Policy.ADMIN),
    ("PUT", "/api/site-options/{scope}"): Case(Policy.ADMIN, params={"scope": "youtube"}),
    ("DELETE", "/api/site-options/{scope}"): Case(Policy.ADMIN, params={"scope": "youtube"}),
    ("POST", "/api/site-options/preview"): Case(Policy.ADMIN),
    ("GET", "/api/creator-art"): Case(Policy.ADMIN),
    ("GET", "/api/creator-art/{username}"): Case(Policy.ADMIN, params={"username": ART_CREATOR}),
    ("GET", "/api/downloads/{download_id}/files"): Case(
        Policy.ADMIN, params={"download_id": "01HX0000000000000000000009"}
    ),
    ("GET", "/api/stash-boxes"): Case(Policy.ADMIN),
    ("POST", "/api/stash-boxes"): Case(
        Policy.ADMIN, body={"name": "A box", "endpoint": "https://example.invalid/graphql"}
    ),
    ("PUT", "/api/stash-boxes/{box_id}"): Case(
        Policy.ADMIN, params={"box_id": A_STASH_BOX}, body={"enabled": True}
    ),
    ("DELETE", "/api/stash-boxes/{box_id}"): Case(
        Policy.ADMIN, params={"box_id": A_DELETABLE_STASH_BOX}
    ),
    ("PUT", "/api/stash-boxes/{box_id}/key"): Case(
        Policy.ADMIN, params={"box_id": A_STASH_BOX}, body={"api_key": "not-a-key"}
    ),
    ("DELETE", "/api/stash-boxes/{box_id}/answers"): Case(
        Policy.ADMIN, params={"box_id": A_STASH_BOX}
    ),
    ("POST", "/api/stash-boxes/{box_id}/check"): Case(Policy.ADMIN, params={"box_id": A_STASH_BOX}),
    ("GET", "/api/stash-boxes/{box_id}/picture"): Case(
        Policy.ADMIN,
        params={"box_id": A_STASH_BOX},
        query={"url": "https://stash-box.invalid/img/1"},
        answers_anyway=404,
    ),
    ("POST", "/api/stash-boxes/{box_id}/picture/keep"): Case(
        Policy.ADMIN,
        params={"box_id": A_STASH_BOX},
        body={"subject": "person", "local_id": MERGE_FROM},
        answers_anyway=404,
    ),
    ("POST", "/api/stash-boxes/enrich"): Case(
        Policy.ADMIN,
        body={"subject": "person", "ids": [MERGE_FROM]},
    ),
    ("GET", "/api/stash-boxes/look-up"): Case(Policy.ADMIN, query={"term": "nobody"}),
    ("GET", "/api/stash-boxes/recognise/{asset_id}"): Case(
        Policy.ADMIN, params={"asset_id": AN_ASSET}
    ),
    ("GET", "/api/stash-boxes/linked"): Case(Policy.AUTHENTICATED),
    ("GET", "/api/stash-boxes/undecided"): Case(Policy.AUTHENTICATED),
    ("GET", "/api/stash-boxes/creator-sites"): Case(Policy.ADMIN),
    ("POST", "/api/stash-boxes/creator-sites/{site_id}/username"): Case(
        Policy.ADMIN, params={"site_id": A_SITE}, answers_anyway=404
    ),
    ("POST", "/api/stash-boxes/creator-sites/{site_id}/site"): Case(
        Policy.ADMIN, params={"site_id": A_SITE}, answers_anyway=404
    ),
    ("GET", "/api/stash-boxes/links/{subject}/{local_id}"): Case(
        Policy.AUTHENTICATED, params={"subject": "person", "local_id": A_PERSON}
    ),
    ("GET", "/api/stash-boxes/enrichment/{subject}/{local_id}"): Case(
        Policy.AUTHENTICATED, params={"subject": "person", "local_id": A_PERSON}
    ),
    ("PUT", "/api/stash-boxes/enrichment/{subject}/{local_id}/keep-local"): Case(
        Policy.ADMIN,
        params={"subject": "person", "local_id": A_PERSON},
        body={"kept_local": True},
    ),
    ("GET", "/api/stash-boxes/search/{subject}"): Case(
        Policy.ADMIN, params={"subject": "person"}, query={"term": "nobody"}
    ),
    ("PUT", "/api/stash-boxes/links/{subject}/{local_id}/{box_id}"): Case(
        Policy.ADMIN,
        params={"subject": "person", "local_id": A_LINKED_PERSON, "box_id": A_STASH_BOX},
        body={"remote_id": "not-a-real-id"},
    ),
    ("POST", "/api/stash-boxes/links/{subject}/{local_id}/{box_id}/refresh"): Case(
        Policy.ADMIN,
        params={"subject": "person", "local_id": A_LINKED_PERSON, "box_id": A_STASH_BOX},
    ),
    ("GET", "/api/stash-boxes/record/{subject}/{local_id}"): Case(
        Policy.ADMIN, params={"subject": "person", "local_id": A_PERSON}
    ),
    ("POST", "/api/stash-boxes/links/{subject}/{local_id}/{box_id}/take"): Case(
        Policy.ADMIN,
        params={"subject": "person", "local_id": A_LINKED_PERSON, "box_id": A_STASH_BOX},
        body={"keys": []},
    ),
    ("DELETE", "/api/stash-boxes/links/{subject}/{local_id}/{box_id}"): Case(
        Policy.ADMIN,
        params={"subject": "person", "local_id": A_LINKED_PERSON, "box_id": A_STASH_BOX},
        destructive=True,
    ),
    ("POST", "/api/stash-boxes/scan"): Case(Policy.ADMIN, answers_anyway=409),
    ("GET", "/api/stash-boxes/matches"): Case(Policy.ADMIN),
    ("POST", "/api/stash-boxes/matches/apply"): Case(Policy.ADMIN, body={"matches": []}),
    ("POST", "/api/stash-boxes/matches/refuse"): Case(Policy.ADMIN, body={"matches": []}),
    ("POST", "/api/people/weigh-merge"): Case(
        Policy.ADMIN, body={"into": MERGE_INTO, "people": [MERGE_FROM, MERGE_INTO]}
    ),
    ("POST", "/api/people/merge"): Case(
        Policy.ADMIN,
        body={"into": MERGE_INTO, "people": [MERGE_FROM, MERGE_INTO]},
        destructive=True,
    ),
    ("POST", "/api/sites/weigh-merge"): Case(
        Policy.ADMIN,
        body={"into": SITE_MERGE_INTO, "sites": [SITE_MERGE_FROM, SITE_MERGE_INTO]},
    ),
    ("POST", "/api/sites/merge"): Case(
        Policy.ADMIN,
        body={"into": SITE_MERGE_INTO, "sites": [SITE_MERGE_FROM, SITE_MERGE_INTO]},
        destructive=True,
    ),
    ("GET", "/api/stash-boxes/disagreements"): Case(Policy.ADMIN),
    ("GET", "/api/stash-boxes/disagreements/{subject}/{local_id}"): Case(
        Policy.ADMIN, params={"subject": "person", "local_id": A_PERSON}
    ),
    ("POST", "/api/stash-boxes/disagreements/settle"): Case(
        Policy.ADMIN,
        body={
            "subject": "person",
            "local_id": A_PERSON,
            "key": "name",
            "box_id": A_STASH_BOX,
            "take_theirs": False,
        },
        answers_anyway=404,
    ),
    ("GET", "/api/site-connections"): Case(Policy.ADMIN),
    ("POST", "/api/site-connections"): Case(Policy.ADMIN),
    ("POST", "/api/site-connections/preview"): Case(Policy.ADMIN),
    ("POST", "/api/site-connections/{connection_id}/check"): Case(
        Policy.ADMIN, params={"connection_id": "01HX0000000000000000000009"}
    ),
    ("DELETE", "/api/site-connections/{connection_id}"): Case(
        Policy.ADMIN, params={"connection_id": "01HX0000000000000000000009"}
    ),
    ("GET", "/api/tunnels"): Case(Policy.ADMIN),
    ("POST", "/api/tunnels"): Case(Policy.ADMIN),
    ("PATCH", "/api/tunnels/{tunnel_id}"): Case(
        Policy.ADMIN, params={"tunnel_id": "01HX0000000000000000000009"}
    ),
    ("POST", "/api/tunnels/{tunnel_id}/config"): Case(
        Policy.ADMIN, params={"tunnel_id": "01HX0000000000000000000009"}
    ),
    ("POST", "/api/tunnels/{tunnel_id}/check"): Case(
        Policy.ADMIN, params={"tunnel_id": "01HX0000000000000000000009"}
    ),
    ("POST", "/api/tunnels/{tunnel_id}/start"): Case(
        Policy.ADMIN, params={"tunnel_id": "01HX0000000000000000000009"}
    ),
    ("POST", "/api/tunnels/{tunnel_id}/stop"): Case(
        Policy.ADMIN, params={"tunnel_id": "01HX0000000000000000000009"}
    ),
    ("DELETE", "/api/tunnels/{tunnel_id}"): Case(
        Policy.ADMIN, params={"tunnel_id": "01HX0000000000000000000009"}
    ),
    ("GET", "/api/download-routes"): Case(Policy.ADMIN),
    ("PUT", "/api/download-routes/{scope}"): Case(Policy.ADMIN, params={"scope": "reddit"}),
    ("DELETE", "/api/download-routes/{scope}"): Case(Policy.ADMIN, params={"scope": "reddit"}),
    ("POST", "/api/capture/import/file"): Case(Policy.ADMIN),
    ("POST", "/api/capture/import/url"): Case(Policy.ADMIN),
    ("POST", "/api/capture/import/clipboard"): Case(Policy.ADMIN),
}
