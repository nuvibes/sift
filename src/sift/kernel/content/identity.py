# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.content.identity_arrivals import Arrivals
from sift.kernel.content.identity_counts import (
    _COUNT_COMING_OF,
    _COUNT_LACKING_BY_KIND,
    _COUNT_UNREAD,
    _lacking_statement,
    _term_params,
    lacks_derivative,
    lacks_fingerprint,
    wanted_by_both,
    wanted_inside,
    wanted_outside,
    without_derivative,
    without_fingerprint,
)
from sift.kernel.content.identity_derivatives import Derivatives
from sift.kernel.content.identity_fields import (
    MUSIC_FROM_ACOUSTID,
    MUSIC_SHARED,
    MUSIC_TYPED,
    Fields,
    MusicProvenance,
    cleaned_song,
    music_provenance,
    seed_music_on,
    song_and_length,
    songs_of,
    unseed_music_on,
)
from sift.kernel.content.identity_local_copies import _keep_under_budget
from sift.kernel.content.identity_models import (
    PROBE_VERSION,
    PROBE_VERSION_NOT_A_JPEG,
    RECIPE_VERSIONS,
    Asset,
    Derivative,
    DerivativeKind,
    FolderMedia,
    Ingested,
    Lack,
    Lacking,
    Location,
    LocationStatus,
    ProbeKeep,
    Reach,
    Verdict,
    VerdictProduct,
    Within,
    asset_from_row,
    location_from_row,
    made_for,
    picture_verdict,
)
from sift.kernel.content.identity_owed import Owed, Owes, Owing, owes_product
from sift.kernel.content.identity_paths import check_rel_path, derivative_relpath, params_key
from sift.kernel.content.identity_places import Places
from sift.kernel.content.identity_probes import Probes
from sift.kernel.content.identity_verdicts import Verdicts

__all__ = [
    "MUSIC_FROM_ACOUSTID",
    "MUSIC_SHARED",
    "MUSIC_TYPED",
    "PROBE_VERSION",
    "PROBE_VERSION_NOT_A_JPEG",
    "RECIPE_VERSIONS",
    "_COUNT_COMING_OF",
    "_COUNT_LACKING_BY_KIND",
    "_COUNT_UNREAD",
    "Asset",
    "ContentStore",
    "Derivative",
    "DerivativeKind",
    "FolderMedia",
    "Ingested",
    "Lack",
    "Lacking",
    "Location",
    "LocationStatus",
    "MusicProvenance",
    "Owed",
    "Owes",
    "ProbeKeep",
    "Reach",
    "Verdict",
    "VerdictProduct",
    "Within",
    "_keep_under_budget",
    "_lacking_statement",
    "_term_params",
    "asset_from_row",
    "check_rel_path",
    "cleaned_song",
    "derivative_relpath",
    "lacks_derivative",
    "lacks_fingerprint",
    "location_from_row",
    "made_for",
    "music_provenance",
    "owes_product",
    "params_key",
    "picture_verdict",
    "seed_music_on",
    "song_and_length",
    "songs_of",
    "unseed_music_on",
    "wanted_by_both",
    "wanted_inside",
    "wanted_outside",
    "without_derivative",
    "without_fingerprint",
]


class ContentStore(Arrivals, Places, Derivatives, Verdicts, Probes, Fields, Owing):
    pass
