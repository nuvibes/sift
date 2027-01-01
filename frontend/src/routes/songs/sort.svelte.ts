// SPDX-License-Identifier: AGPL-3.0-or-later
import { COLLECTION_ORDERS } from '$lib/library/collections.svelte';
import { ARTIST_ORDER } from '$lib/grid/sort-state.svelte';
import { WallSort } from '$lib/grid/wall-sort.svelte';

const KEY = 'sift.songs.sort';

export const SONGS_DEFAULT_SORT = 'largest';

export const SONG_ORDERS: readonly { value: string; label: string }[] = [
	...COLLECTION_ORDERS,
	ARTIST_ORDER
];

const KNOWN = SONG_ORDERS.map((one) => one.value);

export const songsSort = new WallSort(KEY, SONGS_DEFAULT_SORT, KNOWN);
