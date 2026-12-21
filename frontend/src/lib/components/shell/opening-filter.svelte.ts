// SPDX-License-Identifier: AGPL-3.0-or-later
/* A wall its User set to open with one of their saved filters: put on once, as the wall is arrived
 * at with nothing filtered in its address. A thing's own page and a Theater cell are not walls
 * here (`wallOf`), so a person's Files tab, a picker or the search box never open filtered. */

import { savedSearches } from '$lib/search/saved-searches.svelte';

/** What the bar knows of the screen it is on. */
interface Arrival {
	/** The address's path: a new one is a new arrival. */
	path: string;
	/** Which wall, by its word, or null where the screen is no wall. */
	wall: string | null;
	/** Whether the address filters anything now. */
	filtered: boolean;
}

/* Every wall by its page: the word the server keeps a saved filter under, and what the wall
 * shows. The server's `FILE_WALLS` and the kinds of things are the same words. */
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

/**
 * The word of the wall on screen: a wall's own page, once the screen that filters is that wall's
 * (a page just left still describes itself for a moment), never a thing's page or a Theater cell.
 */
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

	/** Told every time the screen moves; puts the wall's opening filter on at most once a visit. */
	seen(arrival: Arrival): void {
		if (arrival.path !== this.#path) {
			this.#path = arrival.path;
			this.#decided = false;
		}
		if (this.#decided || arrival.wall === null) return;
		/* An address that filters already is the person's own question. */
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
