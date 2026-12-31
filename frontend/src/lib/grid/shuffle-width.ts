/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* How wide each shuffle is walked, and the last of a parameter given more than once. */

import type { AssetPage, WallQuery } from './grid.svelte';

/* The width each shuffle's first page answered, by seed: sent back with the seed on every later
   ask, so files added meanwhile cannot reshuffle a walk. The oldest goes past `WIDTHS_KEPT`. */
const shuffleWidths = new Map<string, number>();
const WIDTHS_KEPT = 64;

/** The question with its shuffle's width, where an earlier page of the same shuffle said one. */
export function widened<Q extends Record<string, unknown>>(query: Q): Q {
	const seed = lastOf(query.seed as string | readonly string[] | undefined);
	if (lastOf(query.sort as string | readonly string[] | undefined) !== 'random' || !seed)
		return query;
	const width = shuffleWidths.get(seed);
	return width === undefined ? query : { ...query, shuffle_width: String(width) };
}

/** Keep the width a shuffle's page answered, the first time its seed is heard. */
export function heardWidth(query: WallQuery, answer: AssetPage): void {
	const seed = lastOf(query.seed);
	const width = answer.shuffle_width;
	if (lastOf(query.sort) !== 'random' || !seed || width == null || shuffleWidths.has(seed)) return;
	shuffleWidths.set(seed, width);
	if (shuffleWidths.size > WIDTHS_KEPT) {
		const oldest = shuffleWidths.keys().next().value;
		if (oldest !== undefined) shuffleWidths.delete(oldest);
	}
}

/* Only fields naming things a file carries several of ever repeat. */
export function lastOf(value: string | readonly string[] | undefined): string | undefined {
	return Array.isArray(value) ? value[value.length - 1] : (value as string | undefined);
}
