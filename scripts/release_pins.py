# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from pathlib import Path

import check_shipped_advisories
import release_gates
from release_common import MANIFEST, ReleaseFailed

QUOTED = 5


def check_the_notices(manifest: Path = MANIFEST) -> None:
    missing = release_gates.unrecorded(release_gates.read_manifest(manifest))
    if missing:
        more = f" and {len(missing) - 8} more" if len(missing) > 8 else ""
        raise ReleaseFailed(
            f"{manifest.name} records no licence or source for {', '.join(missing[:8])}{more}. "
            "Read each from the library's own files and record it under `inside`."
        )


def check_the_shipped_advisories() -> str:
    code, lines = check_shipped_advisories.judge(say=lambda _line: None)
    if code == 0:
        return lines[-1]
    more = f" and {len(lines) - QUOTED} more" if len(lines) > QUOTED else ""
    raise ReleaseFailed(
        f"The advisories against what the installer ships do not pass: "
        f"{'; '.join(lines[:QUOTED])}{more}. Run python scripts/check_shipped_advisories.py, then "
        "move the pin or record why each is passed in scripts/shipped_advisories_accounted.tsv."
    )
