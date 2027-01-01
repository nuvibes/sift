# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from typing import cast

from sift.kernel.access import Repository, Viewer
from sift.slices.swap.diff import shared_files
from sift.slices.swap.guest import GuestSession
from sift.slices.swap.host import HostSession
from sift.slices.swap.live import _Live
from sift.slices.swap.models import (
    MAX_REFUSED_NAMED,
    AddedFiles,
    CrossingNow,
    ManifestGroup,
    ReceiptThing,
    RefusedFile,
    RefusedFiles,
    SharedFiles,
)
from sift.slices.swap.receipt import refused_files
from sift.slices.swap.receiving import _Receiving
from sift.slices.swap.sending import _Sending
from sift.slices.swap.session_extras import LiveExtras, receiving_extras, sending_extras
from sift.slices.swap.weight import names_shown


def extras_of(live: _Live) -> LiveExtras:
    receiving, sending = live.receiving_half(), live.sending_half()
    rows: list[ManifestGroup] | None = None
    now: CrossingNow | None = None
    if receiving is not None and receiving.offer is not None and receiving.groups is not None:
        rows, now = receiving_extras(receiving, receiving.offer, receiving.groups)
    elif sending is not None and sending.offer is not None and sending.groups is not None:
        rows, now = sending_extras(sending, sending.offer, sending.groups)
    if (
        now is None
        and sending is not None
        and sending.offer is not None
        and sending.groups is not None
    ):
        now = sending_extras(sending, sending.offer, sending.groups)[1]
    refused: tuple[RefusedFile, ...] = ()
    kept_files = kept_bytes = 0
    if receiving is not None and receiving.offer is not None:
        files = receiving.offer.files
        refused = tuple(refused_page(live, offset=0, limit=MAX_REFUSED_NAMED).files)
        kept_files = len(receiving.done_files)
        kept_bytes = sum(files[index].size for index in receiving.done_files)
    if isinstance(live, GuestSession):
        streams = sum(1 for task in live.streaming() if not task.done())
        expires = None
        missed = live.token_missed and live.cut_at is not None
    else:
        host = cast(HostSession, live)
        streams = len(host.stream_tasks) + len(host.streams_in)
        expires = host.token.expires if host.token is not None else None
        missed = False
    return LiveExtras(
        manifest=rows,
        now=now,
        streams=streams if live.moving else None,
        moving_since=live.moving_since,
        token_expires=expires,
        refused=refused,
        refused_count=0 if receiving is None else len(receiving.refusals),
        kept_files=kept_files,
        kept_bytes=kept_bytes,
        retry_at=live.retry_at if live.cut_at is not None else None,
        token_missed=missed,
    )


def refused_page(live: _Live | None, *, offset: int, limit: int) -> RefusedFiles:
    receiving = None if live is None else live.receiving_half()
    if receiving is None or receiving.offer is None:
        return RefusedFiles()
    return RefusedFiles(
        files=refused_files(receiving.offer, receiving.refusals, offset=offset, limit=limit),
        total=len(receiving.refusals),
    )


async def added_page(
    live: _Live | None, access: Repository, viewer: Viewer, *, offset: int, limit: int
) -> AddedFiles:
    receiving = None if live is None else live.receiving_half()
    if receiving is None or receiving.offer is None:
        return AddedFiles()
    landed = receiving.landed
    order = [*landed, *sorted(receiving.done_files - landed.keys())]
    page = order[offset : offset + limit]
    asked = [landed[index].asset_id for index in page if index in landed]
    names = await names_shown(access, viewer, asked) if asked else {}
    files: list[ReceiptThing] = []
    for index in page:
        if index in landed:
            key = landed[index].asset_id
            name = names.get(key)
            files.append(ReceiptThing(kind="asset", id=key if name else None, name=name))
        else:
            title = receiving.offer.files[index].title if viewer.show_hidden else None
            files.append(ReceiptThing(kind="received", name=title))
    return AddedFiles(files=files, total=len(order))


def shared_page(live: _Live | None, *, offset: int, limit: int) -> SharedFiles:
    receiving = None if live is None else live.receiving_half()
    if receiving is None or receiving.offer is None or receiving.screen is None:
        return SharedFiles()
    found = shared_files(receiving.offer, {one.key for one in receiving.screen.held})
    return SharedFiles(files=found[offset : offset + limit], total=len(found))


def added_of(flow: object) -> tuple[int | None, bool]:
    if isinstance(flow, _Sending):
        return flow.peer_added, flow.all_added
    if isinstance(flow, _Receiving):
        return len(flow.done_files), flow.all_resolved.done()
    return None, False
