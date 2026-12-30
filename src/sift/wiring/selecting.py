# SPDX-License-Identifier: AGPL-3.0-or-later
"""Selections of everything a wall matches, and what may be done to a whole one."""

from __future__ import annotations

from fastapi import FastAPI

from sift.kernel import selections, wiring
from sift.kernel.jobs import JobQueue
from sift.kernel.wiring import provide
from sift.slices import (
    browse,
    collections,
    organize,
    people,
    photo_sets,
    sharing,
    songs,
    tags_ratings,
    vault,
)
from sift.wiring.built import Storage


def build_selections(app: FastAPI, store: Storage, queue: JobQueue) -> None:
    """The kept selections, listed by the wall they are made on, and each feature's own actions
    over a whole one. After the filter engine, which reads what a wall was asked."""
    kept = selections.Selections(store.database, store.access, queue)
    kept.listed_by(
        browse.lister(
            wiring.part_of_app(app, browse.SERVICE), wiring.part_of_app(app, wiring.FILTER_ENGINE)
        )
    )
    provide(app, selections.SELECTIONS, kept)
    # A Move of a whole selection is the task every pressed Move already has.
    wiring.part_of_app(app, organize.MOVER).selections = kept
    actions = selections.Actions(store.database, store.access, queue, kept)
    provide(app, selections.ACTIONS, actions)
    reindexer = wiring.part_of_app(app, wiring.REINDEXER)
    tags_ratings.register_actions(
        actions,
        service=wiring.part_of_app(app, tags_ratings.SERVICE),
        user_state=store.user_state,
        reindexer=reindexer,
    )
    collections.register_actions(
        actions,
        service=wiring.part_of_app(app, collections.SERVICE),
        access=store.access,
        reindexer=reindexer,
    )
    photo_sets.register_actions(
        actions, service=wiring.part_of_app(app, photo_sets.SERVICE), access=store.access
    )
    songs.register_actions(
        actions,
        service=wiring.part_of_app(app, songs.SERVICE),
        access=store.access,
        reindexer=reindexer,
    )
    people.register_actions(
        actions,
        service=wiring.part_of_app(app, people.SERVICE),
        off_files=wiring.part_of_app(app, people.OFF_FILES),
        off_sites=wiring.part_of_app(app, people.OFF_SITES),
        access=store.access,
        reindexer=reindexer,
    )
    vault.register_actions(actions, access=store.access)
    sharing.register_actions(actions, service=wiring.part_of_app(app, sharing.SERVICE))
    selections.register_handlers(selections=kept, actions=actions)
