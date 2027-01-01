# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from typing import Annotated

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
    Request,
    Response,
    status,
)

from sift.kernel.access import (
    Viewer,
)
from sift.kernel.serving import KEEPABLE, serve_file
from sift.kernel.site_icons import host_of as site_icon_host
from sift.kernel.site_icons import path_of as site_icon_path
from sift.kernel.site_icons import slug_for as site_icon_slug
from sift.slices.auth import current_viewer
from sift.slices.people.router_base import _NOT_FOUND

router = APIRouter(tags=["people"])


_LONGEST_HOST = 253


def _pack_slug_for_link(host: str) -> str | None:
    try:
        labels = site_icon_host(host).split(".")
    # quirk: Python's urlsplit raises on an unclosed bracket, which it reads as a broken IPv6 address
    except ValueError:
        return None
    for start in range(max(len(labels) - 1, 0)):
        found = site_icon_slug(".".join(labels[start:]))
        if found is not None:
            return found
    return None


# quirk: FastAPI matches routes in the order they are declared, so a parameter takes a word declared after it
@router.get("/sites/icons/for")
async def site_icon_for_link(
    request: Request,
    viewer: Annotated[Viewer, Depends(current_viewer)],
    host: Annotated[str, Query(min_length=1, max_length=_LONGEST_HOST)],
) -> Response:
    """The shipped logo for the site a link is on, by the link's host, or 404 where there is none.

    **The host and not the address.**
    """
    del viewer
    slug = _pack_slug_for_link(host)
    path = site_icon_path(slug) if slug is not None else None
    if path is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, _NOT_FOUND, headers=KEEPABLE)
    return await serve_file(request, path, media_type="image/png", headers=KEEPABLE)


@router.get("/sites/icons/{slug}")
async def site_icon(
    slug: str,
    request: Request,
    viewer: Annotated[Viewer, Depends(current_viewer)],
) -> Response:
    """One site's logo out of the pack that ships with Sift.

    **The slug is compared against the manifest before it is part of a path**
    """
    del viewer
    path = site_icon_path(slug)
    if path is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, _NOT_FOUND, headers=KEEPABLE)
    return await serve_file(request, path, media_type="image/png", headers=KEEPABLE)
