// SPDX-License-Identifier: AGPL-3.0-or-later
import { vault } from '$lib/shell/vault.svelte';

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
