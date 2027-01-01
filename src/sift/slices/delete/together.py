# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence

from sift.kernel.library_write import until_free
from sift.kernel.log import get_logger
from sift.slices.delete.refusals import DeleteRefused
from sift.slices.delete.unlinking import HeldWait, held_open

log = get_logger(__name__)


async def stayed_after_one_wait(
    asset_ids: Sequence[str],
    remove: Callable[[str], Awaitable[None]],
    *,
    wait: HeldWait,
    may_go: Callable[[str], Awaitable[bool]],
) -> list[str]:
    left = list(dict.fromkeys(asset_ids))
    stayed: list[str] = []

    async def goes(asset_id: str) -> bool | None:
        if not await may_go(asset_id):
            return False
        try:
            await remove(asset_id)
        except DeleteRefused:
            return False
        except OSError as error:
            return None if held_open(error) else False
        return True

    async def tried() -> bool:
        await wait.let_go(left)
        for asset_id in tuple(left):
            went = await goes(asset_id)
            if went is None:
                continue
            left.remove(asset_id)
            if not went:
                stayed.append(asset_id)
        return not left

    try:
        await until_free(tried, seconds=wait.seconds)
    finally:
        await wait.give_back([*stayed, *left])
    if left:
        log.warning("delete.held_after_the_wait", files=len(left))
    return [*stayed, *left]
