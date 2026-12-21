# SPDX-License-Identifier: AGPL-3.0-or-later
"""The daily check of the subscribed addresses, and the check of one.

The daily run queues one check per address, each spread over the hour after it, and asks none
itself; a check opens the sealed address with the master key, so after a restart it waits for the
password as every other use of a saved key does.
"""

from __future__ import annotations

from sift.kernel.jobs import JobContext, WaitingForPassword, register_handler
from sift.kernel.jobs.families import Family
from sift.kernel.log import get_logger
from sift.slices.faces.service_subscriptions import FACE_SUBSCRIPTION_CHECK, Subscriptions

log = get_logger(__name__)

#: The scheduled task's run: queues the checks.
FACE_SUBSCRIPTIONS = "face_subscriptions"

#: Every day, counted from when the last run ended.
CHECK_EVERY_SECONDS = 24 * 3600

#: What a check parked for the password names.
SEALED = "your facial fingerprints subscriptions"


async def check_all(context: JobContext, *, subscriptions: Subscriptions) -> None:
    """Queue a check of every subscription not paused."""
    queued = await subscriptions.ask_all()
    await context.set_progress(1.0)
    log.info("faces.subscriptions.queued", checks=queued)


async def check_one(context: JobContext, *, subscriptions: Subscriptions) -> None:
    """Ask one address for a newer file."""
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
        name="Checking subscribed facial fingerprints files",
        family=Family.OTHER,
        alone=True,
    )
    register_handler(
        FACE_SUBSCRIPTION_CHECK,
        lambda context: check_one(context, subscriptions=subscriptions),
        name="Asking an address for a newer facial fingerprints file",
        family=Family.OTHER,
    )
