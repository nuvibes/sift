# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from enum import StrEnum


class Family(StrEnum):
    SCAN = "scan"
    GENERATE = "generate"
    FINGERPRINT = "fingerprint"
    IDENTIFY = "identify"
    SEMANTIC = "semantic"
    OTHER = "other"


class ModelsOf(StrEnum):
    """Whose models a pass waits for, by the settings section they are downloaded in."""

    FACES = "faces"
    SEMANTIC = "semantic"


FAMILY_LABELS: dict[Family, str] = {
    Family.SCAN: "Scan",
    Family.GENERATE: "Generate",
    Family.FINGERPRINT: "Fingerprint",
    Family.IDENTIFY: "Identify",
    Family.SEMANTIC: "Process files for Smart Search",
    Family.OTHER: "Other",
}

LONG_PASSES: tuple[Family, ...] = (
    Family.SCAN,
    Family.GENERATE,
    Family.FINGERPRINT,
    Family.IDENTIFY,
    Family.SEMANTIC,
)


@dataclass(frozen=True, slots=True)
class Chore:
    job_type: str
    label: str
    task: str | None = None
    priced: bool = True


@dataclass(frozen=True, slots=True)
class OwnEstimate:
    waiting: bool = False
    seconds: int | None = None


_OWN_ESTIMATES: dict[str, Callable[[], OwnEstimate]] = {}


def estimate_itself(job_type: str, read: Callable[[], OwnEstimate]) -> None:
    _OWN_ESTIMATES[job_type] = read


def own_estimate(job_type: str) -> OwnEstimate | None:
    read = _OWN_ESTIMATES.get(job_type)
    return None if read is None else read()


HOUSEKEEPING: tuple[Chore, ...] = (
    Chore("dedup_scan", "Find duplicate files", task="duplicates"),
    Chore("suggestion_scan", "Suggest People from your folders", task="suggestions"),
    Chore("stash_box_scan", "Look up new files on stash-boxes", task="enrichment"),
    Chore("download", "Downloads"),
    Chore("transcode", "Video conversions"),
    Chore("swap_session", "Swaps", priced=False),
    Chore("backup_run", "Automatic backup", task="backup", priced=False),
)


BACKGROUND: frozenset[str] = frozenset(
    {
        "scan",
        "scan_count",
        "extra_copies",
        "library_reconcile",
        "keep_probes",
        "identify_file",
        "generate_file",
        "reidentify",
        "face_regroup",
        "face_rematch",
        "face_starters",
        "face_people_from_files",
        "face_box_questions",
        "face_floor",
        "face_whole_picture",
        "semantic_whole_picture",
        "semantic_clear",
        "stash_arrived",
        "stash_box_creator_picture",
        "stash_box_link_invented",
        "music_lookup",
        "loop_thumbnail",
    }
)


CHECKS: dict[str, Family] = {"library_reconcile": Family.SCAN}


PRODUCT_FAMILIES: dict[str, Family] = {
    "thumbnails": Family.GENERATE,
    "previews": Family.GENERATE,
    "sprites": Family.GENERATE,
    "fingerprints": Family.FINGERPRINT,
    "music": Family.FINGERPRINT,
    "faces": Family.IDENTIFY,
    "watermarks": Family.IDENTIFY,
    "meaning": Family.SEMANTIC,
}


def products_of(family: Family | None = None, job_type: str | None = None) -> list[str]:
    if job_type is not None:
        return [key for key, made in PRODUCT_TYPES.items() if made == job_type]
    return sorted(key for key, whose in PRODUCT_FAMILIES.items() if whose is family)


PRODUCT_TYPES: dict[str, str] = {
    "thumbnails": "thumbnail",
    "previews": "preview",
    "sprites": "sprite",
    "fingerprints": "fingerprint_file",
    "music": "audio_fingerprint",
    "faces": "face_scan",
    "watermarks": "watermark_read",
    "meaning": "semantic_describe",
}


def pass_of(family: Family, products: Iterable[str] | None) -> Family:
    named = {PRODUCT_FAMILIES[one] for one in products or () if one in PRODUCT_FAMILIES}
    return named.pop() if family in LONG_PASSES and len(named) == 1 else family


AGAIN = "again"
