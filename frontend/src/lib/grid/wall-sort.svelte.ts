// SPDX-License-Identifier: AGPL-3.0-or-later

import { readStored, writeStored } from '$lib/shell/remembered.svelte';

export class WallSort {
	#key: string;
	#fallback: string;
	#known: ReadonlySet<string>;

	value = $state('');

	constructor(key: string, fallback: string, known: Iterable<string>) {
		this.#key = key;
		this.#fallback = fallback;
		this.#known = new Set(known);
		const stored = readStored(key);
		this.value = stored !== null && this.#known.has(stored) ? stored : fallback;
	}

	get fallback(): string {
		return this.#fallback;
	}

	set(next: string): void {
		if (!this.#known.has(next)) return;
		this.value = next;
		writeStored(this.#key, next);
	}
}
