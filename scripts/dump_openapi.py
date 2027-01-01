#!/usr/bin/env python
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
from pathlib import Path


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit(f"usage: {sys.argv[0]} <output.json>")

    scratch = tempfile.mkdtemp(prefix="sift-schema-")
    try:
        os.environ.setdefault("SIFT_DATA_DIR", str(Path(scratch) / "data"))
        os.environ.setdefault("SIFT_CACHE_DIR", str(Path(scratch) / "cache"))

        from sift.main import create_app

        schema = create_app().openapi()
        Path(sys.argv[1]).write_text(
            json.dumps(schema, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n"
        )
    finally:
        shutil.rmtree(  # nosemgrep: sift-no-file-removal-outside-delete-trash
            scratch, ignore_errors=True
        )


if __name__ == "__main__":
    main()
