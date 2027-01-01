# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.slices.delete.folder_task import register as register_folder_task
from sift.slices.delete.gone import register_handlers
from sift.slices.delete.refusals import DeleteRefused, NotAllowed, NotFound
from sift.slices.delete.router import router
from sift.slices.delete.service import DELETER, Deleter, Mode

__all__ = [
    "DELETER",
    "DeleteRefused",
    "Deleter",
    "Mode",
    "NotAllowed",
    "NotFound",
    "register_folder_task",
    "register_handlers",
    "router",
]
