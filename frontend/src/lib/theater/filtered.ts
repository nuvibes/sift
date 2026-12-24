// SPDX-License-Identifier: AGPL-3.0-or-later
/* How a cell reads the files its filter finds, a page at a time. */

import { api } from '$lib/api/client';
import type { components } from '$lib/api/schema';
import { continuable } from '$lib/grid/grid.svelte';
import { refusalIn } from '$lib/search/refusal';
import { asFile, type Plays } from './plays';

const PAGE = 60;

export const PAGE_TIMEOUT_MS = 15_000;

/** One page of what a cell plays, and why its filter was refused whole, if it was. */
export interface CellPage {
	items: Plays[];
	read: number;
	total: number;
	refusal: string | null;
}

/** The page after the file `last`, or at `offset` under an order no file can be continued from. */
export async function filteredPage(
	asked: Record<string, string>,
	last: string | null,
	offset: number
): Promise<CellPage> {
	const from: Record<string, string> =
		last !== null && continuable(asked) ? { after: last } : { offset: String(offset) };
	const page = await api.get<components['schemas']['AssetPageResponse']>('/assets', {
		query: { ...asked, limit: String(PAGE), ...from },
		signal: AbortSignal.timeout(PAGE_TIMEOUT_MS)
	});
	return {
		items: page.items.map(asFile),
		read: page.items.length,
		total: page.total,
		refusal: refusalIn(page.problems)
	};
}
