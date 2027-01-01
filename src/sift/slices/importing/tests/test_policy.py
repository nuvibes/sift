# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from sift.kernel.config import Settings
from sift.kernel.content import ContentStore, Lack
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.ingress import Origin, verify_ingress
from sift.slices.importing.service import ImportPolicy
from sift.slices.importing.store import RootPreferences, copy_answers
from sift.testing.fixtures import LibraryRoot

CORPUS = Path(__file__).resolve().parents[3] / "kernel" / "tests" / "fixtures" / "ingress"


async def a_file_in(
    root: LibraryRoot, content: ContentStore, settings: Settings, name: str = "clip.mp4"
) -> str:
    landed = root.path / name
    landed.write_bytes((CORPUS / "accepted.mp4").read_bytes())
    checked = verify_ingress(landed, origin=Origin.SCAN, settings=settings)
    ingested = await content.ingest(checked, root_id=root.id, rel_path=name)
    return ingested.asset.id


async def a_second_folder(database: Database, where: Path) -> LibraryRoot:
    directory = where / "second"
    directory.mkdir(exist_ok=True)
    root_id = new_id()
    await database.execute(
        "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, ?, ?, ?)",
        (root_id, "second", str(directory), 1_700_000_000),
    )
    return LibraryRoot(id=root_id, path=directory)


async def a_file_in_both(
    first: LibraryRoot,
    second: LibraryRoot,
    content: ContentStore,
    settings: Settings,
) -> str:
    asset_id = await a_file_in(first, content, settings)
    again = await a_file_in(second, content, settings)
    assert again == asset_id, "the same bytes in two folders became two assets"
    return asset_id


pytestmark = pytest.mark.anyio


class Preferences:
    def __init__(self, **values: Any) -> None:
        self.values = values
        self.asked: list[str] = []

    async def get_app(self, key: str) -> Any:
        self.asked.append(key)
        return self.values.get(key, False)

    async def get_user(self, user_id: str, key: str) -> Any:  # pragma: no cover
        raise AssertionError("the gate has no account to read for")


GATES = {
    "thumbnail": ("importing.generate", "performance.generate_thumbnails"),
    "preview": ("importing.generate", "performance.generate_previews"),
    "face_scan": ("importing.identify", "faces.enabled", "performance.scan_faces_on_import"),
}

OVERRIDABLE = (
    "importing.generate",
    "importing.identify",
    "performance.generate_thumbnails",
    "performance.scan_faces_on_import",
)


def policy_over(
    preferences: Preferences, content: ContentStore, roots: RootPreferences
) -> ImportPolicy:
    return ImportPolicy(
        settings=preferences,
        content=content,
        roots=roots,
        gates=GATES,
        overridable=OVERRIDABLE,
    )


async def test_every_key_has_to_be_on(temp_db: Database, content_store: ContentStore) -> None:
    roots = RootPreferences(temp_db)
    every = dict.fromkeys(GATES["face_scan"], True)

    for missing in GATES["face_scan"]:
        preferences = Preferences(**{**every, missing: False})
        allowed = await policy_over(preferences, content_store, roots).allows("face_scan")
        assert allowed is False, f"{missing} was off and the scan was queued anyway"

    preferences = Preferences(**every)
    assert await policy_over(preferences, content_store, roots).allows("face_scan") is True


async def test_a_job_nothing_governs_always_runs(
    temp_db: Database, content_store: ContentStore
) -> None:
    preferences = Preferences()
    policy = policy_over(preferences, content_store, RootPreferences(temp_db))

    assert await policy.allows("probe") is True
    assert await policy.allowed_among("probe", ["a", "b"]) == {"a", "b"}
    assert preferences.asked == [], "an ungoverned job read a setting"


async def test_a_folder_can_answer_differently(
    temp_db: Database,
    content_store: ContentStore,
    library_root: LibraryRoot,
    settings: Settings,
) -> None:
    roots = RootPreferences(temp_db)
    preferences = Preferences(
        **{"importing.generate": True, "performance.generate_thumbnails": True}
    )
    policy = policy_over(preferences, content_store, roots)

    asset_id = await a_file_in(library_root, content_store, settings)

    assert await policy.allows("thumbnail", asset_id) is True

    await roots.set(library_root.id, {"performance.generate_thumbnails": False})

    assert await policy.allows("thumbnail", asset_id) is False, (
        "the folder said no and the work was queued anyway"
    )
    assert await policy.allows("thumbnail") is True


async def test_a_folder_following_the_library_still_has_a_say(
    temp_db: Database,
    content_store: ContentStore,
    library_root: LibraryRoot,
    settings: Settings,
    tmp_path: Path,
) -> None:
    roots = RootPreferences(temp_db)
    preferences = Preferences(
        **{"importing.generate": True, "performance.generate_thumbnails": True}
    )
    policy = policy_over(preferences, content_store, roots)
    second = await a_second_folder(temp_db, tmp_path)

    asset_id = await a_file_in_both(library_root, second, content_store, settings)

    assert await policy.allows("thumbnail", asset_id) is True, "the known positive"

    await roots.set(library_root.id, {"performance.generate_thumbnails": False})

    assert await policy.allows("thumbnail", asset_id) is True, (
        "a folder with no answer of its own was read as having no say, so one no refused the work"
    )


async def test_every_folder_saying_no_is_the_one_case_that_refuses(
    temp_db: Database,
    content_store: ContentStore,
    library_root: LibraryRoot,
    settings: Settings,
    tmp_path: Path,
) -> None:
    roots = RootPreferences(temp_db)
    preferences = Preferences(
        **{"importing.generate": True, "performance.generate_thumbnails": True}
    )
    policy = policy_over(preferences, content_store, roots)
    second = await a_second_folder(temp_db, tmp_path)

    asset_id = await a_file_in_both(library_root, second, content_store, settings)
    for root in (library_root, second):
        await roots.set(root.id, {"performance.generate_thumbnails": False})

    assert await policy.allows("thumbnail", asset_id) is False, (
        "both folders said no and the work was queued anyway"
    )
    assert "performance.generate_thumbnails" not in preferences.asked, (
        "every folder had answered and the library was asked anyway"
    )


async def test_one_folder_saying_yes_carries_a_library_that_says_no(
    temp_db: Database,
    content_store: ContentStore,
    library_root: LibraryRoot,
    settings: Settings,
    tmp_path: Path,
) -> None:
    roots = RootPreferences(temp_db)
    preferences = Preferences(
        **{"importing.generate": True, "performance.generate_thumbnails": False}
    )
    policy = policy_over(preferences, content_store, roots)
    second = await a_second_folder(temp_db, tmp_path)

    asset_id = await a_file_in_both(library_root, second, content_store, settings)

    assert await policy.allows("thumbnail", asset_id) is False, "the known positive"

    await roots.set(second.id, {"performance.generate_thumbnails": True})

    assert await policy.allows("thumbnail", asset_id) is True, (
        "the folder asked for the work and the library's no refused it"
    )


async def test_going_back_to_following_the_library(
    temp_db: Database,
    content_store: ContentStore,
    library_root: LibraryRoot,
    settings: Settings,
) -> None:
    roots = RootPreferences(temp_db)
    preferences = Preferences(
        **{"importing.generate": True, "performance.generate_thumbnails": True}
    )
    policy = policy_over(preferences, content_store, roots)

    asset_id = await a_file_in(library_root, content_store, settings)

    await roots.set(library_root.id, {"performance.generate_thumbnails": False})
    await roots.set(library_root.id, {"performance.generate_thumbnails": None})

    assert await roots.for_root(library_root.id) == {}, "the override was stored, not removed"
    assert await policy.allows("thumbnail", asset_id) is True

    preferences.values["performance.generate_thumbnails"] = False
    assert await policy.allows("thumbnail", asset_id) is False, (
        "the folder kept an old copy of the answer instead of following the library"
    )


async def test_a_folder_cannot_answer_a_feature_s_own_consent(
    temp_db: Database, content_store: ContentStore
) -> None:
    policy = policy_over(Preferences(), content_store, RootPreferences(temp_db))

    offered = policy.overridable()

    assert "faces.enabled" not in offered
    assert "performance.scan_faces_on_import" in offered, (
        "nothing about recognition can be answered per folder, which is not the intent either"
    )


async def test_the_gates_are_readable_so_the_screen_can_draw_the_same_groups(
    temp_db: Database, content_store: ContentStore
) -> None:
    policy = policy_over(Preferences(), content_store, RootPreferences(temp_db))

    assert dict(policy.gates) == GATES
    assert set(policy.gates) == set(GATES)


async def test_a_file_in_no_folder_at_all_is_asked_about_nothing(
    temp_db: Database, content_store: ContentStore, library_root: LibraryRoot, settings: Settings
) -> None:
    policy = policy_over(Preferences(), content_store, RootPreferences(temp_db))
    asset_id = await a_file_in(library_root, content_store, settings)
    await temp_db.execute("DELETE FROM asset_locations WHERE asset_id = ?", (asset_id,))

    assert await policy._overrides_for(asset_id) == []
    assert await policy._overrides_for(None) == []


async def test_a_folder_can_be_put_back_to_following_the_library(
    temp_db: Database, content_store: ContentStore, library_root: LibraryRoot
) -> None:
    prefs = RootPreferences(temp_db)
    await prefs.set(library_root.id, {"importing.generate": False, "importing.identify": False})
    assert await prefs.for_root(library_root.id) != {}

    await prefs.clear(library_root.id)

    assert await prefs.for_root(library_root.id) == {}


async def test_asking_about_several_folders_answers_for_every_one_of_them(
    temp_db: Database, content_store: ContentStore, library_root: LibraryRoot, tmp_path: Path
) -> None:
    prefs = RootPreferences(temp_db)
    second = await a_second_folder(temp_db, tmp_path)
    await prefs.set(library_root.id, {"importing.generate": False})

    found = await prefs.for_roots([library_root.id, second.id])

    assert found == {library_root.id: {"importing.generate": False}, second.id: {}}
    assert list(found) == [library_root.id, second.id], "the order asked for was not kept"
    assert await prefs.for_roots([]) == {}


async def _distinct_file_in(
    root: LibraryRoot, content: ContentStore, settings: Settings, name: str, tail: bytes
) -> str:
    landed = root.path / name
    landed.write_bytes((CORPUS / "accepted.mp4").read_bytes() + tail)
    checked = verify_ingress(landed, origin=Origin.SCAN, settings=settings)
    ingested = await content.ingest(checked, root_id=root.id, rel_path=name)
    return ingested.asset.id


async def test_a_folder_that_refuses_takes_its_files_out_of_both_ends_of_the_bar(
    temp_db: Database,
    content_store: ContentStore,
    library_root: LibraryRoot,
    settings: Settings,
    tmp_path: Path,
) -> None:
    from sift.kernel.jobs.families import Family
    from sift.slices.importing.products import Product, ProductRegistry, count_lacking

    roots = RootPreferences(temp_db)
    preferences = Preferences(
        **{"importing.generate": True, "performance.generate_thumbnails": True}
    )
    policy = policy_over(preferences, content_store, roots)
    second = await a_second_folder(temp_db, tmp_path)

    refused = await _distinct_file_in(library_root, content_store, settings, "a.mp4", b"\x00a")
    followed = await _distinct_file_in(second, content_store, settings, "b.mp4", b"\x00b")
    both = await _distinct_file_in(library_root, content_store, settings, "c.mp4", b"\x00c")
    assert both == await _distinct_file_in(second, content_store, settings, "c.mp4", b"\x00c")
    assert len({refused, followed, both}) == 3
    await temp_db.execute("UPDATE assets SET probed_at = 1")

    async def on() -> bool:
        return True

    async def lack() -> Lack:
        return Lack(condition="1")

    async def nothing(_arg: object) -> Any:
        return set()

    registry = ProductRegistry(night_start=_hour, policy=policy)
    registry.register(
        Product(
            key="thumbnails",
            label="Thumbnails",
            help="",
            switched_on=on,
            lack=lack,
            lacking_among=nothing,
            build=nothing,
            family=Family.GENERATE,
            governed_by="thumbnail",
        )
    )

    assert (await count_lacking(registry, content_store, ["thumbnails"], [])).each == {
        "thumbnails": 3
    }
    assert await policy.folder_term("thumbnail") is None

    await roots.set(library_root.id, {"performance.generate_thumbnails": False})
    assert await policy.allows("thumbnail", refused) is False
    assert await policy.allows("thumbnail", both) is True

    within = await registry.within(registry.get("thumbnails"))  # type: ignore[arg-type]
    assert (await count_lacking(registry, content_store, ["thumbnails"], [])).each == {
        "thumbnails": 2
    }
    assert await content_store.asset_count(within) == 2
    assert await content_store.asset_count() == 3
    assert await policy.folder_term("probe") is None


async def _hour() -> str:
    return "23:00"


async def test_the_files_a_folder_turns_work_on_for_are_the_ones_the_policy_allows(
    temp_db: Database,
    content_store: ContentStore,
    library_root: LibraryRoot,
    settings: Settings,
    tmp_path: Path,
) -> None:
    roots = RootPreferences(temp_db)
    second = await a_second_folder(temp_db, tmp_path)
    one = await _distinct_file_in(library_root, content_store, settings, "a.mp4", b"\x00a")
    other = await _distinct_file_in(second, content_store, settings, "b.mp4", b"\x00b")
    both = await _distinct_file_in(library_root, content_store, settings, "c.mp4", b"\x00c")
    await _distinct_file_in(second, content_store, settings, "c.mp4", b"\x00c")
    await temp_db.execute(
        "UPDATE asset_locations SET status = 'missing' WHERE asset_id = ? AND root_id = ?",
        (both, library_root.id),
    )
    files = [one, other, both]
    key = "performance.generate_thumbnails"
    seen: dict[tuple[bool, bool | None], set[str]] = {}
    for library in (True, False):
        policy = policy_over(
            Preferences(**{"importing.generate": True, key: library}), content_store, roots
        )
        for answer in (True, False, None):
            await roots.set(library_root.id, {key: answer})
            wanted = {one for one in files if await policy.allows("thumbnail", one, pressed=True)}
            assert await policy.wanted_anywhere("thumbnail") is bool(wanted)
            if wanted:
                term = Lack("1", within=await policy.folder_term("thumbnail"))
                assert await content_store.true_among(term, files) == wanted, (library, answer)
            seen[library, answer] = wanted
            started = {one for one in files if await policy.allows("thumbnail", one)}
            assert await policy.allowed_among("thumbnail", [*files, "in no folder"]) == (
                started | ({"in no folder"} if library else set())
            )

    assert seen[False, True] == {one, both}, "off, and one folder turns it on"
    assert seen[True, False] == {other, both}, "on, and one folder refuses it"
    assert seen[False, None] == seen[False, False] == set()

    await roots.set(library_root.id, {key: True})
    assert await policy.folder_term("thumbnail", as_if_on=True) is None, (
        "work a Build makes whatever the library says is narrowed by a refusal alone"
    )


async def test_a_page_of_files_is_asked_about_in_as_many_reads_as_one_file(
    temp_db: Database,
    content_store: ContentStore,
    library_root: LibraryRoot,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    policy = policy_over(
        Preferences(**{"importing.generate": True, "performance.generate_thumbnails": True}),
        content_store,
        RootPreferences(temp_db),
    )
    files = [
        await _distinct_file_in(library_root, content_store, settings, f"{n}.mp4", bytes([0, n]))
        for n in range(1, 9)
    ]
    fetch, reads = Database.fetch_all, []

    async def counted(self: Database, sql: str, *more: Any, **named: Any) -> Any:
        reads.append(sql)
        return await fetch(self, sql, *more, **named)

    monkeypatch.setattr(Database, "fetch_all", counted)
    assert await policy.allowed_among("thumbnail", files[:1]) == set(files[:1])
    one = len(reads)
    assert await policy.allowed_among("thumbnail", files) == set(files)
    assert len(reads) == 2 * one


async def test_a_press_is_not_asked_whether_the_work_starts_on_its_own(
    temp_db: Database, content_store: ContentStore
) -> None:
    import sift.main  # noqa: F401

    await temp_db.initialize_schema()
    preferences = Preferences(
        **{
            "importing.generate": False,
            "performance.generate_thumbnails": True,
            "importing.identify": False,
            "faces.enabled": False,
            "performance.scan_faces_on_import": False,
        }
    )
    policy = policy_over(preferences, content_store, RootPreferences(temp_db))

    assert await policy.allows("thumbnail") is False, "arrival still follows the When"
    assert await policy.allows("thumbnail", pressed=True) is True
    assert await policy.refused_by("face_scan", pressed=True) == "faces.enabled", (
        "and a press still asks whether the feature exists at all"
    )


MUSIC_GATES = {"audio_fingerprint": ("importing.generate", "music.fingerprint")}


def music_policy(
    preferences: Preferences, content: ContentStore, roots: RootPreferences
) -> ImportPolicy:
    return ImportPolicy(
        settings=preferences,
        content=content,
        roots=roots,
        gates=MUSIC_GATES,
        overridable=("importing.generate", "music.fingerprint"),
    )


async def test_a_press_reads_music_whatever_the_switch_says(
    temp_db: Database, content_store: ContentStore
) -> None:
    import sift.main  # noqa: F401

    await temp_db.initialize_schema()
    preferences = Preferences(**{"importing.generate": True, "music.fingerprint": False})
    policy = music_policy(preferences, content_store, RootPreferences(temp_db))

    assert await policy.refused_by("audio_fingerprint") == "music.fingerprint", (
        "the known positive: unpressed, the switch refuses"
    )
    assert await policy.refused_by("audio_fingerprint", pressed=True) is None


async def test_the_count_of_what_is_left_counts_what_a_press_reads(
    temp_db: Database, content_store: ContentStore, library_root: LibraryRoot
) -> None:
    import sift.main  # noqa: F401

    roots = RootPreferences(temp_db)
    preferences = Preferences(**{"importing.generate": True, "music.fingerprint": False})
    policy = music_policy(preferences, content_store, roots)

    await roots.set(library_root.id, {"music.fingerprint": False})
    assert await policy.folder_term("audio_fingerprint") is None

    await roots.set(library_root.id, {"importing.generate": False})
    assert await policy.folder_term("audio_fingerprint") is None


async def test_a_root_is_asked_before_a_file_is_in_it(
    temp_db: Database,
    content_store: ContentStore,
    library_root: LibraryRoot,
    tmp_path: Path,
) -> None:
    roots = RootPreferences(temp_db)
    preferences = Preferences(**{"importing.generate": True, "music.fingerprint": False})
    policy = music_policy(preferences, content_store, roots)
    silent = await a_second_folder(temp_db, tmp_path)

    await roots.set(library_root.id, {"music.fingerprint": True})

    assert await policy.allows_for_root("audio_fingerprint", library_root.id) is True
    assert await policy.allows_for_root("audio_fingerprint", silent.id) is False, (
        "a folder that says nothing follows a library that says off"
    )

    preferences.values["music.fingerprint"] = True
    await roots.set(silent.id, {"music.fingerprint": False})
    assert await policy.allows_for_root("audio_fingerprint", silent.id) is False
    assert await policy.allows_for_root("audio_fingerprint", library_root.id) is True
    asked = len(preferences.asked)
    assert await policy.allows_for_root("probe", silent.id) is True
    assert len(preferences.asked) == asked


async def test_a_folder_made_a_library_folder_of_its_own_answers_as_before(
    temp_db: Database, library_root: LibraryRoot, tmp_path: Path
) -> None:
    roots = RootPreferences(temp_db)
    made = new_id()
    await temp_db.execute(
        "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, ?, ?, ?)",
        (made, "trips", str(tmp_path / "trips"), 1_700_000_000),
    )
    await roots.set(library_root.id, {"importing.generate": False, "importing.identify": False})
    await roots.set(made, {"importing.identify": True})

    async with temp_db.write() as connection:
        await copy_answers(connection, library_root.id, made)

    assert await roots.for_root(made) == {"importing.generate": False, "importing.identify": True}
