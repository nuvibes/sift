import { positionIn, readBlock, type GridItem, type RowSource } from '$lib/grid/grid.svelte';
import { RANDOM } from '$lib/grid/sort-state.svelte';
import type { Continues, RunOrder } from '$lib/player/asset-view';

type Question = Record<string, string | readonly string[]>;

function fileOfRow(item: GridItem): string {
	return item.asset_id ?? item.id;
}

export function asNeighbour(item: GridItem): { id: string; runs: boolean } {
	return {
		id: fileOfRow(item),
		runs: item.media_type === 'video' || item.media_type === 'gif'
	};
}

function inShuffle(query: Question, seed: number): Question {
	const { pinned_first: _pinned, ...rest } = query;
	return { ...rest, sort: RANDOM, seed: String(seed) };
}

interface WallRunOf {
	source: RowSource;
	query: Question;
	from: number;
	total: number;
	shuffles: boolean;
}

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
				return [];
			}
		}
	};
}
