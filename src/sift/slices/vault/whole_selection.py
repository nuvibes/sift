# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import time
from collections.abc import Sequence
from typing import Final

from sift.kernel.access import Repository
from sift.kernel.selections import Action, Actions, Press, Words

HIDDEN: Final = "hidden"


def register_actions(actions: Actions, *, access: Repository) -> None:

    async def hide(press: Press) -> Sequence[str]:
        _, changed = await access.set_asset_vault_many(
            press.viewer,
            list(press.files),
            vault=press.asked["vault"],
            at=press.carried.setdefault("at", int(time.time())),
        )
        return changed

    actions.register(
        Action(
            name=HIDDEN,
            admins_only=False,
            title=lambda _asked: Words("Update Hidden for {n} file", "Update Hidden for {n} files"),
            done=lambda _asked: Words(
                "Updated Hidden for {n} file.", "Updated Hidden for {n} files."
            ),
            carry_out=hide,
        )
    )
