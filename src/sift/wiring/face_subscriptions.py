# SPDX-License-Identifier: AGPL-3.0-or-later
"""Subscribing to facial fingerprints files: the faces slice's checks, given the downloads' guarded
session and their way out.

A check is the installation's own outbound traffic on a stranger's address, so it leaves the way a
download does (`EgressRouter.route_for`): the Site's own route where the address is a Site's, the
downloads' default otherwise, and a tunnel that is down refuses rather than going direct.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import aiohttp
from fastapi import FastAPI

from sift.kernel import wiring
from sift.kernel.db import Database
from sift.kernel.jobs import JobQueue
from sift.kernel.secret_store import SecretStore
from sift.kernel.tunnels.egress import EGRESS
from sift.kernel.wiring import provide
from sift.slices import faces
from sift.slices.download.sources.net import guarded_session
from sift.slices.download.url_guard import LookupFailedForNow, vet_url


def build_face_subscriptions(
    app: FastAPI, database: Database, face_service: faces.FaceService, queue: JobQueue
) -> faces.Subscriptions:
    """The subscriptions behind the routes, and the handlers of their checks."""
    egress = wiring.part_of_app(app, EGRESS)

    @asynccontextmanager
    async def opener(url: str) -> AsyncIterator[tuple[aiohttp.ClientSession, str | None]]:
        async with egress.route_for(url) as proxy, guarded_session(proxy=proxy) as session:
            yield session, proxy

    async def vet(url: str, here: bool) -> None:
        try:
            await vet_url(url, here=here)
        except LookupFailedForNow as error:
            raise OSError(str(error)) from error

    subscriptions = faces.Subscriptions(
        faces.SubscriptionsStore(database),
        face_service,
        SecretStore(database),
        opener=opener,
        vet=vet,
        queue=queue,
    )
    provide(app, faces.SUBSCRIPTIONS, subscriptions)
    face_service.forgets_too(subscriptions.forget_all)
    faces.register_subscription_handlers(subscriptions)
    return subscriptions
