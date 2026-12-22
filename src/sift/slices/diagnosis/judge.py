# SPDX-License-Identifier: AGPL-3.0-or-later
"""A finished recording read into its verdict and the evidence under it."""

from __future__ import annotations

from typing import Any

from sift.slices.diagnosis.evidence import SCREEN_BAR_MS, Request, joined, waited
from sift.slices.diagnosis.findings import EXPLAINED_ENOUGH, Facts, Finding, took
from sift.slices.diagnosis.verdict import REQUESTS_SHOWN, RULES, STATEMENTS_SHOWN

NOT_EXPLAINED = "Most of the wait isn't explained by what was recorded."
SETTLE_BROWSER = "Record again from the browser where it was slow, and repeat the slow thing."
SETTLE_AGAIN = (
    "Record again and repeat the slow thing while recording, in case the slow thing happened "
    "before you pressed Start."
)


def nothing_slow(requests: list[Request]) -> Finding:
    """Said only when nothing passed a bar, with the slowest thing seen and never a cause."""
    quickest_bar = took(SCREEN_BAR_MS)
    timed = [one for one in requests if not one.streamed]
    figure = (
        f"The slowest answer took {took(timed[0].total_ms)}."
        if timed
        else "No screen asked Sift for anything while recording."
    )
    return Finding(
        name="nothing_slow",
        claimed_ms=0.0,
        headline="Nothing was slower than Sift's own limits.",
        figure=figure,
        context=f"Sift counts an answer within {quickest_bar} as fast enough.",
    )


def _notes(document: dict[str, Any]) -> list[str]:
    notes = []
    if document.get("browser") is None:
        notes.append(
            "This browser's side wasn't recorded, so the network and the page weren't judged."
        )
    if document.get("ended_by_itself"):
        notes.append("The recording ended by itself after 5 minutes.")
    if (document.get("server") or {}).get("dropped"):
        notes.append("Some lines were left out to keep the recording small.")
    return notes


def judge(document: dict[str, Any]) -> dict[str, Any]:
    """The findings that hold, ranked by how much of the wait each explains."""
    requests = joined(document)
    wait = waited(document, requests)
    facts = Facts(document, requests, wait, {id(one): one.rest_ms for one in requests if one.slow})
    total = wait.total_ms
    if total <= 0:
        found = [nothing_slow(requests)]
        explained = 0.0
    else:
        found = [one for rule in RULES if (one := rule(facts)) is not None and one.claimed_ms > 0]
        found.sort(key=lambda one: -one.claimed_ms)
        explained = min(1.0, sum(one.claimed_ms for one in found) / total)
    short = total > 0 and explained < EXPLAINED_ENOUGH
    settle = None
    if short:
        settle = SETTLE_BROWSER if document.get("browser") is None else SETTLE_AGAIN
    return {
        "findings": [
            {
                "name": one.name,
                "share": round(one.claimed_ms / total, 3) if total > 0 else 0.0,
                "headline": one.headline,
                "figure": one.figure,
                "context": one.context,
                "link": one.link,
                "at_the_same_time": one.at_the_same_time,
            }
            for one in found
        ],
        "waited_ms": round(total, 1),
        "explained_share": round(explained, 3),
        "not_explained": NOT_EXPLAINED if short else None,
        "settle": settle,
        "notes": _notes(document),
        "requests": [_request(one) for one in requests[:REQUESTS_SHOWN]],
        "statements": _statements(document),
    }


def _request(one: Request) -> dict[str, Any]:
    def rounded(value: float | None) -> float | None:
        return None if value is None else round(value, 1)

    return {
        "route": one.route,
        "correlation_id": one.correlation_id,
        "status": one.status,
        "total_ms": round(one.total_ms, 1),
        "browser_ms": rounded(one.browser_ms),
        "queued_ms": rounded(one.queued_ms),
        "network_ms": rounded(one.network_ms),
        "server_ms": rounded(one.server_ms),
        "database_wait_ms": round(one.writer_wait_ms + one.read_wait_ms, 1),
        "database_ms": round(one.database_ms, 1),
        "slow": one.slow,
    }


def _statements(document: dict[str, Any]) -> list[dict[str, Any]]:
    totals = (document.get("server") or {}).get("totals", {})
    ranked = sorted(totals.items(), key=lambda pair: -pair[1]["total_ms"])[:STATEMENTS_SHOWN]
    return [{"statement": name, **figures} for name, figures in ranked]
