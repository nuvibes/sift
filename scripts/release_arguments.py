# SPDX-License-Identifier: AGPL-3.0-or-later
"""The command line of `release.py`: its flags, and which of them go together."""

from __future__ import annotations

import argparse
from pathlib import Path

#: Not a `SIFT_` name: the application refuses to start beside a `SIFT_` variable it does not know.
TOOLS_DIR_VARIABLE = "RELEASE_TOOLS_DIR"


def arguments(argv: list[str] | None) -> argparse.Namespace:
    """The command line, refused where two flags contradict each other."""
    parser = argparse.ArgumentParser(description="Build one Sift installer.")
    parser.add_argument(
        "--skip-vendor",
        action="store_true",
        help="reuse the vendor/bin already here instead of re-verifying it",
    )
    parser.add_argument(
        "--no-sign", action="store_true", help="stop after the hash, without signing"
    )
    parser.add_argument(
        "--packages-only",
        action="store_true",
        help="build the runtime and the drag addon from the lock files, and no installer",
    )
    parser.add_argument(
        "--publish",
        action="store_true",
        help="after the build and the signature, publish the release on GitHub",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="with --publish: build nothing, send nothing, and say what publishing would do",
    )
    parser.add_argument(
        "--no-build",
        action="store_true",
        help="with --publish: sign if need be and publish the release built for this version",
    )
    parser.add_argument(
        "--check-suite",
        action="store_true",
        help="ask only what --publish asks first: did the whole suite pass on this tree",
    )
    parser.add_argument(
        "--pre-release",
        action="store_true",
        help="with --publish: mark it a pre-release, which the update check never offers",
    )
    parser.add_argument(
        "--tools-dir",
        type=Path,
        help=f"the folder a release tool not on PATH is found in (else {TOOLS_DIR_VARIABLE})",
    )
    args = parser.parse_args(argv)
    # Beside --publish it is still only the question: a launcher that always publishes can ask it.
    asking = {"check_suite", "publish", "tools_dir"}
    if args.check_suite and {name for name, given in vars(args).items() if given} - asking:
        parser.error("--check-suite only asks; nothing goes with it but --publish")
    if args.packages_only and (args.publish or args.no_sign or args.skip_vendor):
        parser.error("--packages-only makes no installer; drop --publish, --no-sign, --skip-vendor")
    if not args.publish and (args.dry_run or args.no_build or args.pre_release):
        parser.error("--dry-run, --no-build and --pre-release go with --publish")
    if args.publish and args.no_sign:
        parser.error("a release is published signed or not at all; drop --no-sign")
    return args
