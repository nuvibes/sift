/*
 * How a run opened from a wall reads past the page it was opened from. Built outside the wall's
 * component on purpose: the file view keeps the reader for as long as the run lasts, and a reader
 * made of closures inside the component would keep the whole of it, its elements included,
 * long after the wall has gone. This one holds the list's source, a copy of its question and two
 * numbers.
 */
import { positionIn, readBlock, type GridItem, type RowSource } from '$lib/grid/grid.svelte';
import { RANDOM } from '$lib/grid/sort-state.svelte';
import type { Continues, RunOrder } from '$lib/player/asset-view';

type Question = Record<string, string | readonly string[]>;

/** The FILE a row is about: the row itself, or on a wall of moments the video it was cut from. */
function fileOfRow(item: GridItem): string {
	return item.asset_id ?? item.id;
}

/** One row of a wall as one step of a run. */
export function asNeighbour(item: GridItem): { id: string; runs: boolean } {
	return {
		id: fileOfRow(item),
		runs: item.media_type === 'video' || item.media_type === 'gif'
	};
}

/** A list's question, arranged by one seeded shuffle instead of its own order, less the pin. */
function inShuffle(query: Question, seed: number): Question {
	const { pinned_first: _pinned, ...rest } = query;
	return { ...rest, sort: RANDOM, seed: String(seed) };
}

interface WallRunOf {
	source: RowSource;
	/** The wall's whole question, copied here, so the reader never reads the wall again. */
	query: Question;
	from: number;
	total: number;
	shuffles: boolean;
}

/** The reader the file view keeps; see the head of this file for why it lives here. */
export function wallRun({ source, query, from, total, shuffles }: WallRunOf): Continues {
	const asked: Question = { ...query };
	return {
		from,
		total,
		shuffles,
		locate: (id: string) => positionIn(source, asked, id),
		async fetch(offset: number, limit: number, by?: RunOrder) {
			const question = by === undefined ? asked : inShuffle(asked, by.seed);
			try {
				return (await readBlock(source, question, offset, limit)).map(asNeighbour);
			} catch {
				// Either way there is nothing more to play.
				return [];
			}
		}
	};
}
