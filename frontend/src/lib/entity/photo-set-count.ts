/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* A Photo Set's count under its name, which says so while the set is still being filled. */

import { counted, picturesSized, type Sized } from './entity-counts';

/** How far a set created from a folder has filled, as the server says it to an admin. */
export interface Filling {
	done: number;
	of: number;
}

interface CountedSet extends Sized {
	item_count: number;
	filling?: Filling | null;
}

/** "24 pictures \u00b7 310 MB", or while it fills, "1,200 of 6,000 pictures added": a set that is
 * still taking in its folder never reads as finished. */
export function setCountSaid(set: CountedSet): string {
	if (set.filling)
		return `${counted(set.filling.done)} of ${counted(set.filling.of)} pictures added`;
	return picturesSized(set.item_count, set.size_bytes);
}
