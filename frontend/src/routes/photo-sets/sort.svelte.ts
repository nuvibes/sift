// SPDX-License-Identifier: AGPL-3.0-or-later
import { COLLECTION_ORDERS } from '$lib/library/collections.svelte';
import { WallSort } from '$lib/grid/wall-sort.svelte';

const KEY = 'sift.photo-sets.sort';

export const PHOTO_SETS_DEFAULT_SORT = 'largest';

const KNOWN = COLLECTION_ORDERS.map((one) => one.value);

export const photoSetsSort = new WallSort(KEY, PHOTO_SETS_DEFAULT_SORT, KNOWN);
