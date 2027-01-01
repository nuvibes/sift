/* SPDX-License-Identifier: AGPL-3.0-or-later */

import { counted, picturesSized, type Sized } from './entity-counts';

export interface Filling {
	done: number;
	of: number;
}

interface CountedSet extends Sized {
	item_count: number;
	filling?: Filling | null;
}

export function setCountSaid(set: CountedSet): string {
	if (set.filling)
		return `${counted(set.filling.done)} of ${counted(set.filling.of)} pictures added`;
	return picturesSized(set.item_count, set.size_bytes);
}
