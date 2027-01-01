// SPDX-License-Identifier: AGPL-3.0-or-later
import { WallSort } from '$lib/grid/wall-sort.svelte';
import { TAG_ORDERS } from '$lib/entity/tags.svelte';

const KEY = 'sift.tags.sort';

const TAGS_DEFAULT_SORT = 'largest';

export const tagsSort = new WallSort(
	KEY,
	TAGS_DEFAULT_SORT,
	TAG_ORDERS.map((one) => one.value)
);
