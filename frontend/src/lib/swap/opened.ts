// SPDX-License-Identifier: AGPL-3.0-or-later
/* The swaps this browser has opened, newest first, so the Swaps page can lead back to one that
 * is still running. Ids only: what each swap is doing is read from the server. */

import { clearStored, readStored, writeStored } from '$lib/shell/remembered.svelte';

const KEY = 'sift.swaps.opened';

/** A swap id as the server writes one; anything else in storage is dropped. */
const AN_ID = /^[A-Za-z0-9_-]{1,64}$/;

/** The most kept: a swap is ended long before this many newer ones are opened. */
export const MOST_OPENED = 8;

export function openedSwaps(): string[] {
	try {
		const kept: unknown = JSON.parse(readStored(KEY) ?? '[]');
		if (!Array.isArray(kept)) return [];
		return kept
			.filter((one): one is string => typeof one === 'string' && AN_ID.test(one))
			.slice(0, MOST_OPENED);
	} catch {
		return [];
	}
}

function keep(ids: string[]): void {
	if (ids.length === 0) clearStored(KEY);
	else writeStored(KEY, JSON.stringify(ids.slice(0, MOST_OPENED)));
}

export function noteOpened(id: string): void {
	if (!AN_ID.test(id)) return;
	const before = openedSwaps();
	if (before[0] === id) return;
	keep([id, ...before.filter((one) => one !== id)]);
}

export function forgetOpened(id: string): void {
	const before = openedSwaps();
	if (before.includes(id)) keep(before.filter((one) => one !== id));
}
