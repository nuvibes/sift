// SPDX-License-Identifier: AGPL-3.0-or-later

import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import type { SortChoice } from '$lib/components/shell/screen-bar.svelte';
import { WallSort } from '$lib/grid/wall-sort.svelte';

type Look = 'rows' | 'cards';

const OTHER_LOOK = 'other-look';

export class WallLook {
	#kept: WallSort;

	constructor(wall: string, fallback: Look) {
		this.#kept = new WallSort(`sift.${wall}.look`, fallback, ['rows', 'cards']);
	}

	get rows(): boolean {
		return phoneWidth.yes && this.#kept.value === 'rows';
	}

	offered(sorts: readonly SortChoice[]): SortChoice[] {
		if (!phoneWidth.yes) return [...sorts];
		const label = this.rows ? 'Show as cards' : 'Show as rows';
		return [...sorts, { value: OTHER_LOOK, label, action: true }];
	}

	took(chosen: string): boolean {
		if (chosen !== OTHER_LOOK) return false;
		this.#kept.set(this.rows ? 'cards' : 'rows');
		return true;
	}
}
