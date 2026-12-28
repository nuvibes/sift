// SPDX-License-Identifier: AGPL-3.0-or-later
/* How many of each kind of thing there are, for the phone's Library rows: each number is the total
 * the screen behind the row reads for its own heading, asked of the same list with one row. */

/* LIVE: followed by routes/library/+page.svelte (every count again on the library bell: reloadOnLibraryChange) */

import { api, type ApiPath } from '$lib/api/client';
import type { components } from '$lib/api/schema';

type Listed = components['schemas'][
	| 'PeopleList'
	| 'SiteList'
	| 'CollectionList'
	| 'PhotoSetList'
	| 'TagList'
	| 'SongList'
	| 'LoopList'
	| 'AssetPageResponse'];

const ONE = { limit: 1, offset: 0 };

/** The rows whose screen is one list with a total, by the row's id. */
const LISTS: Readonly<Record<string, { path: ApiPath; query?: Record<string, string> }>> = {
	people: { path: '/people' },
	sites: { path: '/sites' },
	collections: { path: '/collections' },
	'photo-sets': { path: '/photo-sets' },
	tags: { path: '/tags' },
	songs: { path: '/songs' },
	loops: { path: '/loops' },
	favorites: { path: '/assets', query: { fav: 'yes' } }
};

export class LibraryCounts {
	/** By row id; a row whose list could not be read has none and says nothing. */
	of = $state<Record<string, number>>({});
	#round = 0;

	async load(): Promise<void> {
		const round = ++this.#round;
		await Promise.all(
			Object.entries(LISTS).map(async ([id, { path, query }]) => {
				try {
					const { total } = await api.get<Listed>(path, {
						query: { ...query, ...ONE }
					});
					if (round === this.#round) this.of[id] = total;
				} catch {
					// The row still leads to its screen, which says what went wrong.
				}
			})
		);
	}
}
