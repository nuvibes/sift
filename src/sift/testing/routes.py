# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every route an application answers, in the order it is asked."""

from __future__ import annotations

from collections.abc import Iterator


def leaf_routes(routes: object, prefix: str = "") -> Iterator[tuple[str, object]]:
    """Each route with its whole path, descending through mounts and included routers."""
    for route in routes:  # type: ignore[attr-defined]
        included = getattr(route, "original_router", None)
        if included is not None:
            context = getattr(route, "include_context", None)
            yield from leaf_routes(included.routes, prefix + (getattr(context, "prefix", "") or ""))
        elif hasattr(route, "routes") and not hasattr(route, "methods"):
            yield from leaf_routes(route.routes, prefix + str(getattr(route, "path", "")))
        else:
            yield prefix + str(getattr(route, "path", "")), route
