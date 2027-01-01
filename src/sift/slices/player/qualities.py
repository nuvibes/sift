# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.content import Asset
from sift.kernel.wire import Wire
from sift.slices.player import policy, tuning
from sift.slices.player.service import rung_query


class Quality(Wire):
    """One entry in the quality menu."""

    label: str

    height: int | None = None

    url: str

    route: str

    auto: bool = False

    smooth: bool = True

    detail: str | None = None


def _qualities(
    asset: Asset,
    plan: policy.Plan,
    *,
    base: str,
    default_url: str,
    cpu_count: int,
    encoder_rate: float | None,
) -> list[Quality]:
    if asset.media_type != "video":
        return []
    ladder = policy.rungs(asset.width, asset.height)
    if not ladder:
        return []

    entries: list[Quality] = []
    if plan.route is not policy.Route.DIRECT:
        entries.append(
            Quality(
                label="Auto",
                height=None,
                url=f"{base}/hls/master.m3u8",
                route=policy.Route.TRANSCODE.value,
                auto=True,
            )
        )

    reduced = plan.scale_height is not None
    native = policy.projected_realtime(
        width=asset.width,
        height=asset.height,
        fps=asset.fps,
        vcodec=(asset.vcodec or "").lower(),
        cpu_count=cpu_count,
        encoder_rate=encoder_rate,
    )
    entries.append(
        Quality(
            label="Original",
            height=None,
            url=f"{base}/hls/index.m3u8{rung_query(None)}" if reduced else default_url,
            route=policy.Route.TRANSCODE.value if reduced else plan.route.value,
            smooth=(native is None or native >= tuning.MIN_REALTIME_RATIO)
            if reduced
            else plan.streamable,
            detail=policy.size_name(asset.width, asset.height),
        )
    )
    if reduced and all(rung.height != plan.scale_height for rung in ladder):
        across = policy.scaled_width(asset.width, asset.height, plan.scale_height or 0)
        entries.append(
            Quality(
                label=f"{min(across or 0, plan.scale_height or 0)}p",
                height=plan.scale_height,
                url=default_url,
                route=plan.route.value,
                smooth=plan.streamable,
            )
        )

    entries.extend(
        _converted(asset, ladder, base=base, cpu_count=cpu_count, encoder_rate=encoder_rate)
    )
    return entries


def _converted(
    asset: Asset,
    ladder: tuple[policy.Rung, ...],
    *,
    base: str,
    cpu_count: int,
    encoder_rate: float | None,
) -> list[Quality]:
    entries: list[Quality] = []
    for rung in ladder:
        ratio = policy.projected_realtime(
            width=asset.width,
            height=asset.height,
            fps=asset.fps,
            vcodec=(asset.vcodec or "").lower(),
            cpu_count=cpu_count,
            scale_height=rung.height,
            encoder_rate=encoder_rate,
        )
        entries.append(
            Quality(
                label=f"{rung.short}p",
                height=rung.height,
                url=f"{base}/hls/index.m3u8{rung_query(rung.height)}",
                route=policy.Route.TRANSCODE.value,
                smooth=ratio is None or ratio >= tuning.MIN_REALTIME_RATIO,
            )
        )
    return entries
