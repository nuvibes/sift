import { api } from '$lib/api/client';
import {
	historyOfCollection,
	historyOfPerson,
	historyOfPhotoSet,
	historyOfSite,
	historyOfSong,
	historyOfTag,
	type HistoryAsk,
	type HistoryPage
} from '$lib/api/history';
import { fieldOf } from '$lib/components/shell/facet-labels';
import { LOOP_WORDS, WallWords, WORDS, wordsIn } from '$lib/components/shell/wall-words';
import { ARTIST_ORDER, ENTITY_OPINION_SORTS, UNIVERSAL_SORTS } from '$lib/grid/sort-state.svelte';
import { WallSort } from '$lib/grid/wall-sort.svelte';
import { page } from '$app/state';
import type { IconName } from '$lib/design/icons';
import type { Pinnable } from '$lib/library/pinning.svelte';
import type { components } from '$lib/api/schema';

export type EntityKind = 'person' | 'tag' | 'site' | 'collection' | 'photo_set' | 'song';

export type RelatedKind =
	| 'files'
	| 'photo_sets'
	| 'loops'
	| 'tags'
	| 'tags_within'
	| 'people'
	| 'sites'
	| 'sites_within'
	| 'collections'
	| 'songs';

type TabKind = RelatedKind | 'history';

type CountKind = TabKind | 'disagreements' | 'files_bytes';

interface RowNoun {
	one: string;
	many: string;
}

type EntityWall =
	'/photo-sets' | '/loops' | '/tags' | '/people' | '/sites' | '/collections' | '/songs';

interface RelatedSpec {
	label: string;
	icon: IconName;
	path?: EntityWall;
	noun: RowNoun;
	carries: boolean;
}

const SPECS: Record<RelatedKind, RelatedSpec> = {
	files: { label: 'Files', icon: 'article', noun: { one: 'file', many: 'files' }, carries: false },
	photo_sets: {
		label: 'Photo Sets',
		icon: 'photo_library',
		path: '/photo-sets',
		noun: { one: 'Photo Set', many: 'Photo Sets' },
		carries: true
	},
	loops: {
		label: 'Loops',
		icon: 'all_inclusive',
		path: '/loops',
		noun: { one: 'loop', many: 'loops' },
		carries: false
	},
	tags: {
		label: 'Tags',
		icon: 'shoppingmode',
		path: '/tags',
		noun: { one: 'Tag', many: 'Tags' },
		carries: true
	},
	tags_within: {
		label: 'Tags',
		icon: 'shoppingmode',
		path: '/tags',
		noun: { one: 'Tag', many: 'Tags' },
		carries: false
	},
	people: {
		label: 'People',
		icon: 'person',
		path: '/people',
		noun: { one: 'Person', many: 'People' },
		carries: true
	},
	sites: {
		label: 'Sites',
		icon: 'public',
		path: '/sites',
		noun: { one: 'Site', many: 'Sites' },
		carries: true
	},
	sites_within: {
		label: 'Sites',
		icon: 'public',
		path: '/sites',
		noun: { one: 'Site', many: 'Sites' },
		carries: false
	},
	collections: {
		label: 'Collections',
		icon: 'box',
		path: '/collections',
		noun: { one: 'Collection', many: 'Collections' },
		carries: false
	},
	songs: {
		label: 'Music',
		icon: 'music_note_2',
		path: '/songs',
		noun: { one: 'Song', many: 'Songs' },
		carries: true
	}
};

export function nounFor(kind: RelatedKind): RowNoun {
	return SPECS[kind].noun;
}

const TABS_FOR: Record<EntityKind, RelatedKind[]> = {
	person: ['files', 'photo_sets', 'loops', 'tags', 'sites', 'collections', 'songs', 'people'],
	tag: ['files', 'photo_sets', 'loops', 'tags_within', 'people', 'sites', 'collections', 'songs'],
	site: ['files', 'photo_sets', 'loops', 'sites_within', 'people', 'tags', 'collections', 'songs'],
	collection: ['files', 'loops', 'people', 'tags', 'sites', 'songs'],
	photo_set: ['files', 'people', 'tags', 'sites'],
	song: ['files', 'loops', 'people', 'tags', 'sites', 'collections']
};

export function pinnableOf(kind: RelatedKind): Pinnable | null {
	const path = SPECS[kind].path;
	return path ? (path.slice(1) as Pinnable) : null;
}

function labelFor(kind: RelatedKind, on: EntityKind): string {
	if (kind === 'people' && on === 'person') return 'Seen with';
	if (kind === 'files' && on === 'photo_set') return 'Pictures';
	return SPECS[kind].label;
}

function iconFor(kind: RelatedKind, on: EntityKind): IconName {
	if (kind === 'people' && on === 'person') return 'diversity_3';
	return SPECS[kind].icon;
}

const WALL_OF: Record<EntityKind, RelatedKind> = {
	person: 'people',
	tag: 'tags',
	site: 'sites',
	collection: 'collections',
	photo_set: 'photo_sets',
	song: 'songs'
};

const KIND_OF: Partial<Record<RelatedKind, EntityKind>> = {
	sites_within: 'site',
	tags_within: 'tag',
	...(Object.fromEntries(
		Object.entries(WALL_OF).map(([kind, wall]) => [wall, kind as EntityKind])
	) as Partial<Record<RelatedKind, EntityKind>>)
};

export function kindOf(showing: RelatedKind): EntityKind | null {
	return KIND_OF[showing] ?? null;
}

export function pageOf(on: EntityKind, id: string): string {
	const wall = SPECS[WALL_OF[on]].path;
	if (!wall) throw new Error(`${on} has no page of its own`);
	return `${wall}/${id}`;
}

export function iconOf(on: EntityKind): IconName {
	return SPECS[WALL_OF[on]].icon;
}

const NARROWS: Record<EntityKind, string> = {
	person: 'person',
	tag: 'tag',
	site: 'site',
	collection: 'collection',
	photo_set: 'photo_set',
	song: 'song'
};

export function narrowingFor(on: EntityKind, id: string, showing: RelatedKind): URLSearchParams {
	const params = new URLSearchParams();
	if (on === 'person' && showing === 'people') params.set('with_person', id);
	else if (on === 'site' && showing === 'sites_within') params.set('parent', id);
	else if (on === 'tag' && showing === 'tags_within') params.set('parent', id);
	else if (on === 'song' && showing === 'loops') params.set('songs', id);
	else params.set(NARROWS[on], id);
	return params;
}

export function relatedHref(
	on: EntityKind,
	showing: RelatedKind,
	rowId: string,
	named?: string
): string {
	const kind = kindOf(showing);
	if (!kind) throw new Error(`${showing} is drawn by the media grid and has no card to press`);
	const page = pageOf(kind, rowId);
	if (!SPECS[showing].carries || !named) return page;
	return `${page}?${new URLSearchParams({ [fieldOf(on)]: named })}`;
}

interface RelatedTab {
	id: RelatedKind;
	label: string;
	icon: IconName;
	href: string;
	count?: number;
	size?: number;
}

export function tabsFor(
	on: EntityKind,
	id: string,
	base: string,
	counts: Partial<Record<CountKind, number>> = {}
): RelatedTab[] {
	return TABS_FOR[on].map((kind) => ({
		id: kind,
		label: labelFor(kind, on),
		icon: iconFor(kind, on),
		href: kind === 'files' ? base : `${base}?show=${kind}`,
		count: counts[kind],
		...(kind === 'files' && counts.files_bytes !== undefined ? { size: counts.files_bytes } : {})
	}));
}

export function showing(on: EntityKind, raw: string | null): RelatedKind {
	const wanted = (raw ?? 'files') as RelatedKind;
	return TABS_FOR[on].includes(wanted) ? wanted : 'files';
}

export type RelatedRow = Pick<components['schemas']['PersonView'], 'id' | 'name'> &
	Partial<
		Pick<
			components['schemas']['PersonView'],
			| 'locked'
			| 'cover_asset_id'
			| 'cover_upload_id'
			| 'cover_track_id'
			| 'cover_at_ms'
			| 'cover_frame'
			| 'art'
			| 'asset_count'
			| 'favorite'
			| 'pinned'
			| 'rating'
			| 'vault'
			| 'shared'
			| 'restricted'
			| 'guests_off'
		> &
			Pick<components['schemas']['SiteView'], 'hidden' | 'shared_here' | 'restricted_here'> &
			Pick<components['schemas']['CollectionSummary'], 'item_count'> &
			Pick<components['schemas']['SiteView'], 'icon'> &
			Pick<components['schemas']['LoopSummary'], 'duration_ms' | 'asset_id' | 'start_ms'> &
			Pick<components['schemas']['SongSummary'], 'artists'>
	>;

interface RelatedPage {
	items: RelatedRow[];
	total: number;
}

export async function loadCounts(
	on: EntityKind,
	id: string
): Promise<Partial<Record<CountKind, number>>> {
	return (await readCounts(on, id)).numbers;
}

async function readCounts(
	on: EntityKind,
	id: string
): Promise<{ numbers: Partial<Record<CountKind, number>>; boxes: string[] }> {
	try {
		const answer = await api.get(`/related/${on}/${id}`);
		const named = answer.disagreement_boxes;
		return {
			numbers: Object.fromEntries(
				Object.entries(answer).filter(([, value]) => typeof value === 'number')
			) as Partial<Record<CountKind, number>>,
			boxes: Array.isArray(named) ? named.filter((one) => typeof one === 'string') : []
		};
	} catch {
		return { numbers: {}, boxes: [] };
	}
}

const THREADS: Record<EntityKind, (id: string, ask: HistoryAsk) => Promise<HistoryPage>> = {
	person: historyOfPerson,
	tag: historyOfTag,
	site: historyOfSite,
	collection: historyOfCollection,
	photo_set: historyOfPhotoSet,
	song: historyOfSong
};

async function readThread(on: EntityKind, id: string): Promise<number | undefined> {
	try {
		return (await THREADS[on](id, { limit: 1 })).total;
	} catch {
		return undefined;
	}
}

export class TabCounts {
	current = $state<Partial<Record<CountKind, number>>>({});
	boxes = $state<string[]>([]);
	answered = $state(false);

	#about = '';
	#on: EntityKind = 'person';
	#generation = 0;

	follow(on: EntityKind, id: string): void {
		if (!id || this.#about === id) return;
		this.#about = id;
		this.#on = on;
		this.current = {};
		this.boxes = [];
		this.answered = false;
		const mine = ++this.#generation;
		const counted = readCounts(on, id).then((found) => {
			if (mine !== this.#generation) return;
			const panelSaw = this.current.disagreements !== undefined;
			this.current = { ...found.numbers, ...this.current };
			if (!panelSaw) this.sawBoxes(found.boxes);
		});
		void Promise.all([counted, this.#thread(on, id, mine)]).then(() => {
			if (mine === this.#generation) this.answered = true;
		});
	}

	#thread(on: EntityKind, id: string, mine: number): Promise<void> {
		return readThread(on, id).then((lines) => {
			if (mine !== this.#generation || lines === undefined) return;
			this.saw('history', lines);
		});
	}

	async refresh(): Promise<void> {
		if (!this.#about) return;
		const mine = ++this.#generation;
		const counted = readCounts(this.#on, this.#about).then((found) => {
			if (mine !== this.#generation) return;
			this.current = { ...this.current, ...found.numbers };
			this.sawBoxes(found.boxes);
		});
		await Promise.all([counted, this.#thread(this.#on, this.#about, mine)]);
		if (mine === this.#generation) this.answered = true;
	}

	saw(kind: CountKind, total: number): void {
		if (this.current[kind] === total) return;
		if (kind === 'files') {
			const next = { ...this.current, files: total };
			delete next.files_bytes;
			this.current = next;
			return;
		}
		this.current = { ...this.current, [kind]: total };
	}

	sawDisagreements(total: number, named: readonly string[]): void {
		this.saw('disagreements', total);
		this.sawBoxes(named);
	}

	sawBoxes(named: readonly string[]): void {
		if (named.length === this.boxes.length && named.every((one, at) => one === this.boxes[at]))
			return;
		this.boxes = [...named];
	}
}

export const RELATED_PER_PAGE = 60;

export function ordersFor(showing: RelatedKind): readonly { value: string; label: string }[] {
	const shared = [...UNIVERSAL_SORTS, ...ENTITY_OPINION_SORTS];
	return showing === 'songs' ? [...shared, ARTIST_ORDER] : shared;
}

const TAB_DEFAULT_SORT = 'largest';

const tabSorts = new Map<string, WallSort>();

export function tabSort(showing: RelatedKind): WallSort {
	const wall = (SPECS[showing].path ?? `/${showing}`).slice(1);
	let held = tabSorts.get(wall);
	if (!held) {
		const known = ordersFor(showing).map((one) => one.value);
		held = new WallSort(`sift.related.${wall}.sort`, TAB_DEFAULT_SORT, known);
		tabSorts.set(wall, held);
	}
	return held;
}

export const NAME_WORDS = LOOP_WORDS;

export class TabWords {
	term = $state('');
	readonly #name: string;
	readonly #words: WallWords;
	asked = $derived.by(() => wordsIn(page.url, this.#name));

	constructor(name: string = WORDS) {
		this.#name = name;
		this.#words = new WallWords(name);
		$effect(() => {
			const arrived = this.asked;
			if (!this.#words.echoed(arrived)) this.term = arrived;
		});
	}

	write(typed: string): void {
		this.#words.write(page.url, typed);
	}
}

export async function loadRelated(
	on: EntityKind,
	id: string,
	showing: RelatedKind,
	{
		limit = 60,
		offset = 0,
		words = '',
		sort,
		narrowed = ''
	}: {
		limit?: number;
		offset?: number;
		words?: string;
		sort?: string;
		narrowed?: string;
	} = {}
): Promise<RelatedPage> {
	const path = SPECS[showing].path;
	if (!path || path === '/loops')
		throw new Error(`${showing} has no wall of its own, so the media grid loads it`);
	const query: Record<string, string | number | string[]> = { limit, offset };
	const picks = new URLSearchParams(narrowed);
	for (const key of new Set(picks.keys())) query[key] = picks.getAll(key);
	if (SPECS[showing].carries) query.count = 'narrowed';
	if (words) {
		query.prefix = words;
		query.anywhere = 'true';
	}
	if (sort) query.sort = sort;
	for (const [key, value] of narrowingFor(on, id, showing)) query[key] = value;
	const answer = await api.get(path, { query });
	return { items: answer.items ?? [], total: answer.total ?? 0 };
}
