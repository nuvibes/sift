# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.jobs import JobContext, WaitingForPassword, register_handler
from sift.kernel.jobs.families import Family
from sift.kernel.log import get_logger
from sift.slices.faces.service_subscriptions import FACE_SUBSCRIPTION_CHECK, Subscriptions

log = get_logger(__name__)

FACE_SUBSCRIPTIONS = "face_subscriptions"

CHECK_EVERY_SECONDS = 24 * 3600

SEALED = "your facial fingerprints subscriptions"


async def check_all(context: JobContext, *, subscriptions: Subscriptions) -> None:
    queued = await subscriptions.ask_all()
    await context.set_progress(1.0)
    log.info("faces.subscriptions.queued", checks=queued)


async def check_one(context: JobContext, *, subscriptions: Subscriptions) -> None:
    key = await context.master_key()
    if key is None:
        raise WaitingForPassword(SEALED)
    await subscriptions.check(
        str(context.payload["subscription"]),
        key,
        scheduled=context.payload.get("scheduled") is True,
    )
    await context.set_progress(1.0)


def register_subscription_handlers(subscriptions: Subscriptions) -> None:
    register_handler(
        FACE_SUBSCRIPTIONS,
        lambda context: check_all(context, subscriptions=subscriptions),
        name="Check subscribed facial fingerprints",
        family=Family.OTHER,
        alone=True,
    )
    register_handler(
        FACE_SUBSCRIPTION_CHECK,
        lambda context: check_one(context, subscriptions=subscriptions),
        name="Checking for a newer facial fingerprints file",
        family=Family.OTHER,
    )
