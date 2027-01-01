# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from tests.gates.authz.seeds import (
    A_DEDUP_CANDIDATE,
    A_FOLDER,
    A_SUGGESTION,
    AN_ASSET,
    ANOTHER_SUGGESTION,
    DELETABLE_ASSET,
    Case,
    Policy,
)

ROWS: dict[tuple[str, str], Case] = {
    ("GET", "/api/assets"): Case(Policy.AUTHENTICATED),
    ("GET", "/api/assets/facets"): Case(
        Policy.AUTHENTICATED, query={"facet": "photo_sets", "match": "c"}
    ),
    ("GET", "/api/assets/facets/columns"): Case(Policy.AUTHENTICATED, query={"facet": "media"}),
    ("GET", "/api/people/facets"): Case(
        Policy.AUTHENTICATED, query={"facet": "tags", "match": "c"}
    ),
    ("GET", "/api/sites/facets"): Case(Policy.AUTHENTICATED, query={"facet": "linked"}),
    ("GET", "/api/tags/facets"): Case(Policy.AUTHENTICATED, query={"facet": "category"}),
    ("GET", "/api/collections/facets"): Case(Policy.AUTHENTICATED, query={"facet": "mine"}),
    ("GET", "/api/photo-sets/facets"): Case(Policy.AUTHENTICATED, query={"facet": "sharing"}),
    ("POST", "/api/assets/memberships"): Case(Policy.AUTHENTICATED, body={"asset_ids": [AN_ASSET]}),
    ("POST", "/api/assets/sizes"): Case(Policy.AUTHENTICATED, body={"asset_ids": [AN_ASSET]}),
    ("POST", "/api/selections"): Case(Policy.AUTHENTICATED, answers_anyway=409),
    ("GET", "/api/selections/{selection_id}"): Case(
        Policy.AUTHENTICATED, params={"selection_id": "no-such-selection"}, answers_anyway=404
    ),
    ("DELETE", "/api/selections/{selection_id}"): Case(
        Policy.AUTHENTICATED, params={"selection_id": "no-such-selection"}, answers_anyway=404
    ),
    ("GET", "/api/assets/random"): Case(Policy.AUTHENTICATED),
    ("GET", "/api/assets/{asset_id}"): Case(Policy.AUTHENTICATED, params={"asset_id": AN_ASSET}),
    ("PUT", "/api/assets/{asset_id}"): Case(
        Policy.ADMIN, params={"asset_id": AN_ASSET}, body={"title": "A name"}
    ),
    ("GET", "/api/assets/{asset_id}/history"): Case(
        Policy.AUTHENTICATED, params={"asset_id": AN_ASSET}
    ),
    ("GET", "/api/assets/{asset_id}/thumb"): Case(
        Policy.AUTHENTICATED, params={"asset_id": AN_ASSET}
    ),
    ("GET", "/api/assets/{asset_id}/preview"): Case(
        Policy.AUTHENTICATED, params={"asset_id": AN_ASSET}
    ),
    ("GET", "/api/assets/{asset_id}/sprite"): Case(
        Policy.AUTHENTICATED, params={"asset_id": AN_ASSET}
    ),
    ("GET", "/api/assets/{asset_id}/save-to-device"): Case(
        Policy.AUTHENTICATED, params={"asset_id": AN_ASSET}
    ),
    ("GET", "/api/save-log"): Case(Policy.ADMIN),
    ("POST", "/api/assets/{asset_id}/playback"): Case(
        Policy.AUTHENTICATED, params={"asset_id": AN_ASSET}
    ),
    ("GET", "/api/assets/{asset_id}/stream"): Case(
        Policy.AUTHENTICATED, params={"asset_id": AN_ASSET}
    ),
    ("GET", "/api/assets/{asset_id}/rendition"): Case(
        Policy.AUTHENTICATED, params={"asset_id": AN_ASSET}
    ),
    ("GET", "/api/assets/{asset_id}/local-file"): Case(
        Policy.AUTHENTICATED, params={"asset_id": AN_ASSET}
    ),
    ("GET", "/api/assets/{asset_id}/where"): Case(Policy.ADMIN, params={"asset_id": AN_ASSET}),
    ("GET", "/api/assets/{asset_id}/outgoing"): Case(
        Policy.AUTHENTICATED, params={"asset_id": AN_ASSET}
    ),
    ("GET", "/api/assets/{asset_id}/hls/master.m3u8"): Case(
        Policy.AUTHENTICATED, params={"asset_id": AN_ASSET}
    ),
    ("GET", "/api/assets/{asset_id}/hls/index.m3u8"): Case(
        Policy.AUTHENTICATED, params={"asset_id": AN_ASSET}
    ),
    ("GET", "/api/assets/{asset_id}/hls/{segment}"): Case(
        Policy.AUTHENTICATED, params={"asset_id": AN_ASSET, "segment": "0.m4s"}
    ),
    ("POST", "/api/assets/{asset_id}/view"): Case(
        Policy.AUTHENTICATED, params={"asset_id": AN_ASSET}
    ),
    ("GET", "/api/assets/{asset_id}/replays"): Case(
        Policy.AUTHENTICATED, params={"asset_id": AN_ASSET}
    ),
    ("DELETE", "/api/assets/{asset_id}"): Case(Policy.ADMIN, params={"asset_id": DELETABLE_ASSET}),
    ("DELETE", "/api/folders/{folder_id}"): Case(Policy.ADMIN, params={"folder_id": A_FOLDER}),
    ("POST", "/api/assets/delete"): Case(
        Policy.ADMIN,
        body={"asset_ids": [DELETABLE_ASSET], "mode": "sift"},
        destructive=True,
    ),
    ("POST", "/api/assets/delete/check"): Case(Policy.ADMIN, body={"asset_ids": [AN_ASSET]}),
    ("POST", "/api/assets/delete/progress"): Case(
        Policy.ADMIN, body={"job_id": "no-such-task", "asset_ids": [AN_ASSET]}
    ),
    ("GET", "/api/assets/{asset_id}/similar"): Case(
        Policy.AUTHENTICATED, params={"asset_id": AN_ASSET}
    ),
    ("GET", "/api/semantic/status"): Case(Policy.ADMIN),
    ("GET", "/api/semantic/available"): Case(Policy.AUTHENTICATED),
    ("POST", "/api/semantic/prepare"): Case(Policy.AUTHENTICATED),
    ("GET", "/api/semantic/coverage"): Case(Policy.AUTHENTICATED),
    ("POST", "/api/semantic/models/fetch"): Case(Policy.ADMIN),
    ("DELETE", "/api/semantic/index"): Case(Policy.ADMIN),
    ("GET", "/api/semantic/switch/held-back"): Case(Policy.ADMIN),
    ("POST", "/api/semantic/switch"): Case(Policy.ADMIN),
    ("POST", "/api/semantic/switch/now"): Case(Policy.ADMIN),
    ("DELETE", "/api/semantic/switch"): Case(Policy.ADMIN),
    ("GET", "/api/assets/{asset_id}/same-music"): Case(
        Policy.AUTHENTICATED, params={"asset_id": AN_ASSET}
    ),
    ("GET", "/api/music/lookup"): Case(Policy.ADMIN),
    ("PUT", "/api/music/lookup/key"): Case(
        Policy.ADMIN, body={"key": "not-a-key"}, destructive=True
    ),
    ("DELETE", "/api/music/lookup/key"): Case(Policy.ADMIN),
    ("POST", "/api/music/lookup/check"): Case(Policy.ADMIN),
    ("POST", "/api/music/lookup/files"): Case(
        Policy.ADMIN, body={"asset_ids": [AN_ASSET]}, answers_anyway=409
    ),
    ("POST", "/api/music/lookup/again"): Case(Policy.ADMIN, answers_anyway=409),
    ("POST", "/api/swap/start"): Case(Policy.ADMIN),
    ("POST", "/api/swap/join"): Case(Policy.ADMIN),
    ("GET", "/api/swap/sessions/{session_id}"): Case(
        Policy.ADMIN, params={"session_id": "no-such-swap"}, answers_anyway=404
    ),
    ("POST", "/api/swap/sessions/{session_id}/code"): Case(
        Policy.ADMIN,
        params={"session_id": "no-such-swap"},
        body={"match": True},
        answers_anyway=404,
    ),
    ("POST", "/api/swap/sessions/{session_id}/end"): Case(
        Policy.ADMIN, params={"session_id": "no-such-swap"}, answers_anyway=404
    ),
    ("GET", "/api/swap/device"): Case(Policy.ADMIN),
    ("POST", "/api/swap/requests"): Case(Policy.AUTHENTICATED, body={"asset_ids": [AN_ASSET]}),
    ("GET", "/api/swap/requests/mine"): Case(Policy.AUTHENTICATED),
    ("GET", "/api/swap/requests/{request_id}/files"): Case(
        Policy.AUTHENTICATED, params={"request_id": "nosuchrequest"}, answers_anyway=404
    ),
    ("POST", "/api/swap/requests/{request_id}/withdraw"): Case(
        Policy.AUTHENTICATED, params={"request_id": "nosuchrequest"}, answers_anyway=404
    ),
    ("GET", "/api/swap/requests"): Case(Policy.ADMIN),
    ("GET", "/api/swap/requests/{request_id}/sent"): Case(
        Policy.ADMIN, params={"request_id": "nosuchrequest"}, answers_anyway=404
    ),
    ("GET", "/api/swap/sent"): Case(Policy.ADMIN),
    ("GET", "/api/swap/sent/{guest_id}"): Case(Policy.ADMIN, params={"guest_id": "nosuchguest"}),
    ("POST", "/api/swap/requests/{request_id}/approve"): Case(
        Policy.ADMIN,
        params={"request_id": "nosuchrequest"},
        body={"tunnel_id": "no-such-tunnel"},
        answers_anyway=404,
    ),
    ("POST", "/api/swap/requests/{request_id}/decline"): Case(
        Policy.ADMIN, params={"request_id": "nosuchrequest"}, answers_anyway=404
    ),
    ("POST", "/api/swap/requests/{request_id}/decline/undo"): Case(
        Policy.ADMIN, params={"request_id": "nosuchrequest"}, answers_anyway=404
    ),
    ("GET", "/api/swap/partners"): Case(Policy.ADMIN),
    ("GET", "/api/swap/past"): Case(Policy.ADMIN),
    ("GET", "/api/swap/running"): Case(Policy.ADMIN),
    ("GET", "/api/swap/partners/{device}/again"): Case(
        Policy.ADMIN, params={"device": "no-such-device"}, answers_anyway=404
    ),
    ("PUT", "/api/swap/partners/{device}"): Case(
        Policy.ADMIN, params={"device": "no-such-device"}, body={"name": "A"}, answers_anyway=404
    ),
    ("DELETE", "/api/swap/partners/{device}"): Case(
        Policy.ADMIN, params={"device": "no-such-device"}, answers_anyway=404
    ),
    ("GET", "/api/swap/keep-out/{subject}/{local_id}"): Case(
        Policy.ADMIN,
        params={"subject": "person", "local_id": "no-such-person"},
        answers_anyway=404,
    ),
    ("PUT", "/api/swap/keep-out/{subject}/{local_id}"): Case(
        Policy.ADMIN,
        params={"subject": "person", "local_id": "no-such-person"},
        body={"kept_out": True},
        answers_anyway=404,
    ),
    ("POST", "/api/swap/device/reset"): Case(Policy.ADMIN, destructive=True),
    ("POST", "/api/swap/sessions/{session_id}/take"): Case(
        Policy.ADMIN,
        params={"session_id": "no-such-swap"},
        body={"skipped": [], "unticked": []},
        answers_anyway=404,
    ),
    ("POST", "/api/swap/sessions/{session_id}/weigh"): Case(
        Policy.ADMIN,
        params={"session_id": "no-such-swap"},
        body={"skipped": [], "unticked": []},
        answers_anyway=404,
    ),
    ("GET", "/api/swap/sessions/{session_id}/groups/{key}/files"): Case(
        Policy.ADMIN, params={"session_id": "no-such-swap", "key": "loose"}, answers_anyway=404
    ),
    ("GET", "/api/swap/sessions/{session_id}/shared-files"): Case(
        Policy.ADMIN, params={"session_id": "no-such-swap"}, answers_anyway=404
    ),
    ("GET", "/api/swap/sessions/{session_id}/refused-files"): Case(
        Policy.ADMIN, params={"session_id": "no-such-swap"}, answers_anyway=404
    ),
    ("GET", "/api/swap/sessions/{session_id}/added-files"): Case(
        Policy.ADMIN, params={"session_id": "no-such-swap"}, answers_anyway=404
    ),
    ("POST", "/api/swap/token/read"): Case(
        Policy.ADMIN, body={"token": "not-a-token"}, answers_anyway=409
    ),
    ("POST", "/api/swap/sessions/{session_id}/retry"): Case(
        Policy.ADMIN, params={"session_id": "no-such-swap"}, answers_anyway=404
    ),
    ("GET", "/api/swap/receipts/{session_id}"): Case(
        Policy.ADMIN, params={"session_id": "no-such-swap"}, answers_anyway=404
    ),
    ("GET", "/api/swap/receipts/{session_id}/listed/{which}"): Case(
        Policy.ADMIN,
        params={"session_id": "no-such-swap", "which": "refused"},
        answers_anyway=404,
    ),
    ("POST", "/api/swap/receipts/{session_id}/undo"): Case(
        Policy.ADMIN, params={"session_id": "no-such-swap"}, destructive=True, answers_anyway=404
    ),
    ("POST", "/api/swap/weigh"): Case(Policy.ADMIN, body={"chosen": []}),
    ("POST", "/api/swap/weigh/left-out"): Case(Policy.ADMIN, body={"chosen": []}),
    ("GET", "/api/swap/tunnels"): Case(Policy.ADMIN),
    ("POST", "/api/swap/tunnels/{tunnel_id}/probe"): Case(
        Policy.ADMIN,
        params={"tunnel_id": "no-such-tunnel"},
        body={"seconds": 5},
        answers_anyway=409,
    ),
    ("GET", "/api/swap/tunnels/{tunnel_id}/probe"): Case(
        Policy.ADMIN, params={"tunnel_id": "no-such-tunnel"}, answers_anyway=404
    ),
    ("DELETE", "/api/swap/tunnels/{tunnel_id}/probe"): Case(
        Policy.ADMIN, params={"tunnel_id": "no-such-tunnel"}, destructive=True
    ),
    ("POST", "/api/swap/tunnels/{tunnel_id}/probe/send"): Case(
        Policy.ADMIN,
        params={"tunnel_id": "no-such-tunnel"},
        body={"address": "127.0.0.1", "port": 9, "secret": "00" * 32, "seconds": 1, "streams": 1},
        answers_anyway=409,
    ),
    ("GET", "/api/swap/people/{person_id}/held-faces"): Case(
        Policy.ADMIN, params={"person_id": "no-such-person"}, answers_anyway=404
    ),
    ("POST", "/api/swap/people/{person_id}/held-faces"): Case(
        Policy.ADMIN, params={"person_id": "no-such-person"}, answers_anyway=404
    ),
    ("GET", "/api/watermarks/status"): Case(Policy.ADMIN),
    ("POST", "/api/watermarks/models/fetch"): Case(Policy.ADMIN),
    ("DELETE", "/api/watermarks/reads"): Case(Policy.ADMIN),
    ("GET", "/api/dedup/groups"): Case(Policy.ADMIN),
    ("GET", "/api/dedup/groups/{method}/{first}"): Case(
        Policy.ADMIN,
        params={"method": "phash", "first": A_DEDUP_CANDIDATE},
        answers_anyway=404,
    ),
    ("GET", "/api/dedup/groups/{method}/{first}/missing"): Case(
        Policy.ADMIN,
        params={"method": "phash", "first": A_DEDUP_CANDIDATE},
        answers_anyway=404,
    ),
    ("POST", "/api/dedup/groups/confirm"): Case(Policy.ADMIN, body={"groups": []}),
    ("POST", "/api/dedup/groups/dismiss"): Case(Policy.ADMIN, body={"groups": []}),
    ("GET", "/api/dedup/carry"): Case(Policy.ADMIN),
    ("POST", "/api/dedup/carry/all"): Case(Policy.ADMIN),
    ("GET", "/api/suggestions"): Case(Policy.ADMIN),
    ("GET", "/api/suggestions/filed"): Case(Policy.ADMIN),
    ("GET", "/api/suggestions/filenames"): Case(Policy.ADMIN),
    ("GET", "/api/suggestions/showing-others"): Case(Policy.ADMIN),
    ("POST", "/api/suggestions/showing-others/{person_id}"): Case(
        Policy.ADMIN,
        params={"person_id": "01ZZZZZZZZZZZZZZZZZZZZZZZY"},
        body={"answer": "yes"},
    ),
    ("POST", "/api/suggestions/filenames/{username_id}/undo"): Case(
        Policy.ADMIN, params={"username_id": "01ZZZZZZZZZZZZZZZZZZZZZZZZ"}
    ),
    ("POST", "/api/suggestions/filed/{folder_id}/people/{person_id}/undo"): Case(
        Policy.ADMIN,
        params={
            "folder_id": "01ZZZZZZZZZZZZZZZZZZZZZZZZ",
            "person_id": "01ZZZZZZZZZZZZZZZZZZZZZZZY",
        },
    ),
    ("POST", "/api/suggestions/{claim_id}/confirm"): Case(
        Policy.ADMIN, params={"claim_id": A_SUGGESTION}
    ),
    ("GET", "/api/suggestions/{claim_id}/odd"): Case(
        Policy.ADMIN, params={"claim_id": A_SUGGESTION}
    ),
    ("POST", "/api/suggestions/{claim_id}/reject"): Case(
        Policy.ADMIN, params={"claim_id": ANOTHER_SUGGESTION}
    ),
    ("POST", "/api/suggestions/folder/{folder_id}"): Case(
        Policy.ADMIN, params={"folder_id": "01ZZZZZZZZZZZZZZZZZZZZZZZZ"}
    ),
    ("GET", "/api/reclaim"): Case(Policy.ADMIN),
    ("POST", "/api/reclaim/{asset_id}/release"): Case(Policy.ADMIN, params={"asset_id": AN_ASSET}),
    ("POST", "/api/reclaim/release-many"): Case(Policy.ADMIN, body={"releases": []}),
    ("GET", "/api/reclaim/automatic"): Case(Policy.ADMIN),
    ("GET", "/api/reclaim/automatic/count"): Case(Policy.ADMIN),
    ("POST", "/api/reclaim/automatic"): Case(Policy.ADMIN, body={"mode": "off"}),
}
