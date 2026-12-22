// SPDX-License-Identifier: AGPL-3.0-or-later
/* The files or copies the last page delete left on the disk, by name, until the next press.
 * Forgotten when Hidden is locked or unlocked: a name read before may be one it now hides. */
import { vault } from '$lib/shell/vault.svelte';

/** One file still there: the file it opens, what it is called, and where it is. */
export interface Stayed {
	id: string;
	name: string;
	where?: string | null;
}

export class NotDeleted {
	#files = $state.raw<readonly Stayed[]>([]);
	#readAt = $state(0);

	get files(): readonly Stayed[] {
		return this.#readAt === vault.generation ? this.#files : [];
	}

	keep(files: readonly Stayed[]): void {
		this.#files = files;
		this.#readAt = vault.generation;
	}

	forget(): void {
		this.#files = [];
	}
}
