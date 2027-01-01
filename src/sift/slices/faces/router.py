# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from fastapi import APIRouter

from sift.slices.faces import (
    router_answers,
    router_faces,
    router_folder,
    router_lists,
    router_people,
    router_setup,
    router_subscriptions,
)
from sift.slices.faces.folder_import import MAX_FOLDER_BYTES, MAX_FOLDER_FILES
from sift.slices.faces.router_folder import _drop_the_chosen_folder, _safe_relative
from sift.slices.faces.router_setup import _pack_filename

__all__ = [
    "MAX_FOLDER_BYTES",
    "MAX_FOLDER_FILES",
    "_drop_the_chosen_folder",
    "_pack_filename",
    "_safe_relative",
    "router",
]

router = APIRouter()
for part in (
    router_lists,
    router_people,
    router_answers,
    router_faces,
    router_setup,
    router_subscriptions,
    router_folder,
):
    router.include_router(part.router)
