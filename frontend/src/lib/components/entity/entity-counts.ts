import { DEFAULT_RAIL_ORDER } from '$lib/components/shell/nav';
import { counted, picturesSaid, withSize } from '$lib/entity/entity-counts';
import { nounFor, tabsFor, type EntityKind, type RelatedKind } from '$lib/entity/related.svelte';

const RAIL_ITEM_OF: Record<string, string> = {
	files: 'browse',
	people: 'people',
	sites: 'sites',
	sites_within: 'sites',
	tags_within: 'tags',
	collections: 'collections',
	photo_sets: 'photo-sets',
	loops: 'loops',
	tags: 'tags',
	songs: 'songs'
};

function railRank(cellId: string): number {
	const at = DEFAULT_RAIL_ORDER.indexOf(RAIL_ITEM_OF[cellId] ?? cellId);
	return at === -1 ? Number.MAX_SAFE_INTEGER : at;
}

export type CountCell = ReturnType<typeof tabsFor>[number];

type CardCounts = NonNullable<Parameters<typeof tabsFor>[3]>;

export function cardCells(
	kind: EntityKind,
	id: string,
	href: string,
	counts: CardCounts
): CountCell[] {
	return tabsFor(kind, id, href, counts)
		.filter(
			(cell) =>
				cell.id !== 'files' && !(kind === 'person' && cell.id === 'people') && (cell.count ?? 0) > 0
		)
		.sort((a, b) => railRank(a.id) - railRank(b.id));
}

export function cellSaid(cell: CountCell): string | null {
	const count = cell.count;
	if (count === undefined || count === null) return null;
	if (cell.id === 'files' && cell.label === 'Pictures') {
		return withSize(picturesSaid(count), count, cell.size);
	}
	if (cell.id === 'people' && cell.label === 'Seen with') {
		return `Seen with ${counted(count)} ${count === 1 ? 'Person' : 'People'}`;
	}
	const noun = nounFor(cell.id as RelatedKind);
	return withSize(`${counted(count)} ${count === 1 ? noun.one : noun.many}`, count, cell.size);
}

export function cellFigure(cell: CountCell): string | null {
	const count = cell.count;
	if (count === undefined || count === null) return null;
	return withSize(counted(count), count, cell.size);
}

export interface MeasuredCell {
	id: string;
	width: number;
}

export interface FittedCells {
	shown: string[];
	folded: string[];
}

export function fitCells(
	cells: readonly MeasuredCell[],
	room: number,
	gap: number,
	plus: number
): FittedCells {
	const along = (some: readonly MeasuredCell[]): number =>
		some.reduce((sum, one) => sum + one.width, 0) + gap * Math.max(0, some.length - 1);
	const fits = (width: number): boolean => width <= room + 0.5;

	if (fits(along(cells))) return { shown: cells.map((one) => one.id), folded: [] };

	let keep = cells.length - 1;
	while (keep > 0 && !fits(along(cells.slice(0, keep)) + gap + plus)) keep -= 1;
	return {
		shown: cells.slice(0, keep).map((one) => one.id),
		folded: cells.slice(keep).map((one) => one.id)
	};
}
