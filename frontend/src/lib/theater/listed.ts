/* Files or Loops handed to the Theater in order (Open in Theater): how a wall deals them to its
 * cells, and how a cell reads them, each asked of the server so it stays within what the account
 * sees. */

import type { MediaKind } from './cell.svelte';
import { keptPlays, type Handed, type Plays } from './plays';

/** The most a selection holds (`MOST_SELECTED`), and so the most a wall is handed. */
export const MOST_HANDED = 1000;

/* Asked at once per page: enough to stay ahead of a cell, few enough to leave the browser room. */
const LISTED_PAGE = 12;

/** Cell `at` of `cells` takes what is at `at`, `at + cells`, and so on, in order. */
export function dealt<T>(handed: readonly T[], at: number, cells: number): T[] {
	const mine: T[] = [];
	for (let next = at; next < Math.min(handed.length, MOST_HANDED); next += cells)
		mine.push(handed[next]);
	return mine;
}

/** Whether a file plays in a cell set to this kind: Video and GIF leaves pictures out. */
export function playsAs(kind: MediaKind, mediaType: string): boolean {
	return kind === 'all' || mediaType === 'video' || mediaType === 'gif';
}

/**
 * One page of a handed list from `from`: what this account may see (`keptPlays` obeys Hidden and
 * the account's scope) that the cell's kind plays, and how many were read.
 */
export async function listedPage(
	handed: readonly Handed[],
	from: number,
	kind: MediaKind
): Promise<{ items: Plays[]; read: number }> {
	const asked = handed.slice(from, from + LISTED_PAGE);
	const found = await Promise.all(asked.map((one) => keptPlays(one)));
	const items = found.filter(
		(one): one is Plays => one !== null && playsAs(kind, one.file.media_type)
	);
	return { items, read: asked.length };
}
