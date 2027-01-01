// SPDX-License-Identifier: AGPL-3.0-or-later
import { COLLECTION_ORDERS } from '$lib/library/collections.svelte';
import { WallSort } from '$lib/grid/wall-sort.svelte';

const KEY = 'sift.collections.sort';

const COLLECTIONS_DEFAULT_SORT = 'largest';

export const collectionsSort = new WallSort(
	KEY,
	COLLECTIONS_DEFAULT_SORT,
	COLLECTION_ORDERS.map((one) => one.value)
);
