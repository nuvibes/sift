# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.slices.logs.router import router
from sift.slices.logs.tail import LINE_CAP, MOST_LINES, tail_of

__all__ = ["LINE_CAP", "MOST_LINES", "router", "tail_of"]
