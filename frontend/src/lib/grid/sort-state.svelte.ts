import { readStored, writeStored } from '$lib/shell/remembered.svelte';
import type { IconName } from '$lib/design/icons';
import type { SortChoice } from '$lib/components/shell/screen-bar.svelte';

const KEY = 'sift.grid.sort';

export const SORT_OPTIONS = [
	{ value: 'relevance', label: 'Closest match' },
	{ value: 'similarity', label: 'Similarity' },
	{ value: 'newest', label: 'Newest first' },
	{ value: 'oldest', label: 'Oldest first' },
	{ value: 'edited', label: 'Recently edited' },
	{ value: 'name_az', label: 'Name A-Z' },
	{ value: 'name_za', label: 'Name Z-A' },
	{ value: 'longest', label: 'Longest' },
	{ value: 'shortest', label: 'Shortest' },
	{ value: 'largest', label: 'Largest file' },
	{ value: 'smallest', label: 'Smallest file' },
	{ value: 'viewed', label: 'Recently viewed' },
	{ value: 'most_viewed', label: 'Most viewed' },
	{ value: 'o_count', label: 'Highest O count' },
	{ value: 'favorite', label: 'Favorites first' },
	{ value: 'rating', label: 'Highest rated' },
	{ value: 'favorited', label: 'Recently favorited' },
	{ value: 'favorited_oldest', label: 'Oldest favorited' },
	{ value: 'random', label: 'Random' }
] as const;

export const FAVORITED_ORDERS = ['favorited', 'favorited_oldest'] as const;
export const WALL_ONLY_ORDERS: ReadonlySet<string> = new Set(FAVORITED_ORDERS);

export const RANDOM = 'random';

export const RESHUFFLE = 'reshuffle';

export const RESHUFFLE_OPTION: SortChoice = {
	value: RESHUFFLE,
	label: 'Shuffle again',
	action: true
};

export const SHUFFLE_SEED_LIMIT = 2147483647;

export function mintSeed(): number {
	return Math.floor(Math.random() * SHUFFLE_SEED_LIMIT);
}

const SORT_ICONS: Record<string, IconName> = {
	relevance: 'search',
	similarity: 'image_search',
	newest: 'clock_arrow_up',
	oldest: 'clock_arrow_down',
	edited: 'edit',
	name_az: 'sort_by_alpha',
	name_za: 'sort_by_alpha',
	longest: 'hourglass_arrow_up',
	shortest: 'hourglass_arrow_down',
	largest: 'data_usage',
	smallest: 'data_usage',
	largest_total: 'data_usage',
	smallest_total: 'data_usage',
	longest_total: 'hourglass_arrow_up',
	shortest_total: 'hourglass_arrow_down',
	viewed: 'history',
	most_viewed: 'visibility',
	o_count: 'water_drop',
	favorited: 'clock_arrow_up',
	favorited_oldest: 'clock_arrow_down',

	random: 'shuffle',
	reshuffle: 'shuffle',
	favorite: 'favorite',
	rating: 'star_rate',
	site: 'public',
	artist: 'person'
};

export function sortIcon(value: string): IconName | undefined {
	return SORT_ICONS[value];
}

const UNIVERSAL_KEYS = [
	'newest',
	'oldest',
	'edited',
	'name_az',
	'name_za',
	'largest',
	'smallest'
] as const;

const COUNTED_INSTEAD: Record<string, string> = {
	largest: 'Most files',
	smallest: 'Fewest files'
};

function counted(key: string): { value: string; label: string } {
	const found = SORT_OPTIONS.find((option) => option.value === key);
	if (!found) throw new Error(`no sort option is spelled ${key}`);
	return { value: found.value, label: COUNTED_INSTEAD[found.value] ?? found.label };
}

const TOTAL_SORTS: readonly { value: string; label: string }[] = [
	{ value: 'largest_total', label: 'Largest in total' },
	{ value: 'smallest_total', label: 'Smallest in total' },
	{ value: 'longest_total', label: 'Longest in total' },
	{ value: 'shortest_total', label: 'Shortest in total' }
];

export const UNIVERSAL_SORTS: readonly { value: string; label: string }[] = [
	...UNIVERSAL_KEYS.map(counted),
	...TOTAL_SORTS
];

export const ENTITY_OPINION_SORTS: readonly { value: string; label: string }[] = [
	'favorite',
	'rating'
].map(counted);

export const SITE_ORDER = { value: 'site', label: 'Site A-Z' } as const;

export const ARTIST_ORDER = { value: 'artist', label: 'Artist A-Z' } as const;

const FOLDER_NAME_KEYS = ['name_az', 'name_za'] as const;
const FOLDER_KEYS = ['newest', 'oldest', ...FOLDER_NAME_KEYS, 'largest', 'smallest'] as const;

export function folderOrders(admin: boolean): { value: string; label: string }[] {
	return (admin ? FOLDER_KEYS : FOLDER_NAME_KEYS).map(counted);
}

export const FOLDERS_DEFAULT_SORT = 'name_az';

export const DEFAULT_SORT = 'newest';

export const RELEVANCE = 'relevance';

export const SIMILARITY = 'similarity';

export const RELEVANCE_BY_MEANING = SIMILARITY;

export type SimilarTo = 'words' | 'file' | null;

export const SIMILAR_TO_WORDS = 'to the words';
export const SIMILAR_TO_FILE = 'to the file';
export const SIMILARITY_NEEDS = 'needs a Smart Search or a file';

export const NOTE_FITS = 32;

export function similarityChoice(
	to: SimilarTo,
	label = 'Similarity'
): { value: string; label: string; note: string; disabled?: boolean } {
	if (to === 'words') return { value: SIMILARITY, label, note: SIMILAR_TO_WORDS };
	if (to === 'file') return { value: SIMILARITY, label, note: SIMILAR_TO_FILE };
	return { value: SIMILARITY, label, note: SIMILARITY_NEEDS, disabled: true };
}

const TERM = /\(*-?[a-z_]+:(?:"[^"]*"|\S+)|"[^"]*"|\S+/gi;
const FIELD_TERM = /^-?[a-z_]+:/i;
const JOINER = /^(?:OR|AND|NOT|-)$/;

export function similarToQuery(query: string): SimilarTo {
	const terms = (query.match(TERM) ?? []).map((term) => term.replace(/^[()]+|[()]+$/g, ''));
	if (terms.some((term) => term && !FIELD_TERM.test(term) && !JOINER.test(term))) return 'words';
	return terms.some((term) => /^like:\S/i.test(term)) ? 'file' : null;
}

const KNOWN: ReadonlySet<string> = new Set(SORT_OPTIONS.map((option) => option.value));

function remembered(): string {
	const stored = readStored(KEY);
	return stored && KNOWN.has(stored) ? stored : DEFAULT_SORT;
}

class SortState {
	value = $state(remembered());

	set(next: string): void {
		if (!KNOWN.has(next)) return;
		this.value = next;
		writeStored(KEY, next);
	}
}

export const gridSort = new SortState();
