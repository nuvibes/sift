# SPDX-License-Identifier: AGPL-3.0-or-later
"""Write the statement ledger: every screen's and press's statements, priced in SQLite's steps.

    python scripts/statement_ledger.py --record
    python scripts/statement_ledger.py --raise select:jobs#4f03d689 --why "..." [--per person]
    python scripts/statement_ledger.py --raise NAME --per viewer --why "..."  # walks a third time
    python scripts/statement_ledger.py --raise NAME --boot --why "..."  # may run before ready
    python scripts/statement_ledger.py --start          # a SQLite version with no record yet
    python scripts/statement_ledger.py --start-from 3.50.4 --raises raises.json --leave NAME

Walks the synthetic library at both sizes (`sift.testing.statement_ledger`) and brings the record
for this SQLite version to what it saw. A fall is written; a statement no longer run leaves. A
rise, a new statement or a new walk of a library-sized table is written only for a name given
with `--raise` and a reason, which is kept beside the number, so the change and its sentence are
reviewed together. Nothing is written when anything is refused, except what `--leave` names: kept
as the record has it, or kept out of it when new, so the gate goes on failing on it.

`--start-from` begins the record for a new SQLite from another version's, so the move to a new
SQLite is held to the same costs instead of starting from whatever the tree costs that day.
`--raises` names many statements, each with its own reason: a JSON object of
`{"NAME": {"why": "...", "per": "library", "boot": false}}`, `per` and `boot` optional.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

from sift.testing import statement_ledger as ledger


def _raises(path: str | None) -> dict[str, ledger.Raise]:
    """The raises a `--raises` file names, each with its own reason."""
    if path is None:
        return {}
    named: dict[str, Any] = json.loads(Path(path).read_text(encoding="utf-8"))
    found = {}
    for name, one in named.items():
        per = one.get("per")
        if not one.get("why") or (per is not None and per not in ledger.SUBJECTS):
            raise SystemExit(
                f"{path}: {name} needs a why, and a per from {sorted(ledger.SUBJECTS)}"
            )
        found[name] = ledger.Raise(one["why"], per, bool(one.get("boot", False)))
    return found


def _left(
    base: dict[str, Any], block: dict[str, Any], refused: list[str], names: list[str]
) -> tuple[dict[str, Any], list[str]]:
    """Each named statement as `base` has it, or out of the record when new, with its refusals."""
    block = dict(block)
    for name in names:
        lines = [line for line in refused if line.startswith(f"{name}: ")]
        if not lines:
            raise SystemExit(f"--leave {name}: nothing was refused for it")
        for line in lines:
            print(f"left: {line}")
        refused = [line for line in refused if line not in lines]
        if name in base:
            block[name] = base[name]
        else:
            block.pop(name, None)
    return block, refused


def _priced_by_rows(
    block: dict[str, Any], walks: dict[int, dict[str, ledger.Seen]], raised: dict[str, ledger.Raise]
) -> list[str]:
    """A statement newly priced by the viewer's rows, proved so on the smaller library walked with
    as many of them as the larger has (`ledger.viewer_priced`) before it is written."""
    named = {name: block[name] for name, one in raised.items() if one.per == "viewer"}
    if not named:
        return []
    rowed = ledger.walk(ledger.SIZES[0], viewer_rows=ledger.VIEWER_ROWS).seen
    return ledger.viewer_priced(named, walks, rowed)


def _arguments() -> argparse.Namespace:
    """The command line, refused in words where its flags cannot go together."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--record", action="store_true", help="write falls and removals")
    parser.add_argument("--raise", dest="raised", action="append", default=[], metavar="NAME")
    parser.add_argument("--why", default=None, help="why the named statements may cost more")
    parser.add_argument("--per", default=None, choices=sorted(ledger.SUBJECTS))
    parser.add_argument(
        "--boot", action="store_true", help="the reason is why it may run before boot.ready"
    )
    parser.add_argument("--start", action="store_true", help="the first record for this SQLite")
    parser.add_argument(
        "--start-from",
        default=None,
        metavar="VERSION",
        help="the first record for this SQLite, held to VERSION's: only a fall is free",
    )
    parser.add_argument("--raises", default=None, metavar="FILE", help="raises, each with a why")
    parser.add_argument(
        "--leave",
        action="append",
        default=[],
        metavar="NAME",
        help="refused on purpose: kept as recorded, or out of the record when new",
    )
    args = parser.parse_args()
    if args.raised and not args.why:
        parser.error("--raise needs --why: the reason is kept beside the number")
    if args.start and args.start_from:
        parser.error("--start writes what the tree costs today; --start-from holds it to a record")
    if not (args.record or args.raised or args.raises or args.start or args.start_from):
        parser.error("say --record, --raise NAME --why ..., --raises FILE, --start or --start-from")
    return args


def main() -> int:
    args = _arguments()
    record = ledger.read_record()
    version = ledger.version()
    starting = args.start or args.start_from is not None
    if starting == (version in record):
        print(
            f"SQLite {version}: "
            + ("already recorded; use --record" if starting else "no record yet; use --start")
        )
        return 1
    if args.start_from is not None and args.start_from not in record:
        print(f"SQLite {args.start_from}: no record to start from")
        return 1
    raised = {name: ledger.Raise(args.why, args.per, args.boot) for name in args.raised}
    from_file = _raises(args.raises)
    both = sorted((set(raised) & set(from_file)) | (set(raised) | set(from_file)) & set(args.leave))
    if both:
        print(f"named twice: {', '.join(both)}", file=sys.stderr)
        return 2
    raised.update(from_file)

    started = time.perf_counter()
    walks = {size: ledger.walk(size).seen for size in ledger.SIZES}
    if args.start:
        block = ledger.first_block(walks)
        refused: list[str] = []
    else:
        base = record[args.start_from or version]
        block, refused = ledger.updated(base, walks, raised)
        if args.leave:
            block, refused = _left(base, block, refused, args.leave)
        refused += _priced_by_rows(block, walks, raised)
    for line in refused:
        print(f"refused: {line}")
    if refused:
        return 1
    record[version] = block
    ledger.write_record(record)
    print(
        f"SQLite {version}: {len(block)} statements recorded"
        f" in {time.perf_counter() - started:.0f}s"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
