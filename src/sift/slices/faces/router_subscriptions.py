# SPDX-License-Identifier: AGPL-3.0-or-later
"""Subscribing to a facial fingerprints file at an address: listing, adding, pausing, checking now
and removing. Admin-only, as everything that changes who Sift can recognize is."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status

from sift.kernel.access import Viewer
from sift.kernel.wiring import part_of
from sift.slices.auth import csrf_protect, master_key, require_admin
from sift.slices.faces.models_subscriptions import (
    FingerprintSubscribe,
    FingerprintSubscription,
    FingerprintSubscriptionAsked,
    FingerprintSubscriptions,
    FingerprintSubscriptionWrite,
    FingerprintUnsubscribed,
)
from sift.slices.faces.router_common import _off, log
from sift.slices.faces.service_subscriptions import (
    SUBSCRIPTIONS,
    SubscriptionRefused,
    Subscriptions,
)

router = APIRouter(tags=["faces"])

GONE = "That subscription is no longer here."
LOCKED = (
    "Your saved keys are locked. Enter your password in the box at the top of this page to "
    "unlock them, then try again."
)


def _subscriptions(request: Request) -> Subscriptions:
    return part_of(request, SUBSCRIPTIONS)


def _gone() -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, GONE)


@router.get("/faces/subscriptions")
async def list_subscriptions(
    subscriptions: Annotated[Subscriptions, Depends(_subscriptions)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> FingerprintSubscriptions:
    """Every subscription, newest first, listed with faces off too: nothing is asked then."""
    return FingerprintSubscriptions(
        items=[
            FingerprintSubscription(
                id=one.subscription.id,
                name=one.subscription.name,
                host=one.subscription.host,
                paused=one.subscription.paused,
                created_at=one.subscription.created_at,
                checked_at=one.subscription.checked_at,
                outcome=one.subscription.outcome,
                said=one.subscription.said,
                people=one.subscription.people,
                fresh=one.subscription.fresh,
                faces=one.faces,
                waiting=one.waiting,
            )
            for one in await subscriptions.listed()
        ]
    )


@router.post(
    "/faces/subscriptions",
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(csrf_protect)],
)
async def subscribe(
    body: FingerprintSubscribe,
    subscriptions: Annotated[Subscriptions, Depends(_subscriptions)],
    key: Annotated[bytes | None, Depends(master_key)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> FingerprintSubscriptionAsked:
    """Keep an address, sealed, and ask it now as a press while faces are on. Answers the first
    check's job."""
    if key is None:
        raise HTTPException(status.HTTP_409_CONFLICT, LOCKED)
    try:
        subscription_id = await subscriptions.subscribe(
            name=body.name, address=body.address, master_key=key
        )
    except SubscriptionRefused as refused:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(refused)) from None
    if not await subscriptions.faces_on():
        return FingerprintSubscriptionAsked(job_id=None)
    job_id = await subscriptions.ask_now(subscription_id, by=viewer.id)
    return FingerprintSubscriptionAsked(job_id=job_id)


@router.patch("/faces/subscriptions/{subscription_id}", dependencies=[Depends(csrf_protect)])
async def pause_subscription(
    subscription_id: str,
    body: FingerprintSubscriptionWrite,
    subscriptions: Annotated[Subscriptions, Depends(_subscriptions)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> Response:
    """Pause the daily check of one address, or resume it."""
    if not await subscriptions.pause(subscription_id, paused=body.paused):
        raise _gone()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/faces/subscriptions/{subscription_id}/check", dependencies=[Depends(csrf_protect)])
async def check_subscription(
    subscription_id: str,
    subscriptions: Annotated[Subscriptions, Depends(_subscriptions)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> FingerprintSubscriptionAsked:
    """Ask one address now. 409 with faces off: nothing is asked then."""
    if await subscriptions.one(subscription_id) is None:
        raise _gone()
    if not await subscriptions.faces_on():
        raise _off()
    job_id = await subscriptions.ask_now(subscription_id, by=viewer.id)
    log.info("faces.subscription.asked", subscription=subscription_id)
    return FingerprintSubscriptionAsked(job_id=job_id)


@router.delete("/faces/subscriptions/{subscription_id}", dependencies=[Depends(csrf_protect)])
async def unsubscribe(
    subscription_id: str,
    subscriptions: Annotated[Subscriptions, Depends(_subscriptions)],
    viewer: Annotated[Viewer, Depends(require_admin)],
    keep: bool = True,
) -> FingerprintUnsubscribed:
    """Stop asking an address and forget it. `keep` false takes out the file it brought too, as
    removing that file does, with its History line and Undo."""
    removed = await subscriptions.unsubscribe(subscription_id, keep=keep, by=viewer.id)
    if removed is None:
        raise _gone()
    return FingerprintUnsubscribed(
        faces=removed.faces, waiting=removed.waiting, decision_id=removed.decision_id
    )
