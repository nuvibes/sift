// SPDX-License-Identifier: AGPL-3.0-or-later

import { SvelteSet } from 'svelte/reactivity';

const missing = new SvelteSet<string>();

export function markOf(address: string | null | undefined): string | null {
	return address && !missing.has(address) ? address : null;
}

export function markMissing(address: string | null | undefined): void {
	if (address) missing.add(address);
}
