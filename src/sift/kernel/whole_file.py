# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from sift.kernel.long_paths import system_path, write_bytes


def write_json_whole(target: Path, value: Any) -> None:
    partial = target.with_name(target.name + ".partial")
    write_bytes(partial, json.dumps(value, indent=1, sort_keys=True).encode("utf-8"))
    os.replace(system_path(partial), system_path(target))
