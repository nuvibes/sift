// SPDX-License-Identifier: AGPL-3.0-or-later
/* A wall its User set to open with one of their saved filters: put on once, as the wall is arrived
 * at with nothing filtered in its address. A thing's own page and a Theater cell are not walls
 * here (`isAWall`), so a person's Files tab, a picker or the search box never open filtered. */

import { savedSearches } from '$lib/search/saved-searches.svelte';

/** What the bar knows of the screen it is on. */
interface Arrival {
	/** The address's path: a new one is a new arrival. */
	path: string;
	/** A wall proper, rather than a thing's own page or a Theater cell. */
	wall: boolean;
	/** Which wall, as saved filters name it. */
	kind: string;
	/** Whether the address filters anything now. */
	filtered: boolean;
}

/** A wall proper: one the query language filters, that is not a thing's page or a cell. */
export function isAWall(tools: { filterable?: unknown; query?: unknown; narrowing?: unknown }) {
	return tools.filterable === true && tools.query === undefined && tools.narrowing === undefined;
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
		if (this.#decided || !arrival.wall) return;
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
		const opening = savedSearches.opening(arrival.kind);
		if (opening) this.#apply(opening.query);
	}
}
