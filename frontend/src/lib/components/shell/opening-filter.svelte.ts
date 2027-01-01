// SPDX-License-Identifier: AGPL-3.0-or-later

import { savedSearches } from '$lib/search/saved-searches.svelte';

interface Arrival {
	path: string;
	wall: string | null;
	filtered: boolean;
}

const WALLS: Readonly<Record<string, readonly [word: string, subject: string]>> = {
	'/browse': ['browse', 'asset'],
	'/favorites': ['favorites', 'asset'],
	'/hidden': ['hidden', 'asset'],
	'/loops': ['loops', 'asset'],
	'/recent': ['recent', 'asset'],
	'/people': ['person', 'person'],
	'/sites': ['site', 'site'],
	'/tags': ['tag', 'tag'],
	'/collections': ['collection', 'collection'],
	'/photo-sets': ['photo_set', 'photo_set'],
	'/songs': ['song', 'song']
};

export function wallOf(
	path: string,
	tools: { filterable?: unknown; subject?: string; narrowing?: unknown }
): string | null {
	const wall = WALLS[path];
	if (!wall || tools.filterable !== true || tools.narrowing !== undefined) return null;
	return (tools.subject ?? 'asset') === wall[1] ? wall[0] : null;
}

export class OpeningFilter {
	#path: string | null = null;
	#decided = false;
	#apply: (query: string) => void;

	constructor(apply: (query: string) => void) {
		this.#apply = apply;
	}

	seen(arrival: Arrival): void {
		if (arrival.path !== this.#path) {
			this.#path = arrival.path;
			this.#decided = false;
		}
		if (this.#decided || arrival.wall === null) return;
		if (arrival.filtered) {
			this.#decided = true;
			return;
		}
		if (!savedSearches.loaded) {
			void savedSearches.ensure();
			return;
		}
		this.#decided = true;
		const opening = savedSearches.opening(arrival.wall);
		if (opening) this.#apply(opening.query);
	}
}
