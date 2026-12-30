/* Files or Loops handed to the Theater in order (Open in Theater): dealt to the cells, then read by
 * each, every one asked of the server. */

import type { MediaKind } from './cell.svelte';
import { isHanded, keptPlays, type Handed, type Plays } from './plays';

/** The most a selection holds (`MOST_SELECTED`), and so the most a wall is handed. */
export const MOST_HANDED = 1000;

/* Asked at once: enough to stay ahead of a cell, few enough to leave the browser room. */
const LISTED_PAGE = 12;

/** Cell `at` of `cells` takes what is at `at`, `at + cells`, and so on, in order. */
export function dealt<T>(handed: readonly T[], at: number, cells: number): T[] {
	const mine: T[] = [];
	for (let next = at; next < Math.min(handed.length, MOST_HANDED); next += cells)
		mine.push(handed[next]);
	return mine;
}

export function playsAs(kind: MediaKind, mediaType: string): boolean {
	return kind === 'all' || mediaType === 'video' || mediaType === 'gif';
}

/**
 * One page of a handed list from `from`: what this account may see (`keptPlays` obeys Hidden and
 * the account's scope), and how many were read. `kind` leaves nothing out until a person chooses one
 * for the cell (`Cell.playOnly`).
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

/** The list from the one after `now`, round to `now` itself; as it is where `now` is not in it. */
export function listAfter(handed: readonly Handed[], now: Plays | null): Handed[] {
	const at = now === null ? -1 : handed.findIndex((one) => isHanded(one, now));
	return [...handed.slice(at + 1), ...handed.slice(0, at + 1)];
}

/** For Randomize and Shuffle on a cell that plays a handed list. */
export function shuffled<T>(handed: readonly T[]): T[] {
	const out = [...handed];
	for (let at = out.length - 1; at > 0; at -= 1) {
		const other = Math.floor(Math.random() * (at + 1));
		[out[at], out[other]] = [out[other], out[at]];
	}
	return out;
}
