# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.slices.songs.merge_task import register as register_handlers
from sift.slices.songs.merge_task import resume as resume_merges
from sift.slices.songs.models import MAX_SONG_NAME
from sift.slices.songs.router import router
from sift.slices.songs.service import SERVICE, SongService
from sift.slices.songs.whole_selection import register_actions

__all__ = [
    "MAX_SONG_NAME",
    "SERVICE",
    "SongService",
    "register_actions",
    "register_handlers",
    "resume_merges",
    "router",
]
