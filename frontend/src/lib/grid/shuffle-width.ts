/* SPDX-License-Identifier: AGPL-3.0-or-later */

import type { AssetPage, WallQuery } from './grid.svelte';

const shuffleWidths = new Map<string, number>();
const WIDTHS_KEPT = 64;

export function widened<Q extends Record<string, unknown>>(query: Q): Q {
	const seed = lastOf(query.seed as string | readonly string[] | undefined);
	if (lastOf(query.sort as string | readonly string[] | undefined) !== 'random' || !seed)
		return query;
	const width = shuffleWidths.get(seed);
	return width === undefined ? query : { ...query, shuffle_width: String(width) };
}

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

export function lastOf(value: string | readonly string[] | undefined): string | undefined {
	return Array.isArray(value) ? value[value.length - 1] : (value as string | undefined);
}
