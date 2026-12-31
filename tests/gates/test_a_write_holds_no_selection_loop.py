# SPDX-License-Identifier: AGPL-3.0-or-later
"""No write loops over a selection, a person's files or the library inside one write.

Sift has one writer, and every press and every task waits behind whatever holds it. A row costs
about two milliseconds once the kept-count triggers fire, so a loop of a few hundred rows inside
one `write()` holds every other writer for a second, and a loop whose length follows the library
holds it for as long as the library is large. Such a write is cut into paced pages instead
(`db_writer.PagePacer`, each page its own write with its own announcement), the way
`photo_sets.add` and `suggestions._attribute` do it.

This walks every `write()`, `telling(...)` and `writing(...)` block and fails on a `for` that
awaits, or an `executemany`, inside one, unless the loop is over a literal or a constant, or is
listed in `BOUNDED` with what bounds it. A new entry needs a bound that stays small however large
the library grows; a route's cap counts only where a page of that size holds the writer briefly.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

SOURCE = Path(__file__).resolve().parents[2] / "src" / "sift"

#: The context managers that hold the writer for their block.
WRITES = frozenset({"write", "telling", "writing", "_writing", "pressed"})

#: Each loop allowed inside one write, keyed `path::function::iterable`, with what bounds it.
BOUNDED: dict[str, str] = {
    "kernel/messages.py::tell_what_arrived::groupby(arrived, key=lambda one: (one[0], one[1]))": (
        "one message a guest and kind with something new, of six kinds, each a few statements"
    ),
    "kernel/selections/store.py::_write::executemany rows": (
        "one paced write of a selection's pages, each a row of many files' ids"
    ),
    "slices/insights/rollup.py::split_stale_days::settled.items()": (
        "the days one pass settles, cut off at SETTLED_ROWS stored rows"
    ),
    "slices/photo_sets/service.py::_made_once::filter(None, orphans)": (
        "the one or two sets a ZIP file's name may be tied back to"
    ),
    "slices/auth/second_step.py::confirm::backup": "the ten backup codes of one user",
    "slices/photo_sets/by_hand.py::_begin_page::page": (
        "one paced page of the Photo Sets an Undo takes off the walls"
    ),
    "kernel/access/catalog/numbers.py::set_username_numbers::by_username.items()": (
        "the usernames one filename pass found numbers for"
    ),
    "kernel/access/lineage.py::inherit::state_rows": "the users holding state on one file",
    "kernel/access/repository/store.py::forget_object::sorted({str(row['subject_user_id']) for row in named})": (
        "the users the grants on one object name"
    ),
    "kernel/access/repository/store.py::give_the_rest::sorted(set(given))": (
        "the guests one paced page of a group's shares reached"
    ),
    "kernel/access/repository/store.py::_write_for_groups::reached": "the guests of one group",
    "kernel/access/repository/store.py::forget_items::(_DELETE_ITEM_GRANTS, groups.FORGET_ITEMS)": (
        "two statements"
    ),
    "slices/sharing/selection.py::_page::left": (
        "as many things as `PRESS_HOLD_TARGET_MS` allows and the rest in the next write, so it"
        " holds the writer for that and one grant more"
    ),
    "slices/sharing/group_selection.py::_page::left": (
        "as many things as `PRESS_HOLD_TARGET_MS` allows and the rest in the next write"
    ),
    "slices/sharing/group_selection.py::_page::members": "the guests of one group",
    "slices/sharing/groups.py::share::reached": "the guests of one group, a message each",
    "slices/sharing/groups.py::_tell_what_is_shared::page": (
        "100 messages a write, of a kind one message cannot hold together"
    ),
    "kernel/content/backlog.py::_ensure::list(known.items())": "the terms of one query",
    "kernel/content/identity_fields.py::set_links::cleaned": "the links of one release",
    "kernel/content/library.py::create_root::await connection.execute_fetchall(_ROOTS)": (
        "the library's roots"
    ),
    "kernel/content/library.py::repoint_root::await connection.execute_fetchall(_ROOTS)": (
        "the library's roots"
    ),
    "kernel/content/library.py::upsert_folder::chain": "the depth of one folder's path",
    "kernel/content/rehoming.py::register::inherit": (
        "the slices that carry their own rows to a folder's new library folder, one hook each"
    ),
    "kernel/content/relocation.py::relocate::resolved": (
        "the library folders of one Change location, which a person chose one by one"
    ),
    "kernel/content/relocation.py::relocate::resolved.items()": (
        "the library folders of one Change location, which a person chose one by one"
    ),
    "kernel/content/relocation.py::write_times::executemany [(mtime, one.root_id, rel_path, size) for rel_path, size, mtime in one.files]": (
        "one page of what a Change location owes, `PagePacer`-sized, at most 5,000 rows"
    ),
    "kernel/content/relocation.py::write_times::executemany [(mtime, one.root_id, rel_path) for rel_path, mtime in one.archives]": (
        "one page of what a Change location owes, `PagePacer`-sized, at most 5,000 rows"
    ),
    "kernel/content/relocation.py::write_times::executemany [(seen_at, one.root_id, rel_path) for rel_path, seen_at in one.folders]": (
        "one page of what a Change location owes, `PagePacer`-sized, at most 5,000 rows"
    ),
    "slices/library_roots/relocation_owed.py::write_down::executemany page": (
        "one page of what a Change location owes, `PagePacer`-sized, at most 5,000 rows"
    ),
    "kernel/content/user_state.py::_write_many::rows": (
        "a heart, pin or rating press, capped at 500 files by its route; one statement writes them"
    ),
    "kernel/db_boot.py::_step::due": "the schema components due a step",
    "kernel/db_boot.py::refresh_statistics::_partners_left(told, await _told_of_partners(connection))": (
        "the partner tables"
    ),
    "kernel/jobs/queue_enqueue.py::enqueue_children::placing": (
        "one page of a build, at most 200, or one file's children"
    ),
    "kernel/jobs/queue_enqueue.py::enqueue_many::rows": "the callers' pages, at most 1,000 jobs",
    "kernel/jobs/queue_settle.py::add_to_weight::added.items()": "the product keys",
    "kernel/jobs/queue_settle.py::set_weight::lacking.items()": "the product keys of one run",
    "kernel/use_history.py::clear_history_of::sorted(_CLEARINGS.items())": (
        "the registered clearings, one statement each"
    ),
    "slices/dedup/index.py::_apply::work": "the five statements of one scan's edits",
    "slices/dedup/service_carrying.py::carry::landed.items()": "the copies of one duplicate group",
    "slices/faces/service_box.py::_record_box_questions::sorted(by_person.items())": (
        "the people in one page of 500 faces"
    ),
    "slices/faces/service_decisions.py::_confirm_together::done": "200 faces a write",
    "slices/faces/service_pack_update.py::_give_to_claimed::newer[start:start + GIVEN_PER_WRITE]": (
        "64 faces a write"
    ),
    "slices/dedup/copies_pass.py::finish::executemany left[:LEFT_PER_WRITE]": "500 rows a write",
    "slices/dedup/copies_pass.py::finish::executemany left[start:start + LEFT_PER_WRITE]": (
        "500 rows a write"
    ),
    "slices/faces/service_fingerprints.py::_give_entry::offered": (
        "the names one entry offers: its name and its aliases"
    ),
    "slices/faces/service_fingerprints.py::undo_fingerprints::aliases": (
        "the names one entry added; an undo receipt"
    ),
    "slices/faces/store_found.py::replace_pass::zip(appearances, crops, strict=True)": (
        "one file's appearances"
    ),
    "slices/faces/store_found.py::extend_pass::zip(appearances, crops, joins, strict=True)": (
        "one file's appearances"
    ),
    "slices/faces/store_grouping.py::remember_ignored::rows": "one pile's faces",
    "slices/faces/store_grouping.py::remember_grouping::rows": "one hand-made pile's faces",
    "slices/faces/store_models.py::remeasure_file::measured": "one file's faces",
    "slices/faces/store_piles.py::replace_piles::batch": "one batch of the paced replace",
    "slices/faces/store_references.py::add_references::faces": "64 faces a person",
    "slices/faces/store_references.py::add_recognized_references::faces": (
        "stops at the room a person has"
    ),
    "slices/faces/store_references.py::retire_starters::range(0, len(wanted), MAX_PAGE_SIZE)": (
        "five starters a person in one run"
    ),
    "slices/faces/store_references.py::bring_back_starters::range(0, len(wanted), MAX_PAGE_SIZE)": (
        "one person's five starters"
    ),
    "slices/faces/store_refusals.py::refuse_page::track_ids": (
        "one paced page of a No over a person's faces (`_refuse_each_page`), 500 at most"
    ),
    "slices/faces/store_refusals.py::unrefuse_page::faces": (
        "one paced page of that No's Undo (`unreject`), 500 at most"
    ),
    "slices/faces/store_removals.py::_remove_page::rows": (
        "one paced page of a faces press; 114 ms the longest write of 500 on 10,000 faces"
    ),
    "slices/faces/store_removals.py::_put_page_back::page": (
        "one paced page of a No's Undo; 123 ms the longest write at 10,000 files"
    ),
    "slices/faces/store_removals.py::_take_page_off::range(0, len(page), _PILES_PER_READ)": (
        "one paced page of a No"
    ),
    "slices/faces/store_removals.py::_take_page_off::rows": (
        "one paced page of a No, its receipt in it; 198 ms the longest write at 10,000 files"
    ),
    "slices/faces/store_showing_others.py::_keep_page::range(0, len(page), _PILES_PER_READ)": (
        "one paced page of a No over files showing other people"
    ),
    "slices/faces/store_showing_others.py::_keep_page::await connection.execute_fetchall(sql, (person_id, *listed))": (
        "one paced page of that No, its receipt in it"
    ),
    "slices/faces/store_showing_others.py::give_filed_back::page": (
        "one paced page of that No's Undo"
    ),
    "slices/faces/store_tracks.py::write_successors::pairs": "one file's appearance pairs",
    "slices/faces/store_found.py::set_statuses::counted.items()": (
        "one settling page, 200 files (`service_base._SETTLED_PER_WRITE`); 15 ms at 200"
    ),
    "slices/faces/store_grouping.py::forget_grouping::rows": (
        "a faces press of up to 500 tracks (route cap); 55 ms at 500"
    ),
    "slices/faces/store_piles.py::add_piles::batch": (
        "one batch of `FACES_PER_WRITE` faces, as a rebuild; 81 ms the longest at 10,000 faces"
    ),
    "slices/faces/store_piles.py::add_to_piles::batch": (
        "one batch of `FACES_PER_WRITE` faces, as a rebuild; 98 ms the longest at 9,000 faces"
    ),
    "slices/faces/store_references.py::remove_references_by_id::range(0, len(wanted), MAX_PAGE_SIZE)": (
        "a faces press of up to 500 (route cap); 10 ms at 500"
    ),
    "slices/faces/store_references.py::unlearn_recognitions::range(0, len(wanted), MAX_PAGE_SIZE)": (
        "the files of one taking back, at most her own picks; 156 ms at 20,000"
    ),
    "kernel/access/repository/store.py::forget_items::range(0, len(wanted), MAX_PAGE_SIZE)": (
        "the files ending in one paced page of a delete, at most 200; 8 ms at 200"
    ),
    "kernel/content/identity_places.py::forget_locations::range(0, len(wanted), MAX_PAGE_SIZE)": (
        "one paced page of a delete's copies (`_forget_paced`), at most 200 files; 137 ms the"
        " longest of 1,532 writes at 10,000 files"
    ),
    "slices/library_roots/service.py::remember_removed::removed": (
        "the copies of one delete page (`PAGE_FILES`, 32 files) or of one file; 5 ms at 32"
    ),
    "slices/importing/store.py::set::values.items()": "the settings of one folder",
    "slices/insights/capture.py::record_visits::kept": "240 visits, the route's cap",
    "slices/loops/service.py::forget_many::loop_ids": (
        "500 Loops, the route's cap; one delete a row, 68 ms for 500"
    ),
    "slices/loops/service.py::supersede::marks": "the Loops of one stretch",
    "slices/music/store.py::write_pairs::pairs": "one file's same-music pairs",
    "slices/search/service.py::forget_gone::rows": "one User's saved filters, at most 200",
    "slices/semantic/store.py::clear_revision::executemany keyed": (
        "one batch of a set's frames, `CLEAR_SET_BATCH`"
    ),
    "slices/semantic/store.py::clear_revision::executemany [(int(row[0]),) for row in files]": (
        "one batch of a set's files, `CLEAR_SET_BATCH`"
    ),
    "slices/semantic/store.py::clear_revision::executemany [(str(row[1]), revision) for row in files]": (
        "one batch of a set's files, `CLEAR_SET_BATCH`"
    ),
    "slices/settings_hub/defaults.py::tell_changed_defaults::_changed_between(before, now)": (
        "the settings changed between releases"
    ),
    "slices/settings_hub/service.py::apply::planned": "the keys of one save",
    "slices/settings_hub/service.py::apply_as_sift::moving": "the keys of one save",
    "slices/settings_hub/service.py::arrange::planned": "the interface keys",
    "slices/songs/service.py::rename_artist::renamed.songs": "one artist's songs",
    "slices/stash_boxes/configured.py::record_asking::boxes": "the enabled stash-boxes",
    "slices/stash_boxes/scanning.py::_keep_answers::asked": "the stash-boxes asked about one file",
    "slices/suggestions/service_filenames.py::group_filings_into_posts::asset_ids": (
        "one post's files"
    ),
    "slices/suggestions/service_undo.py::take_back::written.created_people": (
        "the people one confirmation made"
    ),
    "slices/suggestions/service_undo.py::take_back::written.remembered": (
        "the folders one confirmation remembered"
    ),
    "slices/suggestions/service_undo.py::take_back::written.namesakes": (
        "the namesake folders one confirmation answered"
    ),
    "slices/swap/ingest.py::_file_it::taken": "the people on one arriving file",
    "slices/swap/ingest.py::_file_people::page": (
        "one paced page of the people an offer brings; 32 ms the longest write at 5,000"
    ),
    "slices/watermarks/service.py::_settle::tags": "the tags read from one watermark",
    "slices/watermarks/service.py::take_back::asset_ids": "one receipt's file; an undo receipt",
    "kernel/access/lineage.py::inherit::collection_rows": "the Collections holding one file",
    "kernel/access/lineage.py::inherit::person_rows": "the people on one file",
    "kernel/access/lineage.py::inherit::tag_rows": "the tags one file carries",
    "kernel/content/backlog.py::_build::executemany [(bit,) for bit in order]": (
        "the parts of one query"
    ),
    "kernel/content/user_state.py::add_replay_heat::executemany wanted": (
        "the heat buckets of one file"
    ),
    "kernel/jobs/ledger.py::_keep_prices::executemany rows": "the price rows of one family",
    "kernel/jobs/queue_controls.py::keep_holds::executemany rows": "the paused types and products",
    "kernel/jobs/queue_plans.py::write_plan::executemany [(job_id, s.seq, s.rel_path, s.size, s.mtime_ns, s.kind, s.verdict) for s in steps[at:at + PLAN_WRITE_BATCH]]": (
        "one batch of 500 steps a write"
    ),
    "slices/dedup/index.py::_apply::executemany rows": (
        "one scan's edits to the index, a background job"
    ),
    "slices/dedup/service.py::_file::executemany [(new_id(), pair.asset_a, pair.asset_b, pair.method, pair.distance, pair.duration_gap_ms, now) for pair in pairs]": (
        "the new pairs of one duplicate pass"
    ),
    "slices/faces/forget_all.py::forget_all::executemany [(int(one['rowid']),) for one in rows]": (
        "one turn of the paced forget"
    ),
    "slices/faces/forget_all.py::forget_all::executemany [(str(one['asset_id']), str(one['person_id'])) for one in rows]": (
        "one turn of the paced forget"
    ),
    "slices/faces/service_decisions.py::_confirm_together::chosen.get(track.id, [])": (
        "the filings chosen for one track"
    ),
    "slices/faces/store_kept.py::keep_near::executemany [(one.pile_id, one.person_id, one.likeness, int(one.near), int(one.starters)) for one in rows]": (
        "the near likenesses, one per pile and person"
    ),
    "slices/faces/store_left_out.py::keep::executemany [(job_id, *row) for row in rows[:max(room, 0)]]": (
        "the room left under the import's cap"
    ),
    "slices/faces/store_models.py::keep_folder_read::executemany [(pack_id, recognizer, folder, digest) for digest in dict.fromkeys(digests)]": (
        "the pictures of one person's folder"
    ),
    "slices/faces/store_models.py::remeasure_file::piles": "the piles one file's faces sit in",
    "slices/library_roots/service.py::bring_back_many::files": "a page of files the caller sends",
    "slices/people/merge.py::merge_many::ready.going": (
        "a merge of at most 100 files (`merge_paged.MOST_WHILE_WAITING`); a larger one is a task"
    ),
    "slices/people/site_merge.py::merge_many::ready.going": (
        "a merge of at most 40 files (`router_merges.MOST_SITE_FILES_WHILE_WAITING`); a larger"
        " one is a task"
    ),
    "slices/people/deleting.py::begin::_CLEARED[kind]": "a few statements, one thing's own rows",
    "slices/people/deleting.py::_remove::_PAGED[kind]": "a check of each of a few tables",
    "slices/people/service_files.py::write_page::gone.items()": (
        "the Sites of one press a page's files came off"
    ),
    "slices/people/service_files.py::write_page::page": "one paced page",
    "slices/people/service_files.py::write_page::person_ids": (
        "the people of one press, at most 500 by its route; one read each, inside the time the"
        " paced page is measured by"
    ),
    "slices/people/service_files.py::write_page::site_ids": "the Sites of one press",
    "slices/people/service_files.py::write_page::site_names": "the Sites of one press",
    "slices/semantic/store.py::_forget_in_batches::executemany [(int(row[0]),) for row in rows]": (
        "one batch of the paced forget"
    ),
    "slices/semantic/store.py::frame_vectors_filled::await connection.execute_fetchall(_OWED, ())": (
        "the owed range, one row or none, its keys one fill batch"
    ),
    "slices/semantic/store.py::frame_vectors_filled::executemany [(frame, str(row[1]), str(row[2]), at_ms, vector) for frame, row, at_ms, vector in zip(numbers, keys, moments, vectors, strict=True)]": (
        "one fill batch"
    ),
    "slices/songs/service.py::_paced::page": "one paced page",
    "slices/stash_migration/waiting.py::_write_rows::executemany files": (
        "the files of one paced page of a run's waiting rows; 15 ms the longest write at 100,000"
    ),
    "slices/stash_migration/waiting.py::_write_rows::executemany waiting": (
        "one paced page of a run's waiting rows, at most 2,000; 15 ms the longest at 100,000"
    ),
    "slices/stash_migration/waiting.py::replace::executemany batch": (
        "one paced page of a run's waiting records, at most 2,000"
    ),
    "slices/suggestions/store.py::remember_waiting_numbers::executemany [(site, number, files, now) for site, number, files in waiting]": (
        "the username numbers the library cannot name"
    ),
}

#: Loops inside one write measured or reckoned past 250 ms today, each with its size: owed a paced
#: rewrite (or, for a change seen whole, a task that answers at the press). May only shrink.
OWED: dict[str, str] = {}


def _is_write(item: ast.withitem) -> bool:
    call = item.context_expr
    if not isinstance(call, ast.Call):
        return False
    func = call.func
    name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
    return name in WRITES


def _constant(node: ast.expr) -> bool:
    """A literal, a constant's name, or a range of either: a loop over it does not grow."""
    if isinstance(node, ast.Tuple | ast.List | ast.Set):
        return all(_constant(one) for one in node.elts)
    if isinstance(node, ast.Constant):
        return True
    if isinstance(node, ast.Name):
        return node.id.lstrip("_").isupper()
    if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "range":
        return all(_constant(one) for one in node.args)
    return False


def _loops(block: ast.AsyncWith) -> list[tuple[ast.AST, str]]:
    """Each loop that awaits, and each `executemany`, in a write block, with what it walks."""
    found: list[tuple[ast.AST, str]] = []
    for node in ast.walk(block):
        if isinstance(node, ast.For | ast.AsyncFor):
            awaits = any(isinstance(one, ast.Await) for one in ast.walk(node))
            if awaits and not _constant(node.iter):
                found.append((node, ast.unparse(node.iter)))
        elif isinstance(node, ast.ListComp | ast.SetComp | ast.DictComp | ast.GeneratorExp):
            # A comprehension is a loop too; an await in its first iterable runs once, not per row.
            first, *rest = node.generators
            each: list[ast.AST] = [*first.ifs, *rest]
            each += [node.key, node.value] if isinstance(node, ast.DictComp) else [node.elt]
            awaits = any(isinstance(one, ast.Await) for part in each for one in ast.walk(part))
            if awaits and not _constant(first.iter):
                found.append((node, ast.unparse(first.iter)))
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "executemany"
            and len(node.args) > 1
            and not _constant(node.args[1])
        ):
            found.append((node, "executemany " + ast.unparse(node.args[1])))
    return found


def _own(function: ast.AST) -> list[ast.AST]:
    """The nodes of a function that are not inside a function defined within it."""
    own: list[ast.AST] = []
    waiting = list(ast.iter_child_nodes(function))
    while waiting:
        node = waiting.pop()
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda):
            continue
        own.append(node)
        waiting.extend(ast.iter_child_nodes(node))
    return own


def loops_in_one_write(source: Path) -> dict[str, int]:
    """Every loop over a collection inside one write, keyed as `BOUNDED` is, with its line."""
    found: dict[str, int] = {}
    for path in sorted(source.rglob("*.py")):
        if "tests" in path.parts or "testing" in path.parts:
            continue
        where = path.relative_to(source).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for function in ast.walk(tree):
            if not isinstance(function, ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            for block in _own(function):
                if not (isinstance(block, ast.AsyncWith) and any(map(_is_write, block.items))):
                    continue
                for node, walks in _loops(block):
                    key = f"{where}::{function.name}::{walks}"
                    found.setdefault(key, getattr(node, "lineno", 0))
    return found


def test_every_loop_in_one_write_is_bounded() -> None:
    unbounded = sorted(
        f"{key} (line {line})"
        for key, line in loops_in_one_write(SOURCE).items()
        if key not in BOUNDED and key not in OWED
    )
    assert not unbounded, (
        "a loop inside one write must be paced (`PagePacer`, a write per page) or listed in"
        " BOUNDED with what keeps it small:\n" + "\n".join(unbounded)
    )


def test_every_bounded_entry_still_names_a_loop() -> None:
    """An entry whose loop has gone, or been paced, comes out, so the table holds only real ones."""
    found = loops_in_one_write(SOURCE)
    assert sorted((set(BOUNDED) | set(OWED)) - set(found)) == []
    assert not set(BOUNDED) & set(OWED)


def test_a_fresh_loop_over_a_selection_is_caught(tmp_path: Path) -> None:
    module = tmp_path / "slices" / "fresh" / "service.py"
    module.parent.mkdir(parents=True)
    module.write_text(
        "async def add(db, asset_ids):\n"
        "    async with db.write() as connection:\n"
        "        for asset_id in asset_ids:\n"
        "            await connection.execute('X', (asset_id,))\n"
        "        await connection.executemany('Y', [(one,) for one in asset_ids])\n"
        "        for word in ('a', 'b'):\n"
        "            await connection.execute(word)\n"
        "        kept = [one for one in wanted if await connection.execute('Z', (one,))]\n"
        "        rows = [row for row in await connection.execute_fetchall('W')]\n",
        encoding="utf-8",
    )
    assert sorted(loops_in_one_write(tmp_path)) == [
        "slices/fresh/service.py::add::asset_ids",
        "slices/fresh/service.py::add::executemany [(one,) for one in asset_ids]",
        "slices/fresh/service.py::add::wanted",
    ]
