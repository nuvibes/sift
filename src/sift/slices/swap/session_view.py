# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the swap screens read of a running session from memory: its extras, and how many of each
direction's files are added."""

from __future__ import annotations

from typing import cast

from sift.slices.swap.guest import GuestSession
from sift.slices.swap.host import HostSession
from sift.slices.swap.live import _Live
from sift.slices.swap.models import MAX_REFUSED_NAMED, CrossingNow, ManifestGroup, RefusedFile
from sift.slices.swap.receiving import _Receiving
from sift.slices.swap.sending import _Sending
from sift.slices.swap.session_extras import LiveExtras, receiving_extras, sending_extras


def extras_of(live: _Live) -> LiveExtras:
    """The manifest and the live facts the swap screens draw: what this side receives, or on a
    side that only sends, what it offered."""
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
        refused = tuple(
            RefusedFile(title=files[index].title, reason=why)
            for index, why in list(receiving.refusals.items())[:MAX_REFUSED_NAMED]
        )
        kept_files = len(receiving.done_files)
        kept_bytes = sum(files[index].size for index in receiving.done_files)
    if isinstance(live, GuestSession):
        streams = sum(1 for task in live.streaming() if not task.done())
        expires = None
    else:
        host = cast(HostSession, live)
        streams = len(host.stream_tasks) + len(host.streams_in)
        expires = host.token.expires if host.token is not None else None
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
    )


def added_of(flow: object) -> tuple[int | None, bool]:
    """A direction's files added on the side receiving them, and whether all of them are: the
    other side's word where this side sends, this side's own count where it receives."""
    if isinstance(flow, _Sending):
        return flow.peer_added, flow.all_added
    if isinstance(flow, _Receiving):
        return len(flow.done_files), flow.all_resolved.done()
    return None, False
