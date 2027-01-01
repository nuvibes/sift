# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Final

from sift.kernel.access import (
    MATCHES_NOTHING,
    MAX_PAGE_SIZE,
    AllOf,
    AnyOf,
    AssetFilter,
    ConstraintError,
    Not,
    Repository,
    Viewer,
    Where,
    fts_contains,
    fts_match,
)
from sift.kernel.access import (
    Node as Constraint,
)
from sift.kernel.access.media_filters import Field
from sift.kernel.content.user_state import resume_minimum_ms
from sift.kernel.ids import is_id
from sift.kernel.seams import SemanticSeam, SettingsSeam
from sift.kernel.wire import PastThe
from sift.slices.search.filter_facets import (
    CANDIDATE_CEILING,
    CANDIDATE_STEP,
    CANDIDATES,
    _cut_down,
    _folded,
    _ids_among,
    left_out_products,
    problems_in,
    scalar,
)
from sift.slices.search.filter_fields import (
    _DIMENSION,
    _PRESENCE,
    ENTITY_FIELDS,
    MAX_TERMS,
    Group,
    Negated,
    Node,
    Op,
    Presence,
    Problem,
    Query,
    Term,
)
from sift.slices.search.filter_parse import over_budget, parse, past_the_most

if TYPE_CHECKING:
    from sift.kernel.access.repository.read_files import WordMatches


@dataclass(frozen=True, slots=True)
class Narrowed:
    asset_filter: AssetFilter
    complete: bool = True
    problems: tuple[Problem, ...] = ()
    left_out: tuple[str, ...] = ()


def _with_neighbours(
    described: AssetFilter,
    typed: str,
    neighbours: tuple[tuple[str, float], ...],
    held: tuple[Where, ...] = (),
) -> AssetFilter:
    named = Where("assets", tuple(asset_id for asset_id, _ in neighbours))
    words = AnyOf((named, AllOf(_text(typed) + held)))
    return replace(described, where=AllOf((described.where, words)), neighbours=neighbours)


class FilterCompiler:
    most_filters: Final = MAX_TERMS

    def __init__(
        self,
        access: Repository,
        *,
        semantic: SemanticSeam | None = None,
        settings: SettingsSeam | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._access = access
        self._settings = settings
        self._semantic = semantic
        self._clock = clock

    async def constrain(
        self, viewer: Viewer, raw: Mapping[str, str], *, match_text: bool = True
    ) -> AssetFilter:
        return await self.compile_query(viewer, parse(raw), match_text=match_text)

    async def narrow(
        self, viewer: Viewer, raw: Mapping[str, str], *, by_meaning: bool, need: int
    ) -> Narrowed:
        parsed = parse(raw)
        problems = self._problems(parsed)
        if over_budget(parsed):
            return Narrowed(MATCHES_NOTHING, problems=problems)
        left_out = left_out_products(parsed)
        if not by_meaning:
            narrowed = await self._by_file(viewer, parsed, need=need)
        else:
            narrowed = await self._by_meaning(viewer, raw, need=need)
        return replace(narrowed, problems=problems, left_out=left_out)

    def problems(self, raw: Mapping[str, str]) -> tuple[Problem, ...]:
        return self._problems(parse(raw))

    def past_the_most(self, raw: Mapping[str, str]) -> tuple[PastThe, int] | None:
        return past_the_most(parse(raw))

    def _problems(self, parsed: Query) -> tuple[Problem, ...]:
        return tuple(problems_in(parsed, now=int(self._clock())))

    async def _widen(
        self,
        viewer: Viewer,
        ask: Callable[[int], Awaitable[tuple[AssetFilter, int] | None]],
        *,
        need: int,
    ) -> Narrowed | None:
        asked = CANDIDATES
        words: list[WordMatches | None] = []
        while True:
            answer = await ask(asked)
            if answer is None:
                return None
            narrowed, offered = answer
            if offered < asked:
                return Narrowed(narrowed)
            if not words:
                words.append(await self._access.word_matches(viewer, narrowed))
            reached = await self._access.reaches(
                viewer, narrowed, at_most=max(need, offered), words=words[0]
            )
            if reached >= need and not _cut_down(reached, offered):
                return Narrowed(narrowed)
            if asked >= CANDIDATE_CEILING:
                return Narrowed(narrowed, complete=reached >= need)
            asked = min(asked * CANDIDATE_STEP, CANDIDATE_CEILING)

    async def _by_file(self, viewer: Viewer, query: Query, *, need: int) -> Narrowed:
        if not any(isinstance(leaf, Term) and leaf.field is Field.LIKE for leaf in query.leaves()):
            return Narrowed(await self.compile_query(viewer, query))

        async def ask(reach: int) -> tuple[AssetFilter, int]:
            alike = await self._lookalikes(viewer, query, reach=reach)
            compiled = await self.compile_query(viewer, query, alike=alike)
            return compiled, max((len(pairs) for pairs in alike.values()), default=0)

        widened = await self._widen(viewer, ask, need=need)
        return widened or Narrowed(await self.compile_query(viewer, query))

    async def _by_meaning(self, viewer: Viewer, raw: Mapping[str, str], *, need: int) -> Narrowed:
        plain = await self.constrain(viewer, raw)
        semantic = self._semantic
        words = plain.text
        if semantic is None or not words:
            return await self._by_file(viewer, parse(raw), need=need)

        described = await self.constrain(viewer, raw, match_text=False)
        held = await self._access.not_found_by(viewer, words)

        async def ask(reach: int) -> tuple[AssetFilter, int] | None:
            neighbours = await semantic.neighbours(words, limit=reach, asker=viewer)
            if neighbours is None:
                return None
            return _with_neighbours(described, words, neighbours, held), len(neighbours)

        widened = await self._widen(viewer, ask, need=need)
        return Narrowed(plain) if widened is None else widened

    async def compile_query(
        self,
        viewer: Viewer,
        query: Query,
        *,
        match_text: bool = True,
        alike: Mapping[str, tuple[tuple[str, float], ...]] | None = None,
    ) -> AssetFilter:
        if over_budget(query):
            return MATCHES_NOTHING

        found = await self._lookup(viewer, query)
        if alike is None:
            alike = await self._lookalikes(viewer, query, reach=CANDIDATES)
        found[Field.LIKE] = {
            value: tuple(asset_id for asset_id, _ in pairs) for value, pairs in alike.items()
        }
        folders: list[tuple[str, ...]] = []
        where = self._build(
            query.where, found, folders, now=int(self._clock()), admin=viewer.is_admin
        )
        where = _and(where, tuple(filing.where for filing in query.filings))
        if query.screen_media:
            where = _and(where, (Where("media_type", query.screen_media),))

        typed: tuple[Constraint, ...] = ()
        if match_text and query.text is not None:
            typed = _text(query.text) + await self._access.not_found_by(viewer, query.text)

        try:
            return AssetFilter(
                where=_and(where, typed),
                text=query.text,
                folder_scope=tuple(folders),
                folder_depth=query.folder_depth,
                resume_min_ms=await self._resume_minimum(viewer),
                neighbours=_closest(alike),
            )
        except ConstraintError:
            return MATCHES_NOTHING

    async def _resume_minimum(self, viewer: Viewer) -> int | None:
        if self._settings is None:
            return None
        return await resume_minimum_ms(self._settings.get_user, viewer.id)

    async def _lookalikes(
        self, viewer: Viewer, query: Query, *, reach: int
    ) -> dict[str, tuple[tuple[str, float], ...]]:
        wanted = sorted(
            {
                leaf.value
                for leaf in query.leaves()
                if isinstance(leaf, Term) and leaf.field is Field.LIKE and leaf.value.strip()
            }
        )
        found: dict[str, tuple[tuple[str, float], ...]] = {}
        for value in wanted:
            subject = value.strip()
            if (
                self._semantic is None
                or not is_id(subject)
                or not await self._access.can_view(viewer, subject)
            ):
                found[value] = ()
                continue
            found[value] = tuple(
                await self._semantic.lookalikes(subject, limit=reach, asker=viewer)
            )
        return found

    async def _lookup(
        self, viewer: Viewer, query: Query
    ) -> dict[Field, dict[str, tuple[str, ...]]]:
        wanted: dict[Field, set[str]] = {}
        for leaf in query.leaves():
            if isinstance(leaf, Term) and leaf.field in ENTITY_FIELDS and leaf.value.strip():
                wanted.setdefault(leaf.field, set()).add(leaf.value)

        return {
            field_name: await self.resolve(viewer, field_name, sorted(values))
            for field_name, values in wanted.items()
        }

    async def resolve(
        self, viewer: Viewer, field_name: Field, values: list[str]
    ) -> dict[str, tuple[str, ...]]:
        if field_name is Field.TAGS:
            return await self._tags(viewer, values)
        if field_name is Field.PEOPLE:
            return await self._people(viewer, values)
        if field_name is Field.SITES:
            return await self._sites(viewer, values)
        if field_name is Field.COLLECTIONS:
            return await self._collections(viewer, values)
        if field_name is Field.PHOTO_SETS:
            return await self._photo_sets(viewer, values)
        if field_name is Field.SONGS:
            return await self._songs(viewer, values)
        return await self._folders(viewer, values)

    async def kept(self, viewer: Viewer, typed: Sequence[str]) -> list[str]:
        from sift.slices.search.stored import typed_as_kept

        return await typed_as_kept(self, viewer, typed)

    async def shown(self, viewer: Viewer, typed: Sequence[str]) -> list[str]:
        from sift.slices.search.stored import typed_as_shown

        return await typed_as_shown(self, viewer, typed)

    async def names_of(self, viewer: Viewer, field_name: Field, ids: list[str]) -> dict[str, str]:
        wanted = _ids_among(ids)
        if not wanted:
            return {}
        if field_name is Field.TAGS:
            return {
                key: one.name
                for key, one in (await self._access.visible_tags(viewer, wanted)).items()
            }
        if field_name is Field.PEOPLE:
            return {
                key: one.name
                for key, one in (await self._access.visible_people(viewer, wanted)).items()
            }
        if field_name is Field.SITES:
            return {
                key: one.name
                for key, one in (await self._access.visible_sites(viewer, wanted)).items()
            }
        if field_name is Field.COLLECTIONS:
            return {
                one.id: one.name
                for one in await self._access.visible_collections(viewer)
                if one.id in wanted
            }
        if field_name is Field.PHOTO_SETS:
            return await self._photo_set_names(viewer, wanted)
        if field_name is Field.SONGS:
            return await self._song_names(viewer, wanted)
        return {
            key: one.name
            for key, one in (await self._access.visible_folders_of(viewer, wanted)).items()
        }

    async def _photo_set_names(self, viewer: Viewer, wanted: list[str]) -> dict[str, str]:
        named: dict[str, str] = {}
        for key in wanted:
            found = await self._access.visible_photo_set(viewer, key)
            if found is not None:
                named[key] = found.name
        return named

    async def _song_names(self, viewer: Viewer, wanted: list[str]) -> dict[str, str]:
        sung: dict[str, str] = {}
        for key in wanted:
            song = await self._access.visible_song(viewer, key)
            if song is not None:
                sung[key] = song.name
        return sung

    async def _tags(self, viewer: Viewer, values: list[str]) -> dict[str, tuple[str, ...]]:
        by_id = await self._access.visible_tags(viewer, _ids_among(values))
        found: dict[str, tuple[str, ...]] = {}
        for value in values:
            if value.strip() in by_id:
                found[value] = (value.strip(),)
                continue
            wanted = _folded(value)
            rows = await self._access.suggest_tags(viewer, value)
            found[value] = tuple(tag.id for tag in rows if _folded(tag.name) == wanted)
        return found

    async def _people(self, viewer: Viewer, values: list[str]) -> dict[str, tuple[str, ...]]:
        by_id = await self._access.visible_people(viewer, _ids_among(values))
        found: dict[str, tuple[str, ...]] = {}
        for value in values:
            if value.strip() in by_id:
                found[value] = (value.strip(),)
                continue
            match = await self._access.resolve_alias_targets(viewer, value)
            found[value] = match.person_ids
        return found

    async def _sites(self, viewer: Viewer, values: list[str]) -> dict[str, tuple[str, ...]]:
        by_id = await self._access.visible_sites(viewer, _ids_among(values))
        found: dict[str, tuple[str, ...]] = {}
        for value in values:
            if value.strip() in by_id:
                found[value] = (value.strip(),)
                continue
            wanted = _folded(value)
            rows = await self._access.suggest_sites(viewer, value)
            found[value] = tuple(row.id for row in rows if _folded(row.name) == wanted)
        return found

    async def _collections(self, viewer: Viewer, values: list[str]) -> dict[str, tuple[str, ...]]:
        visible = await self._access.visible_collections(viewer)
        by_name: dict[str, list[str]] = {}
        known: set[str] = set()
        for collection in visible:
            by_name.setdefault(_folded(collection.name), []).append(collection.id)
            known.add(collection.id)
        return {
            value: (value.strip(),)
            if value.strip() in known
            else tuple(by_name.get(_folded(value), ()))
            for value in values
        }

    async def _photo_sets(self, viewer: Viewer, values: list[str]) -> dict[str, tuple[str, ...]]:
        found: dict[str, tuple[str, ...]] = {}
        for value in values:
            exact = await self._access.visible_photo_set(viewer, value)
            if exact is not None:
                found[value] = (exact.id,)
                continue
            page = await self._access.list_photo_sets(viewer, value, limit=MAX_PAGE_SIZE)
            wanted = _folded(value)
            found[value] = tuple(one.id for one in page.items if _folded(one.name) == wanted)
        return found

    async def _songs(self, viewer: Viewer, values: list[str]) -> dict[str, tuple[str, ...]]:
        found: dict[str, tuple[str, ...]] = {}
        for value in values:
            exact = await self._access.visible_song(viewer, value.strip())
            if exact is not None:
                found[value] = (exact.id,)
                continue
            page = await self._access.list_songs(viewer, value, limit=MAX_PAGE_SIZE)
            wanted = _folded(value)
            found[value] = tuple(one.id for one in page.items if _folded(one.name) == wanted)
        return found

    async def _folders(self, viewer: Viewer, values: list[str]) -> dict[str, tuple[str, ...]]:
        visible = await self._access.visible_folders(viewer)
        by_key: dict[str, list[str]] = {}
        known: set[str] = set()
        for folder in visible:
            if viewer.is_admin:
                by_key.setdefault(_folded(folder.rel_path), []).append(folder.id)
            by_key.setdefault(_folded(folder.name), []).append(folder.id)
            known.add(folder.id)
        found: dict[str, tuple[str, ...]] = {}
        for value in values:
            wanted = value.strip()
            if wanted in known:
                found[value] = (wanted,)
                continue
            found[value] = tuple(by_key.get(_folded(wanted).strip("/"), ()))
        return found

    def _build(
        self,
        node: Node,
        found: dict[Field, dict[str, tuple[str, ...]]],
        folders: list[tuple[str, ...]],
        *,
        now: int,
        admin: bool,
    ) -> Constraint:
        if isinstance(node, Group):
            parts = tuple(
                self._build(part, found, folders, now=now, admin=admin) for part in node.parts
            )
            if node.op is Op.ALL:
                return AllOf(_listed(parts, Not))
            return AnyOf(_listed(parts, Where))
        if isinstance(node, Negated):
            return Not(self._build(node.part, found, folders, now=now, admin=admin))
        if isinstance(node, Presence):
            asked = Where(_PRESENCE[node.field])
            return asked if node.present else Not(asked)

        if not node.value.strip():
            return AnyOf()
        if node.field in (Field.SHARING, Field.UNNAMED_FACE) and not admin:
            return AnyOf()
        if node.field is Field.LIKE:
            return Where("assets", found.get(Field.LIKE, {}).get(node.value, ()))
        if node.field not in ENTITY_FIELDS:
            return scalar(node, now=now)

        ids = found[node.field][node.value]
        if node.field is Field.IN:
            folders.append(ids)
            return Where("folder", (len(folders) - 1,))
        return Where(_DIMENSION[node.field], ids)


_LISTS = frozenset(_DIMENSION.values())


def _listed(parts: tuple[Constraint, ...], of: type[Not] | type[Where]) -> tuple[Constraint, ...]:
    kept: dict[object, Constraint] = {}
    names: dict[str, tuple[object, ...]] = {}
    for at, part in enumerate(parts):
        one = part.part if isinstance(part, Not) else part
        if not isinstance(part, of) or not isinstance(one, Where) or one.key not in _LISTS:
            kept[at] = part
            continue
        names[one.key] = names.get(one.key, ()) + one.values
        listed = Where(one.key, names[one.key])
        kept[one.key] = Not(listed) if of is Not else listed
    return tuple(kept.values())


def _closest(
    alike: Mapping[str, tuple[tuple[str, float], ...]],
) -> tuple[tuple[str, float], ...]:
    best: dict[str, float] = {}
    for pairs in alike.values():
        for asset_id, apart in pairs:
            if asset_id not in best or apart < best[asset_id]:
                best[asset_id] = apart
    return tuple(sorted(best.items(), key=lambda pair: (pair[1], pair[0])))


def _text(text: str) -> tuple[Constraint, ...]:
    conditions: list[Constraint] = []
    if fts_match(text) is not None:
        conditions.append(Where("text_match"))
    if fts_contains(text) is not None:
        conditions.append(Where("text_contains"))
    return tuple(conditions)


def _and(where: Constraint, text: tuple[Constraint, ...]) -> Constraint:
    if not text:
        return where
    if isinstance(where, AllOf):
        return AllOf(where.parts + text)
    return AllOf((where, *text))
