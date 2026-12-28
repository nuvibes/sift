# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a release asks of the pin file before it builds: every library inside a shipped program has
its licence and source recorded, and no advisory against a pinned version is unjudged."""

from __future__ import annotations

from pathlib import Path

import check_shipped_advisories
import release_gates
from release_common import MANIFEST, ReleaseFailed

#: How many lines a refusal quotes before it counts the rest.
QUOTED = 5


def check_the_notices(manifest: Path = MANIFEST) -> None:
    """Refuse a signed build while a library inside a shipped program has no licence or source."""
    missing = release_gates.unrecorded(release_gates.read_manifest(manifest))
    if missing:
        more = f" and {len(missing) - 8} more" if len(missing) > 8 else ""
        raise ReleaseFailed(
            f"{manifest.name} records no licence or source for {', '.join(missing[:8])}{more}. "
            "Read each from the library's own files and record it under `inside`."
        )


def check_the_shipped_advisories() -> str:
    """Refuse a release while an advisory is not judged, a line of the record of the judged ones
    is stale, or the question could not be asked. Else how many were asked."""
    code, lines = check_shipped_advisories.judge(say=lambda _line: None)
    if code == 0:
        return lines[-1]
    more = f" and {len(lines) - QUOTED} more" if len(lines) > QUOTED else ""
    raise ReleaseFailed(
        f"The advisories against what the installer ships do not pass: "
        f"{'; '.join(lines[:QUOTED])}{more}. Run python scripts/check_shipped_advisories.py, then "
        "move the pin or record why each is passed in scripts/shipped_advisories_accounted.tsv."
    )
