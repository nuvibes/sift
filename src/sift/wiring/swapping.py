# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Awaitable, Callable, Collection, Sequence
from functools import partial
from pathlib import Path
from typing import Any

from fastapi import FastAPI

from sift.composition import SwapFaceDescriptions, SwapFaceHolding
from sift.kernel import wiring
from sift.kernel.access import Viewer
from sift.kernel.config import Settings
from sift.kernel.content import DuplicateReads
from sift.kernel.db import Database
from sift.kernel.jobs import JobQueue
from sift.kernel.messages import Kind, Stored
from sift.kernel.tunnels import TUNNELS
from sift.kernel.wiring import part_of_app, provide
from sift.slices import auth, capture, search, settings_hub, swap
from sift.slices import messages as messages_feature
from sift.slices.dedup import service as dedup_service
from sift.slices.messages import sentences as messages_sentences
from sift.slices.swap import diff as swap_diff
from sift.slices.swap import ingest as swap_ingest
from sift.slices.swap import models as swap_models
from sift.slices.swap import offer as swap_offer
from sift.slices.swap import receipt as swap_receipt
from sift.slices.swap import requests as swap_requests
from sift.slices.swap import router_requests
from sift.slices.swap import transfer as swap_transfer
from sift.slices.swap import undo_task as swap_undo
from sift.slices.swap import weight as swap_weight
from sift.wiring.built import Downloads, Storage, Understanding


def _offer_maker(
    store: Storage, search_service: search.SearchService, face_descriptions: SwapFaceDescriptions
) -> Any:
    async def make_offer(  # type: ignore[no-untyped-def]
        viewer: Viewer,
        chosen: Sequence[swap_models.Chosen],
        share_boxes: bool,
        peer_model: str | None,
        only: Collection[str] | None = None,
    ):
        return await swap_offer.offer_for(
            store.access,
            store.database,
            search_service,
            viewer,
            chosen,
            share_boxes=share_boxes,
            faces=face_descriptions,
            peer_model=peer_model,
            only=only,
        )

    return make_offer


def _assessor(store: Storage, hub: settings_hub.SettingsService) -> Any:
    async def assess(offer, device):  # type: ignore[no-untyped-def]
        admin_id = await store.access.an_admin()
        if admin_id is None:
            raise swap.SwapRefused("There's no admin to receive a Swap on this device.")
        viewer = await store.access.load_viewer(admin_id)
        if viewer is None:
            raise swap.SwapRefused("There's no admin to receive a Swap on this device.")
        duplicates = DuplicateReads(store.database)
        held = swap_diff.held_from(await duplicates.fingerprints())
        rule = swap_diff.NearRule.from_bound(await dedup_service.bound_rule(hub))
        return await swap_diff.assess(
            store.database,
            store.access,
            viewer,
            offer,
            held=held,
            rule=rule,
            device=device,
            awaiting=await duplicates.awaiting_fingerprint(),
        )

    return assess


def _default_tunnel(hub: settings_hub.SettingsService) -> Callable[[], Awaitable[str | None]]:
    async def default_tunnel() -> str | None:
        chosen = await hub.get_app(swap.DEFAULT_TUNNEL_KEY)
        return str(chosen) if chosen else None

    return default_tunnel


def _path_of(store: Storage) -> Callable[[Viewer, str], Awaitable[Path | None]]:
    async def path_of(viewer: Viewer, key: str) -> Path | None:
        shut = await store.access.load_viewer(viewer.id)
        if shut is None:
            return None
        return await store.access.locate(shut, key)

    return path_of


async def build_swap(
    app: FastAPI,
    settings: Settings,
    store: Storage,
    queue: JobQueue,
    hub: settings_hub.SettingsService,
    downloads: Downloads,
    understanding: Understanding,
) -> None:
    reindexer = wiring.part_of_app(app, wiring.REINDEXER)
    search_service = wiring.part_of_app(app, search.SERVICE)
    face_descriptions = SwapFaceDescriptions(understanding.faces)
    face_holding = SwapFaceHolding(understanding.faces, queue)

    make_offer = _offer_maker(store, search_service, face_descriptions)
    assess, default_tunnel, path_of = _assessor(store, hub), _default_tunnel(hub), _path_of(store)

    sessions = swap.SwapSessions(
        swap.SessionStore(store.database),
        downloads.secrets,
        jobs=queue,
        hoster=downloads.tunnels,
        egress=downloads.egress,
        read_route=default_tunnel,
        staging=settings.data_dir / "swap" / "staging",
        prepare=partial(swap_transfer.prepare, settings=settings),
        make_offer=make_offer,
        assess=assess,
        land=partial(
            swap_ingest.land,
            import_file=partial(capture.import_file, settings=settings, reindexer=reindexer),
            database=store.database,
            reindexer=reindexer,
            faces=face_holding,
            settings=settings,
        ),
        land_fingerprints=partial(
            swap_ingest.land_fingerprints, database=store.database, faces=face_holding
        ),
        face_model=face_holding.recognizer,
        exit_of=downloads.tunnels.exit_address,
        server_of=downloads.tunnels.server_address,
        path_of=path_of,
        weigh=partial(
            swap_weight.weigh, store.access, store.database, search_service, faces=face_descriptions
        ),
        left_out_files=partial(
            swap_weight.left_out_files, store.access, store.database, search_service
        ),
    )
    await sessions.settle_after_restart()
    swap.register_handlers(sessions)
    swap_undo.register(
        sessions=sessions,
        parts=lambda: (
            store.library,
            store.access,
            wiring.part_of_app(app, swap_receipt.REMOVER),
        ),
    )
    if not store.database.damage.writing_stopped:
        await swap_undo.resume(queue, sessions)
    queue.listen_for_settled(swap.SWAP_SESSION, sessions.on_settled)
    provide(app, swap.SESSIONS, sessions)
    requests = swap_requests.SwapRequests(store.database, sessions, store.access)
    sessions.still_asked = requests.still_asked
    sessions.sent_whole = requests.sent_whole
    _answer_requests(app, requests, default_tunnel)
    _name_swaps(store.database)


def _answer_requests(
    app: FastAPI,
    requests: swap_requests.SwapRequests,
    default_tunnel: Callable[[], Awaitable[str | None]],
) -> None:
    provide(app, router_requests.REQUESTS, requests)
    approve, decline = router_requests.answers(
        lambda: requests,
        lambda: part_of_app(app, TUNNELS),
        lambda user_id: part_of_app(app, auth.MASTER_KEYS).get(user_id),
        default_tunnel,
    )
    for action, act in (("approve", approve), ("decline", decline)):
        messages_feature.ANSWERS[(Kind.SWAP_ASKED, action)] = partial(_about_request, act)
    messages_sentences.HOLDS[swap_requests.ABOUT] = requests.asked_said


def _name_swaps(database: Database) -> None:
    messages_sentences.NAMES["swap"] = partial(swap.peer_devices, database)


async def _about_request(
    act: Callable[[Viewer, str], Awaitable[None]], viewer: Viewer, stored: Stored
) -> None:
    if stored.about is not None:
        await act(viewer, stored.about.id)
