# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from time import monotonic
from typing import Any, TypeVar, cast

from sift.kernel.being_deleted import staying
from sift.kernel.changes import About, mark_of
from sift.kernel.content.backlog import KIND_AND_LENGTH, StoredCounts, Term, Totals, by_length
from sift.kernel.content.identity_derivatives import owed_again
from sift.kernel.content.identity_models import (
    _EVERY_READ_FILE,
    RECIPE_VERSIONS,
    DerivativeKind,
    Lack,
    Lacking,
    LibraryPage,
    PageKey,
    VerdictProduct,
    Within,
    _made_for_sql,
)
from sift.kernel.content.identity_store import StoreCore
from sift.kernel.content.perceptual import FINGERPRINT_VERSION
from sift.kernel.content.presence import HAS_A_PRESENT_COPY
from sift.kernel.db import in_clause
from sift.kernel.ingress import Kind
from sift.kernel.sql_splice import splice

_T = TypeVar("_T")

MOVED_BY = frozenset({About.LIBRARY, About.ARRIVALS, About.SETTINGS, About.JOBS})

HELD_AT_MOST_SECONDS = 300.0

_HELD_KEPT = 256

_OUTSIDE_REFUSING_ROOTS = (
    "(NOT EXISTS (SELECT 1 FROM asset_locations l WHERE l.asset_id = a.id"
    " AND l.root_id IN (SELECT value FROM json_each(?)))"
    " OR EXISTS (SELECT 1 FROM asset_locations l WHERE l.asset_id = a.id"
    " AND l.root_id NOT IN (SELECT value FROM json_each(?))))"
)


def wanted_outside(refusing: Sequence[Sequence[str]]) -> Within | None:
    sets = [json.dumps(sorted(set(roots))) for roots in refusing if roots]
    if not sets:
        return None
    return Within(
        condition=" AND ".join([_OUTSIDE_REFUSING_ROOTS] * len(sets)),
        params=tuple(value for one in sets for value in (one, one)),
    )


_INSIDE_ALLOWING_ROOTS = (
    "EXISTS (SELECT 1 FROM asset_locations l WHERE l.asset_id = a.id"
    " AND l.root_id IN (SELECT value FROM json_each(?)))"
)


def wanted_inside(allowing: Sequence[Sequence[str]]) -> Within | None:
    sets = [json.dumps(sorted(set(roots))) for roots in allowing if roots]
    if not sets:
        return None
    return Within(" AND ".join([_INSIDE_ALLOWING_ROOTS] * len(sets)), tuple(sets))


def wanted_by_both(one: Within | None, other: Within | None) -> Within | None:
    if one is None or other is None:
        return one or other
    return Within(f"({one.condition}) AND ({other.condition})", (*one.params, *other.params))


_IN_ROOTS = (
    "EXISTS (SELECT 1 FROM asset_locations l WHERE l.asset_id = a.id AND l.status = 'present'"
    " AND l.root_id IN (SELECT value FROM json_each(?)))"
)


def _in_roots(statement: str, roots: Sequence[str] | None) -> str:
    return statement.replace("<<IN_ROOTS>>", "" if roots is None else f" AND {_IN_ROOTS}")


def _roots_bound(roots: Sequence[str] | None) -> tuple[Any, ...]:
    return () if roots is None else (json.dumps(sorted(set(roots))),)


_AMONG = " AND a.id IN (SELECT value FROM json_each(?))"


def _term_params(lacks: Sequence[Lack]) -> list[Any]:
    params: list[Any] = []
    for one in lacks:
        params.extend(one.params)
        if one.within is not None:
            params.extend(one.within.params)
        if one.product is not None:
            params.append(one.product)
    return params


_COUNT_UNREAD = splice(
    """
SELECT COUNT(*) AS total FROM assets a
 WHERE a.probed_at IS NULL
   AND {{PRESENT}}
   AND NOT EXISTS (SELECT 1 FROM file_verdicts v
                    WHERE v.asset_id = a.id AND v.product = ? AND v.transient = 0)
""",
    PRESENT=HAS_A_PRESENT_COPY,
)

_ANY_UNREAD = splice(
    """
SELECT EXISTS (SELECT 1 FROM assets a
                WHERE a.probed_at IS NULL
                  AND {{PRESENT}}
                  AND NOT EXISTS (SELECT 1 FROM file_verdicts v
                                   WHERE v.asset_id = a.id AND v.product = ? AND v.transient = 0))
       AS found
""",
    PRESENT=HAS_A_PRESENT_COPY,
)

_UNREAD_PAGE = splice(
    """
SELECT a.id FROM assets a
 WHERE a.probed_at IS NULL
   AND {{PRESENT}}
   AND NOT EXISTS (SELECT 1 FROM file_verdicts v
                    WHERE v.asset_id = a.id AND v.product = ? AND v.transient = 0)
 ORDER BY a.added_at, a.id
 LIMIT ? OFFSET ?
""",
    PRESENT=HAS_A_PRESENT_COPY,
)

_HAS_A_PLACE = "EXISTS (SELECT 1 FROM asset_locations l WHERE l.asset_id = a.id)"

_COUNT_ASSETS = splice("SELECT COUNT(*) AS total FROM assets a WHERE {{PLACE}}", PLACE=_HAS_A_PLACE)

_COUNT_PLACED = "SELECT COUNT(DISTINCT asset_id) AS total FROM asset_locations"

_MADE_FOR_READ: Mapping[str, str] = {
    VerdictProduct.PREVIEWS.value: _made_for_sql(DerivativeKind.PREVIEW),
    VerdictProduct.SPRITES.value: _made_for_sql(DerivativeKind.SPRITE),
    "music": "(a.acodec IS NOT NULL)",
}

UNREAD_KINDS: Mapping[str, frozenset[str]] = {
    VerdictProduct.PREVIEWS.value: frozenset({Kind.GIF.value, Kind.VIDEO.value}),
    VerdictProduct.SPRITES.value: frozenset({Kind.GIF.value, Kind.VIDEO.value}),
    "music": frozenset({Kind.VIDEO.value}),
}


def _of_kinds(kinds: frozenset[str]) -> str:
    return "(" + " OR ".join(f"+a.media_type = '{one}'" for one in sorted(kinds)) + ")"


_COMING = """(a.probed_at IS NULL
      AND NOT EXISTS (SELECT 1 FROM file_verdicts pv
                       WHERE pv.asset_id = a.id AND pv.product = ? AND pv.transient = 0))"""

_COUNT_COMING = """
SELECT COUNT(*) AS total FROM assets a
 WHERE {{PRESENT}}
   AND {{COMING}} AND {{MADE_FOR_UNREAD}}
   AND NOT EXISTS (SELECT 1 FROM file_verdicts v
                    WHERE v.asset_id = a.id AND v.product = ? AND v.transient = 0)
"""


def _bar_statement(template: str, product: str | None) -> str:
    kinds = UNREAD_KINDS.get(product or "")
    unread = _EVERY_READ_FILE if kinds is None else _of_kinds(kinds)
    return splice(template, PRESENT=HAS_A_PRESENT_COPY, COMING=_COMING, MADE_FOR_UNREAD=unread)


_NARROWED = (*sorted(set(_MADE_FOR_READ) | set(UNREAD_KINDS)), None)

_COUNT_COMING_OF = {key: _bar_statement(_COUNT_COMING, key) for key in _NARROWED}

_NAMING_FACTS = splice(
    """
SELECT a.id AS id, a.title AS title, a.release_date AS release_date, a.added_at AS added_at,
       a.site_code AS site_code, u.name AS creator, s.name AS site
  FROM assets a
  LEFT JOIN usernames u ON u.id = (
        SELECT au.username_id
          FROM asset_usernames au
         WHERE au.asset_id = a.id AND {{STAYS}}
         ORDER BY au.decided_at IS NULL, au.decided_at, au.username_id
         LIMIT 1)
  LEFT JOIN sites s ON s.id = u.site_id
 WHERE a.id IN (?*)
""",
    STAYS=staying("'username'", "au.username_id"),
)

_NAMING_FACTS_AT_ONCE = 500

_ASSET_IDS_PAGE = splice(
    """
SELECT a.id, a.added_at FROM assets a
 WHERE a.probed_at IS NOT NULL
   AND {{PRESENT}}
   AND (a.added_at, a.id) > (?, ?)<<IN_ROOTS>>
 ORDER BY a.added_at, a.id
 LIMIT ?
""",
    PRESENT=HAS_A_PRESENT_COPY,
)

_BEFORE_EVERY_FILE = (-(2**63), "")

LACKS_FINGERPRINT = """(
       (a.media_type = 'image' AND a.phash IS NULL)
    OR (a.media_type = 'gif'   AND (a.phash IS NULL OR a.videohash IS NULL))
    OR (a.media_type NOT IN ('image', 'gif')
        AND (a.phash IS NULL OR a.videohash IS NULL
             OR a.oshash IS NULL OR a.video_phash IS NULL))
    OR a.fingerprint_version < ?
  )"""

_WITHOUT_DERIVATIVE = (
    "NOT EXISTS (SELECT 1 FROM derivatives d WHERE d.asset_id = a.id AND d.kind = ?)"
)

LACKS_DERIVATIVE = (
    "NOT EXISTS (SELECT 1 FROM derivatives d"
    " WHERE d.asset_id = a.id AND d.kind = ? AND d.recipe_version >= ?)"
)

_LACKS_DERIVATIVE_OF = {
    kind: splice(
        "({{MADE_FOR}} AND ({{LACKS}} OR {{OWED_AGAIN}}))",
        MADE_FOR=_made_for_sql(kind),
        LACKS=LACKS_DERIVATIVE,
        OWED_AGAIN=owed_again(kind),
    )
    for kind in DerivativeKind
}


def lacks_fingerprint() -> Lack:
    return Lack(
        LACKS_FINGERPRINT,
        params=(FINGERPRINT_VERSION,),
        product=VerdictProduct.FINGERPRINTS.value,
    )


def lacks_derivative(kinds: Sequence[DerivativeKind]) -> Lack | None:
    if not kinds:
        return None
    bound: list[Any] = []
    for kind in kinds:
        bound += [kind.value, RECIPE_VERSIONS[kind]]
    return Lack(_any_of([_LACKS_DERIVATIVE_OF[kind] for kind in kinds]), tuple(bound))


def without_derivative(kind: DerivativeKind) -> Lack:
    return Lack(_WITHOUT_DERIVATIVE, (kind.value,))


def without_fingerprint() -> Lack:
    return Lack("a.fingerprint_version IS NULL")


def _any_of(conditions: Sequence[str]) -> str:
    return "(" + " OR ".join(conditions) + ")"


_COUNT_LACKING = splice(
    """
SELECT <<EACH>>, COALESCE(SUM(<<ANY>>), 0) AS files
FROM (SELECT <<TERMS>> FROM assets a
      WHERE a.probed_at IS NOT NULL
        AND {{PRESENT}}<<IN_ROOTS>>)
""",
    PRESENT=HAS_A_PRESENT_COPY,
)

_COUNT_LACKING_BY_KIND = splice(
    """
SELECT kind, <<EACH>>, COALESCE(SUM(<<ANY>>), 0) AS files
FROM (SELECT {{KIND}} AS kind, <<TERMS>> FROM assets a
      WHERE a.probed_at IS NOT NULL
        AND {{PRESENT}}<<IN_ROOTS>><<AMONG>>)
GROUP BY kind
""",
    PRESENT=HAS_A_PRESENT_COPY,
    KIND=KIND_AND_LENGTH,
)

_KINDS_OF = """
SELECT id, media_type FROM assets WHERE id IN (SELECT value FROM json_each(?))
"""

_COUNT_LACKING_VISIBLE = splice(
    """
SELECT <<EACH>>, COALESCE(SUM(<<ANY>>), 0) AS files
FROM (SELECT <<TERMS>> FROM assets a
      JOIN viewer_assets va ON va.asset_id = a.id AND va.user_id = ? AND va.concealed = 0
      WHERE a.probed_at IS NOT NULL
        AND {{PRESENT}}<<IN_ROOTS>>)
""",
    PRESENT=HAS_A_PRESENT_COPY,
)

_COUNT_LACKING_CONCEALED = splice(
    """
SELECT <<EACH>>, COALESCE(SUM(<<ANY>>), 0) AS files
FROM (SELECT <<TERMS>> FROM viewer_assets va
      JOIN assets a ON a.id = va.asset_id
      WHERE va.user_id = ? AND va.concealed = 1
        AND a.probed_at IS NOT NULL
        AND {{PRESENT}}<<IN_ROOTS>>)
""",
    PRESENT=HAS_A_PRESENT_COPY,
)

_NOT_VERDICTED = (
    "NOT EXISTS (SELECT 1 FROM file_verdicts v"
    " WHERE v.asset_id = a.id AND v.product = ? AND v.transient = 0)"
)


def _within_term(condition: str, params: tuple[Any, ...], within: Within | None) -> Term:
    if within is None:
        return Term(condition, params)
    return Term(f"{condition} AND ({within.condition})", (*params, *within.params))


def _within_statement(statement: str, within: Within) -> str:
    joiner = " AND " if " WHERE " in statement else " WHERE "
    return f"{statement}{joiner}({within.condition})"


def _term(one: Lack) -> str:
    parts = [f"({one.condition})"]
    if one.within is not None:
        parts.append(f"({one.within.condition})")
    if one.product is not None:
        parts.append(_NOT_VERDICTED)
    return parts[0] if len(parts) == 1 else "(" + " AND ".join(parts) + ")"


_READ_AND_PRESENT = splice(
    "a.probed_at IS NOT NULL AND {{PRESENT}}<<IN_ROOTS>>", PRESENT=HAS_A_PRESENT_COPY
)


def _kept_terms(
    lacks: Sequence[Lack], ticked: Sequence[bool], roots: Sequence[str] | None
) -> list[Term]:
    head, bound = _in_roots(_READ_AND_PRESENT, roots), _roots_bound(roots)
    terms = [Term(f"{head} AND {_term(one)}", (*bound, *_term_params([one]))) for one in lacks]
    chosen = [one for one, on in zip(lacks, ticked, strict=True) if on]
    if chosen:
        terms.append(_union_term(chosen, roots))
    return terms


def _union_term(lacks: Sequence[Lack], roots: Sequence[str] | None) -> Term:
    head, bound = _in_roots(_READ_AND_PRESENT, roots), _roots_bound(roots)
    if len(lacks) == 1:
        return Term(f"{head} AND {_term(lacks[0])}", (*bound, *_term_params(lacks)))
    either = " OR ".join(_term(one) for one in lacks)
    return Term(f"{head} AND ({either})", (*bound, *_term_params(lacks)))


_KEPT_CANDIDATES = """
WITH t AS (SELECT bit, folded_to FROM backlog_terms WHERE signature = ? AND building = 0)
SELECT id FROM (
  SELECT f.asset_id AS id FROM t JOIN backlog_files f
      ON f.asset_id > ? AND (f.mask >> t.bit) & 1 = 1
  UNION
  SELECT m.asset_id AS id FROM t JOIN backlog_moved m
      ON m.asset_id > ? AND m.seq > t.folded_to
  UNION
  SELECT '' AS id WHERE NOT EXISTS (SELECT 1 FROM t))
 ORDER BY id
 LIMIT ?
"""

_TRUE_AMONG = (
    "SELECT a.id FROM assets a WHERE a.id IN (SELECT value FROM json_each(?)) AND <<TERM>>"
)

_TRUE_AFTER = "SELECT a.id FROM assets a WHERE a.id > ? AND <<TERM>> ORDER BY a.id LIMIT ?"


def _with_term(statement: str, term: Term) -> str:
    return statement.replace("<<TERM>>", f"({term.condition})")


@dataclass(frozen=True, slots=True)
class LackingPage:
    ids: list[str]
    last: str
    done: bool


def _lacking_of(totals: Sequence[Totals], count: int) -> Lacking:
    files = sum(totals[count].values()) if len(totals) > count else 0
    return Lacking(each=tuple(sum(one.values()) for one in totals[:count]), files=files)


def _lacking_by_kind(totals: Sequence[Totals], count: int) -> dict[str, Lacking]:
    kinds = [by_length(one)[0] for one in totals]
    files, lengths = by_length(totals[count]) if len(totals) > count else ({}, {})
    return {
        kind: Lacking(
            each=tuple(one.get(kind, 0) for one in kinds[:count]),
            files=files.get(kind, 0),
            lengths=lengths if kind == "video" else {},
        )
        for kind in sorted({kind for one in kinds for kind in one})
    }


def _lacking_statement(
    lacks: Sequence[Lack],
    ticked: Sequence[bool],
    *,
    statement: str = _COUNT_LACKING,
    roots: Sequence[str] | None = None,
    among: Sequence[str] | None = None,
) -> str:

    terms = ", ".join(f"{_term(one)} AS t{n}" for n, one in enumerate(lacks))
    each = ", ".join(f"COALESCE(SUM(t{n}), 0) AS n{n}" for n in range(len(lacks)))
    any_ticked = " OR ".join(f"t{n}" for n, on in enumerate(ticked) if on) or "0"
    return (
        _in_roots(statement, roots)
        .replace("<<AMONG>>", "" if among is None else _AMONG)
        .replace("<<TERMS>>", terms)
        .replace("<<EACH>>", each)
        .replace("<<ANY>>", any_ticked)
    )


class Counts(StoreCore):
    @property
    def _kept(self) -> StoredCounts:
        kept: StoredCounts | None = getattr(self, "_kept_counts", None)
        if kept is None:
            kept = self._kept_counts = StoredCounts(self._db, self._clock)
        return kept

    async def _held(self, key: tuple[object, ...], count: Callable[[], Awaitable[_T]]) -> _T:
        mark = mark_of(MOVED_BY)
        if mark is None:
            return await count()
        held = self._held_counts.get(key)
        if held is not None and held[0] == mark and monotonic() - held[1] < HELD_AT_MOST_SECONDS:
            return cast(_T, held[2])
        taken_at = monotonic()
        value = await count()
        if mark_of(MOVED_BY) == mark:
            if len(self._held_counts) >= _HELD_KEPT:
                self._held_counts.clear()
            self._held_counts[key] = (mark, taken_at, value)
        return value

    async def asset_count(self, within: Within | None = None) -> int:
        statement = _COUNT_PLACED if within is None else _COUNT_ASSETS
        term = _within_term(_HAS_A_PLACE, (), within)

        async def count() -> int:
            kept = await self._kept.totals([term])
            if kept is not None:
                return sum(kept[0].values())
            return await self._count_within(statement, within)

        return await self._held(("asset_count", within), count)

    async def read_count(self) -> int:
        return await self.asset_count(Within("a.probed_at IS NOT NULL", ()))

    async def coming_count(self, product: str, within: Within | None = None) -> int:
        statement = _COUNT_COMING_OF.get(product, _COUNT_COMING_OF[None])
        params = (VerdictProduct.PROBE.value, product)
        return await self._held(
            ("coming", product, within), lambda: self._count_bound(statement, params, within)
        )

    async def _count_bound(
        self, statement: str, params: tuple[Any, ...], within: Within | None
    ) -> int:
        if within is not None:
            statement, params = _within_statement(statement, within), (*params, *within.params)
        (row,) = await self._db.fetch_all(statement, params)
        return int(row["total"])

    async def _count_within(self, statement: str, within: Within | None) -> int:
        if within is None:
            (row,) = await self._db.fetch_all(statement, ())
        else:
            (row,) = await self._db.fetch_all(_within_statement(statement, within), within.params)
        return int(row["total"])

    async def naming_facts(self, asset_ids: Sequence[str]) -> dict[str, dict[str, object]]:
        rows: dict[str, dict[str, object]] = {}
        ids = list(asset_ids)
        for start in range(0, len(ids), _NAMING_FACTS_AT_ONCE):
            sql, params = in_clause(_NAMING_FACTS, ids[start : start + _NAMING_FACTS_AT_ONCE])
            for row in await self._db.fetch_all(sql, params):
                rows[str(row["id"])] = dict(row)
        return rows

    async def asset_ids_page(
        self, *, after: PageKey | None = None, limit: int, roots: Sequence[str] | None = None
    ) -> LibraryPage:
        added_at, asset_id = after if after is not None else _BEFORE_EVERY_FILE
        rows = await self._db.fetch_all(
            _in_roots(_ASSET_IDS_PAGE, roots), (added_at, asset_id, *_roots_bound(roots), limit)
        )
        ids = [str(row["id"]) for row in rows]
        last = (int(rows[-1]["added_at"]), ids[-1]) if rows else after
        return LibraryPage(ids=ids, last=last)

    async def lacking_page(
        self,
        lacks: Sequence[Lack],
        *,
        after: str | None = None,
        limit: int,
        roots: Sequence[str] | None = None,
    ) -> LackingPage:
        start = after or ""
        if not lacks:
            return LackingPage(ids=[], last=start, done=True)
        term = _union_term(lacks, roots)
        kept = await self._kept.totals([term])
        rows = []
        if kept is not None:
            rows = await self._db.fetch_all(_KEPT_CANDIDATES, (term.signature, start, start, limit))
        if kept is None or (rows and rows[0]["id"] == ""):
            statement = _with_term(_TRUE_AFTER, term)
            found = await self._db.fetch_all(statement, (start, *term.params, limit))
            ids = [str(row["id"]) for row in found]
            return LackingPage(ids=ids, last=ids[-1] if ids else start, done=len(ids) < limit)
        candidates = [str(row["id"]) for row in rows]
        if not candidates:
            return LackingPage(ids=[], last=start, done=True)
        true = await self._db.fetch_all(
            _with_term(_TRUE_AMONG, term),
            (json.dumps(candidates), *term.params),
        )
        now = {str(row["id"]) for row in true}
        return LackingPage(
            ids=[one for one in candidates if one in now],
            last=candidates[-1],
            done=len(candidates) < limit,
        )

    async def true_among(self, lack: Lack, asset_ids: Sequence[str]) -> set[str]:
        if not asset_ids:
            return set()
        term = Term(_term(lack), tuple(_term_params([lack])))
        rows = await self._db.fetch_all(
            _with_term(_TRUE_AMONG, term), (json.dumps(sorted(set(asset_ids))), *term.params)
        )
        return {str(row["id"]) for row in rows}

    async def unread_page(self, *, offset: int, limit: int) -> list[str]:
        rows = await self._db.fetch_all(_UNREAD_PAGE, (VerdictProduct.PROBE.value, limit, offset))
        return [row["id"] for row in rows]

    async def count_lacking(
        self,
        lacks: Sequence[Lack],
        *,
        ticked: Sequence[bool] | None = None,
        roots: Sequence[str] | None = None,
    ) -> Lacking:
        if not lacks:
            return Lacking(each=(), files=0)
        flags = [True] * len(lacks) if ticked is None else list(ticked)
        if len(flags) != len(lacks):
            raise ValueError("count_lacking needs one tick per term")
        params = [*_term_params(lacks), *_roots_bound(roots)]
        statement = _lacking_statement(lacks, flags, roots=roots)
        terms = _kept_terms(lacks, flags, roots)

        async def count() -> Lacking:
            kept = await self._kept.totals(terms)
            if kept is not None:
                return _lacking_of(kept, len(lacks))
            (row,) = await self._db.fetch_all(statement, params)
            return Lacking(
                each=tuple(int(row[f"n{n}"]) for n in range(len(lacks))),
                files=int(row["files"]),
            )

        return await self._held((statement, *params), count)

    async def count_lacking_kept(
        self, lacks: Sequence[Lack], *, roots: Sequence[str] | None = None
    ) -> Lacking | None:
        if not lacks:
            return Lacking(each=(), files=0)
        kept = await self._kept.totals(_kept_terms(lacks, [True] * len(lacks), roots))
        return None if kept is None else _lacking_of(kept, len(lacks))

    async def count_lacking_by_kind(
        self,
        lacks: Sequence[Lack],
        *,
        ticked: Sequence[bool] | None = None,
        roots: Sequence[str] | None = None,
        among: Sequence[str] | None = None,
        kept_only: bool = False,
    ) -> dict[str, Lacking]:
        if not lacks:
            return {}
        flags = [True] * len(lacks) if ticked is None else list(ticked)
        if len(flags) != len(lacks):
            raise ValueError("count_lacking needs one tick per term")
        statement = _lacking_statement(
            lacks, flags, statement=_COUNT_LACKING_BY_KIND, roots=roots, among=among
        )
        params = [*_term_params(lacks), *_roots_bound(roots), *_roots_bound(among)]
        terms = _kept_terms(lacks, flags, roots)

        async def count() -> dict[str, Lacking]:
            kept = None if among is not None else await self._kept.totals(terms)
            if kept is not None:
                return _lacking_by_kind(kept, len(lacks))
            if kept_only and among is None:
                return {}
            rows = await self._db.fetch_all(statement, params)
            counted = [*(f"n{n}" for n in range(len(lacks))), "files"]
            totals = [{str(row["kind"]): int(row[one]) for row in rows} for one in counted]
            return _lacking_by_kind(totals, len(lacks))

        if kept_only and among is None:
            return await count()
        return dict(await self._held((statement, *params), count))

    async def kinds_of(self, asset_ids: Sequence[str]) -> dict[str, str]:
        if not asset_ids:
            return {}
        rows = await self._db.fetch_all(_KINDS_OF, (json.dumps(sorted(set(asset_ids))),))
        return {str(row["id"]): str(row["media_type"]) for row in rows}

    async def count_lacking_visible(
        self, user_id: str, lacks: Sequence[Lack], *, admin: bool = False
    ) -> Lacking:
        if not lacks:
            return Lacking(each=(), files=0)
        params = _term_params(lacks)
        params.append(user_id)
        flags = [True] * len(lacks)
        if admin:
            return await self._less_concealed(await self.count_lacking(lacks), user_id, lacks)
        statement = _lacking_statement(lacks, flags, statement=_COUNT_LACKING_VISIBLE)
        (row,) = await self._db.fetch_all(statement, params)
        return Lacking(
            each=tuple(int(row[f"n{n}"]) for n in range(len(lacks))),
            files=int(row["files"]),
        )

    async def count_lacking_visible_kept(
        self, user_id: str, lacks: Sequence[Lack]
    ) -> Lacking | None:
        every = await self.count_lacking_kept(lacks)
        if every is None or not lacks:
            return every
        return await self._less_concealed(every, user_id, lacks)

    async def _less_concealed(self, every: Lacking, user_id: str, lacks: Sequence[Lack]) -> Lacking:
        statement = _lacking_statement(
            lacks, [True] * len(lacks), statement=_COUNT_LACKING_CONCEALED
        )
        (held,) = await self._db.fetch_all(statement, [*_term_params(lacks), user_id])
        return Lacking(
            each=tuple(n - int(held[f"n{i}"]) for i, n in enumerate(every.each)),
            files=every.files - int(held["files"]),
        )

    async def unread_count(self) -> int:

        async def count() -> int:
            (row,) = await self._db.fetch_all(_COUNT_UNREAD, (VerdictProduct.PROBE.value,))
            return int(row["total"])

        return await self._held(("unread",), count)

    async def any_unread(self) -> bool:
        (row,) = await self._db.fetch_all(_ANY_UNREAD, (VerdictProduct.PROBE.value,))
        return bool(row["found"])
