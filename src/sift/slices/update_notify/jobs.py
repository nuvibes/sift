# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.jobs import JobContext, register_handler
from sift.slices.update_notify.service import UpdateService

UPDATE_CHECK = "update_check"

__all__ = ["UPDATE_CHECK", "register_handlers"]


def register_handlers(*, service: UpdateService) -> None:

    async def handle(context: JobContext) -> None:
        said = await service.check()
        await context.set_progress(1.0)
        await context.set_note(said)

    register_handler(UPDATE_CHECK, handle, name="Checking for a new version", unlisted=True)
