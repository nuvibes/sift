# SPDX-License-Identifier: AGPL-3.0-or-later
"""The diagnostics recorder: Start, do the slow thing, Stop, and a plain verdict with its evidence.

The server keeps what it writes anyway while the window is open; the browser that pressed Start
times its own requests, and the two are joined by the correlation id each answer carries. Admin
only: a recording describes the whole installation's work."""

from __future__ import annotations

from sift.slices.diagnosis.recorder import RECORDER
from sift.slices.diagnosis.router import router

__all__ = ["RECORDER", "router"]
