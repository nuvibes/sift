// SPDX-License-Identifier: AGPL-3.0-or-later
/*
 * Whether a phone draws a wall of things as rows or as cards. Kept where the wall's order is, and
 * offered under the orders as a press, since the phone's sheet holds the wall's one chooser. A wide
 * window always draws cards.
 */

import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import type { SortChoice } from '$lib/components/shell/screen-bar.svelte';
import { WallSort } from '$lib/grid/wall-sort.svelte';

type Look = 'rows' | 'cards';

/** The press's value, which no order has. */
const OTHER_LOOK = 'other-look';

export class WallLook {
	#kept: WallSort;

	constructor(wall: string, fallback: Look) {
		this.#kept = new WallSort(`sift.${wall}.look`, fallback, ['rows', 'cards']);
	}

	get rows(): boolean {
		return phoneWidth.yes && this.#kept.value === 'rows';
	}

	/** The wall's orders, and on a phone the press for the other look after them. */
	offered(sorts: readonly SortChoice[]): SortChoice[] {
		if (!phoneWidth.yes) return [...sorts];
		const label = this.rows ? 'Show as cards' : 'Show as rows';
		return [...sorts, { value: OTHER_LOOK, label, action: true }];
	}

	/** Take the press; true where it was this one and not an order. */
	took(chosen: string): boolean {
		if (chosen !== OTHER_LOOK) return false;
		this.#kept.set(this.rows ? 'cards' : 'rows');
		return true;
	}
}
