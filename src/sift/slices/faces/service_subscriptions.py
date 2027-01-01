# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import time
from dataclasses import dataclass
from random import SystemRandom

from sift.kernel.jobs import JobQueue
from sift.kernel.log import get_logger
from sift.kernel.public_net import UrlRejected
from sift.kernel.refused import Answered
from sift.kernel.secret_store import SecretStore
from sift.kernel.wiring import Part
from sift.slices.faces.jobs import ask_for_fingerprints
from sift.slices.faces.packs import NOT_ONE, PackError
from sift.slices.faces.service import FaceService
from sift.slices.faces.service_base import FacesDisabled
from sift.slices.faces.store_subscriptions import Outcome, Subscription, SubscriptionsStore
from sift.slices.faces.subscription_fetch import (
    PRIVATE,
    Opener,
    Refused,
    Vet,
    fetch,
    host_of,
    refusal_of_address,
)

log = get_logger(__name__)

FACE_SUBSCRIPTION_CHECK = "face_subscription_check"

NAME_MOST = 120

ADDRESS_MOST = 2048

SPREAD_SECONDS = 3600

NEEDS_A_NAME = "Enter a name for the subscription."
TOO_LONG = "That address is too long."

_RANDOM = SystemRandom()


@dataclass(frozen=True, slots=True)
class Listed:
    subscription: Subscription
    faces: int
    waiting: int


@dataclass(frozen=True, slots=True)
class Unsubscribed:
    faces: int = 0
    waiting: int = 0
    decision_id: str | None = None


class SubscriptionRefused(Answered, ValueError):
    status = 422


class Subscriptions:
    def __init__(
        self,
        store: SubscriptionsStore,
        faces: FaceService,
        secrets: SecretStore,
        *,
        opener: Opener,
        vet: Vet,
        queue: JobQueue,
    ) -> None:
        self._store = store
        self._faces = faces
        self._secrets = secrets
        self._opener = opener
        self._vet = vet
        self._queue = queue

    async def listed(self) -> list[Listed]:
        brought = {one.id: one for one in await self._faces.installed_packs()}
        out = []
        for one in await self._store.all():
            file = brought.get(one.pack_id or "")
            out.append(
                Listed(
                    subscription=one,
                    faces=0 if file is None else file.faces,
                    waiting=0 if file is None else file.waiting,
                )
            )
        return out

    async def one(self, subscription_id: str) -> Subscription | None:
        return await self._store.one(subscription_id)

    async def faces_on(self) -> bool:
        return await self._faces.enabled()

    async def subscribe(self, *, name: str, address: str, master_key: bytes) -> str:
        name = name.strip()
        address = address.strip()
        if not name or len(name) > NAME_MOST:
            raise SubscriptionRefused(NEEDS_A_NAME)
        if len(address) > ADDRESS_MOST:
            raise SubscriptionRefused(TOO_LONG)
        problem = refusal_of_address(address)
        if problem is not None:
            raise SubscriptionRefused(problem)
        try:
            await self._vet(address, False)
        except UrlRejected:
            raise SubscriptionRefused(PRIVATE) from None
        secret_id = await self._secrets.seal(address.encode("utf-8"), master_key)
        subscription_id = await self._store.add(
            name=name, host=host_of(address), secret_id=secret_id
        )
        log.info("faces.subscription.added", subscription=subscription_id)
        return subscription_id

    async def pause(self, subscription_id: str, *, paused: bool) -> bool:
        return await self._store.pause(subscription_id, paused=paused)

    async def unsubscribe(
        self, subscription_id: str, *, keep: bool, by: str
    ) -> Unsubscribed | None:
        dropped = await self._store.drop(subscription_id)
        if dropped is None:
            return None
        secret_id, pack_id = dropped
        await self._secrets.forget(secret_id)
        log.info("faces.subscription.removed", subscription=subscription_id, kept=keep)
        if keep or pack_id is None:
            return Unsubscribed()
        removed = await self._faces.remove_pack(pack_id, by=by)
        if removed is None:
            return Unsubscribed()
        return Unsubscribed(
            faces=removed.faces, waiting=removed.waiting, decision_id=removed.decision_id
        )

    async def forget_all(self) -> int:
        gone = 0
        for one in await self._store.all():
            dropped = await self._store.drop(one.id)
            if dropped is not None:
                await self._secrets.forget(dropped[0])
                gone += 1
        if gone:
            log.info("faces.subscriptions.forgotten", count=gone)
        return gone

    async def ask_all(self) -> int:
        if not await self._faces.enabled():
            log.info("faces.subscription.skipped", reason="switched off")
            return 0
        due = await self._store.due()
        now = int(time.time())
        for one in due:
            await self._queue.enqueue(
                FACE_SUBSCRIPTION_CHECK,
                {"subscription": one.id, "scheduled": True},
                run_after=now + _RANDOM.randrange(SPREAD_SECONDS),
                dedupe=True,
                requested_by=None,
            )
        return len(due)

    async def ask_now(self, subscription_id: str, *, by: str) -> str:
        return await self._queue.enqueue(
            FACE_SUBSCRIPTION_CHECK, {"subscription": subscription_id}, dedupe=True, requested_by=by
        )

    async def check(
        self, subscription_id: str, master_key: bytes, *, scheduled: bool = False
    ) -> str | None:
        one = await self._store.one(subscription_id)
        if one is None or (scheduled and one.paused):
            return None
        if not await self._faces.enabled():
            log.info("faces.subscription.skipped", subscription=one.id, reason="switched off")
            return None
        opened = await self._secrets.open(one.secret_id, master_key)
        if opened is None:
            return await self._said(one, "refused", "unsealed", _UNSEALED)
        try:
            fetched = await fetch(
                opened.decode("utf-8"),
                etag=one.etag,
                modified=one.modified,
                opener=self._opener,
                vet=self._vet,
            )
        except Refused as refused:
            return await self._said(one, "refused", refused.reason, str(refused))
        if fetched is None:
            return await self._said(one, "unchanged", "not modified", None)
        try:
            taken = await self._faces.take_in_from_address(
                fetched.raw, pack_id=one.pack_id, source=one.name
            )
        except FacesDisabled:
            return None
        except PackError as error:
            return await self._said(one, "refused", "file", str(error))
        except (ValueError, KeyError, OSError) as error:
            return await self._said(one, "refused", type(error).__name__, NOT_ONE)
        await self._store.read(
            one.id,
            pack_id=taken.pack_id,
            etag=fetched.etag,
            modified=fetched.modified,
            fresh=one.fresh if taken.unchanged else taken.fresh,
            updated=not taken.unchanged,
        )
        if taken.added:
            await ask_for_fingerprints(self._queue, delay=0)
        outcome = "unchanged" if taken.unchanged else "updated"
        log.info(
            "faces.subscription.checked",
            subscription=one.id,
            outcome=outcome,
            people=taken.people,
            fresh=taken.fresh,
            dropped=taken.dropped,
        )
        return outcome

    async def _said(
        self, one: Subscription, outcome: Outcome, reason: str, said: str | None
    ) -> str:
        await self._store.checked(one.id, outcome=outcome, said=said)
        log.info("faces.subscription.checked", subscription=one.id, outcome=outcome, reason=reason)
        return outcome


SUBSCRIPTIONS: Part[Subscriptions] = Part("face_subscriptions")

_UNSEALED = "Sift couldn't open the saved address. Remove this subscription and add it again."
