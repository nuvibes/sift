// SPDX-License-Identifier: AGPL-3.0-or-later

/* LIVE: followed by routes/library/+page.svelte (every count again on the library bell: reloadOnLibraryChange) */

import { api } from '$lib/api/client';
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

const LISTS = {
	people: { path: '/people' },
	sites: { path: '/sites' },
	collections: { path: '/collections' },
	'photo-sets': { path: '/photo-sets' },
	tags: { path: '/tags' },
	songs: { path: '/songs' },
	loops: { path: '/loops' },
	favorites: { path: '/assets', query: { fav: 'yes' } }
} as const;

export class LibraryCounts {
	of = $state<Record<string, number>>({});
	#round = 0;

	async load(): Promise<void> {
		const round = ++this.#round;
		await Promise.all(
			Object.entries(LISTS).map(async ([id, list]) => {
				try {
					const narrowed = 'query' in list ? list.query : {};
					const { total } = await api.get(list.path, { query: { ...narrowed, ...ONE } });
					if (round === this.#round) this.of[id] = total;
				} catch {}
			})
		);
	}
}
