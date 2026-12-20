/* Files handed to the Theater in order (Open in Theater): how a wall deals them to its cells, and
 * how a cell reads them, each file asked of the server so it stays within what the account sees. */

import type { MediaKind, Playable } from './cell.svelte';
import { keptFile } from './kept';

/** The most a selection holds (`MOST_SELECTED`), and so the most a wall is handed. */
export const MOST_HANDED = 1000;

/* Asked at once per page: enough to stay ahead of a cell, few enough to leave the browser room. */
const LISTED_PAGE = 12;

/** Cell `at` of `cells` takes the files at `at`, `at + cells`, and so on, in their order. */
export function dealt(ids: readonly string[], at: number, cells: number): string[] {
	const mine: string[] = [];
	for (let next = at; next < Math.min(ids.length, MOST_HANDED); next += cells) mine.push(ids[next]);
	return mine;
}

/** Whether a file plays in a cell set to this kind: Video and GIF leaves pictures out. */
export function playsAs(kind: MediaKind, mediaType: string): boolean {
	return kind === 'all' || mediaType === 'video' || mediaType === 'gif';
}

/**
 * One page of a handed list from `from`: the files this account may see (`keptFile` obeys Hidden
 * and the account's scope) that the cell's kind plays, and how many ids were read.
 */
export async function listedPage(
	ids: readonly string[],
	from: number,
	kind: MediaKind
): Promise<{ items: Playable[]; read: number }> {
	const asked = ids.slice(from, from + LISTED_PAGE);
	const found = await Promise.all(asked.map((id) => keptFile(id)));
	const items = found.filter(
		(file): file is Playable => file !== null && playsAs(kind, file.media_type)
	);
	return { items, read: asked.length };
}
