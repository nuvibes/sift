# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from collections.abc import Sequence

from sift.kernel.content.identity_models import Reach, Verdict, VerdictProduct, _verdict_from_row
from sift.kernel.content.identity_store import StoreCore
from sift.kernel.content.presence import HAS_A_PRESENT_COPY
from sift.kernel.db import Row, in_clause
from sift.kernel.sql_splice import splice

_RECORD_VERDICT = """
INSERT INTO file_verdicts (asset_id, product, code, reason, transient, at)
VALUES (?, ?, ?, ?, ?, ?)
ON CONFLICT(asset_id, product) DO UPDATE SET
  code = excluded.code, reason = excluded.reason, transient = excluded.transient, at = excluded.at
"""

_VERDICT_OF = "SELECT * FROM file_verdicts WHERE asset_id = ? AND product = ?"

_VERDICTS_OF = "SELECT * FROM file_verdicts WHERE asset_id = ? ORDER BY product"

_VERDICTED_AMONG = """
SELECT asset_id FROM file_verdicts WHERE asset_id IN (?*) AND product = ? AND transient = 0
"""

_STANDING_AMONG = """
SELECT * FROM file_verdicts
 WHERE asset_id IN (?*) AND transient = 0 AND product IN (SELECT value FROM json_each(?))
 ORDER BY asset_id, product
"""

_REACH_OF = splice(
    """
SELECT a.id, {{PRESENT}} AS present, a.probed_at IS NOT NULL AS probed,
       (SELECT v.transient FROM file_verdicts v WHERE v.asset_id = a.id AND v.product = ?)
         AS transient
  FROM assets a WHERE a.id IN (SELECT value FROM json_each(?))
""",
    PRESENT=HAS_A_PRESENT_COPY,
)

_REFUSING = "SELECT DISTINCT product FROM file_verdicts WHERE transient = 0"

_VERDICTED_IDS = "SELECT asset_id FROM file_verdicts WHERE product = ? AND transient = 0"

_CLEAR_VERDICTS = "DELETE FROM file_verdicts WHERE product = ?"

_OFFER_THE_EMPTY_AGAIN = """
UPDATE assets
   SET phash = NULL, videohash = NULLIF(videohash, ''), oshash = NULLIF(oshash, ''),
       video_phash = NULLIF(video_phash, '')
 WHERE phash = ''
"""

_CLEAR_TRANSIENT_VERDICTS = "DELETE FROM file_verdicts WHERE asset_id = ? AND transient = 1"


def _reach(row: Row) -> Reach:
    if not row["present"]:
        return Reach.GONE
    if row["transient"] == 0:
        return Reach.REFUSED
    if not row["probed"]:
        return Reach.UNREAD
    return Reach.OPEN if row["transient"] is None else Reach.TRIED


class Verdicts(StoreCore):
    async def record_verdict(
        self,
        asset_id: str,
        product: VerdictProduct | str,
        *,
        code: str,
        reason: str,
        transient: bool = False,
    ) -> None:
        await self._write(
            _RECORD_VERDICT,
            (asset_id, str(product), code, reason, 1 if transient else 0, self._now()),
        )
        if str(product) == VerdictProduct.IDENTITY.value:
            self._legacy_remaining = None

    async def verdict_of(self, asset_id: str, product: VerdictProduct | str) -> Verdict | None:
        row = await self._db.fetch_one(_VERDICT_OF, (asset_id, str(product)))
        return None if row is None else _verdict_from_row(row)

    async def verdicts_of(self, asset_id: str) -> list[Verdict]:
        rows = await self._db.fetch_all(_VERDICTS_OF, (asset_id,))
        return [_verdict_from_row(row) for row in rows]

    async def verdicted_among(
        self, product: VerdictProduct | str, asset_ids: Sequence[str]
    ) -> set[str]:
        if not asset_ids:
            return set()
        sql, params = in_clause(_VERDICTED_AMONG, list(asset_ids))
        rows = await self._db.fetch_all(sql, [*params, str(product)])
        return {str(row["asset_id"]) for row in rows}

    async def reach_of(
        self, asset_ids: Sequence[str], product: VerdictProduct | str
    ) -> dict[str, Reach]:
        if not asset_ids:
            return {}
        rows = await self._db.fetch_all(_REACH_OF, (str(product), json.dumps(list(asset_ids))))
        return {str(row["id"]): _reach(row) for row in rows}

    async def standing_verdicts_among(
        self, asset_ids: Sequence[str], products: Sequence[str]
    ) -> dict[str, list[Verdict]]:
        if not asset_ids or not products:
            return {}
        sql, params = in_clause(_STANDING_AMONG, list(asset_ids))
        rows = await self._db.fetch_all(sql, [*params, json.dumps(list(products))])
        found: dict[str, list[Verdict]] = {}
        for row in rows:
            verdict = _verdict_from_row(row)
            found.setdefault(verdict.asset_id, []).append(verdict)
        return found

    async def verdicted_ids(self, product: VerdictProduct | str) -> set[str]:
        rows = await self._db.fetch_all(_VERDICTED_IDS, (str(product),))
        return {str(row["asset_id"]) for row in rows}

    async def products_given_up_on(self) -> set[str]:
        return {str(row["product"]) for row in await self._db.fetch_all(_REFUSING, ())}

    async def clear_verdicts(self, product: VerdictProduct | str) -> int:
        async with self._db.write() as connection:
            cursor = await connection.execute(_CLEAR_VERDICTS, (str(product),))
            cleared = max(cursor.rowcount, 0)
            if str(product) == VerdictProduct.FINGERPRINTS.value:
                await connection.execute(_OFFER_THE_EMPTY_AGAIN)
        if str(product) == VerdictProduct.IDENTITY.value:
            self._legacy_remaining = None
        return cleared

    async def forget_transient_verdicts(self, asset_id: str) -> int:
        async with self._db.write() as connection:
            cursor = await connection.execute(_CLEAR_TRANSIENT_VERDICTS, (asset_id,))
            cleared = max(cursor.rowcount, 0)
        if cleared:
            self._legacy_remaining = None
        return cleared
