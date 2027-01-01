# SPDX-License-Identifier: AGPL-3.0-or-later
from __future__ import annotations

from enum import StrEnum
from typing import Any, Final

from sift.kernel.access.filing_address import FILING_PARAMETERS


class Field(StrEnum):
    PEOPLE = "people"
    SITES = "sites"
    TAGS = "tags"
    COLLECTIONS = "collections"
    PHOTO_SETS = "photo_sets"
    SONGS = "songs"
    MEDIA = "media"
    FILETYPE = "filetype"
    LOOPS = "loops"
    RATING = "rating"
    O_COUNT = "o_count"
    FAV = "fav"
    SHARING = "sharing"
    IN = "in"
    ADDED = "added"
    DURATION = "duration"
    RESOLUTION = "resolution"
    SIZE = "size"
    VCODEC = "vcodec"
    ACODEC = "acodec"
    FILENAME = "filename"
    TITLE = "title"
    MUSIC = "music"
    VIEWED = "viewed"
    ORIENTATION = "orientation"
    ENRICHED = "enriched"
    ENRICHMENT = "enrichment"
    CREATED = "created"
    GENDER = "gender"
    HAIR = "hair"
    EYES = "eyes"
    ETHNICITY = "ethnicity"
    NATIONALITY = "nationality"
    BREASTS = "breasts"
    PMV = "pmv"
    HEIGHT = "height"
    AGE = "age"
    CAREER = "career"
    USERNAMES = "usernames"
    ARTISTS = "artists"
    RELEASED = "released"
    NETWORK = "network"
    SAME_MUSIC = "same_music"
    LIKE = "like"
    LEFT_OUT = "left_out"
    UNNAMED_FACE = "unnamed_face"


ALIASES: dict[str, Field] = {
    "platforms": Field.SITES,
    "folder": Field.IN,
    "failed": Field.LEFT_OUT,
    "file_type": Field.FILETYPE,
    "media_type": Field.MEDIA,
    "favorites": Field.FAV,
    "sharing_status": Field.SHARING,
    "file_size": Field.SIZE,
    "video_codec": Field.VCODEC,
    "audio_codec": Field.ACODEC,
    "file_name": Field.FILENAME,
    "name": Field.TITLE,
    "enriched_by": Field.ENRICHED,
    "created_by": Field.CREATED,
    "asked_a_stash-box": Field.ENRICHMENT,
    "hair_colour": Field.HAIR,
    "eye_colour": Field.EYES,
    "breast_type": Field.BREASTS,
    "pmv_creator": Field.PMV,
    "career_start": Field.CAREER,
    "artist": Field.ARTISTS,
    "hair_color": Field.HAIR,
    "eye_color": Field.EYES,
    "country": Field.NATIONALITY,
    "height_cm": Field.HEIGHT,
    "career_start_year": Field.CAREER,
    "release_date": Field.RELEASED,
    "view_status": Field.VIEWED,
    "similar_to_this": Field.LIKE,
    "song": Field.SONGS,
    "face_still_unnamed": Field.UNNAMED_FACE,
    "type": Field.MEDIA,
}

DEPTH: Final = "depth"

OWN: Final = "own"

SCREEN_MEDIA: Final = "screen_media"

WRITTEN_TODAY: Final = frozenset(
    {"q", DEPTH, OWN, SCREEN_MEDIA, *FILING_PARAMETERS, *(field.value for field in Field)}
)

FILTER_NAMES: Final = WRITTEN_TODAY | frozenset(ALIASES)

TAKES_MEDIA_FILTERS: Final[dict[str, Any]] = {
    "parameters": [
        {
            "in": "query",
            "name": name,
            "required": False,
            "schema": {
                "anyOf": [{"items": {"type": "string"}, "type": "array"}, {"type": "null"}],
                "title": name.replace("_", " ").title(),
            },
        }
        for name in sorted(WRITTEN_TODAY)
    ]
}
