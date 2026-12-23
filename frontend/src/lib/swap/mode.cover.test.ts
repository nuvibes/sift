// SPDX-License-Identifier: AGPL-3.0-or-later
/* Swap mode where the tab's storage cannot be read, or holds something else. */
import { afterEach, expect, it, vi } from 'vitest';
import { KEPT_AS, swapMode } from './mode.svelte';

const beach = { kind: 'asset', id: 'a1', name: 'beach' } as const;

afterEach(() => {
	vi.restoreAllMocks();
	swapMode.adopt(null, false);
	sessionStorage.clear();
});

it('starts out of the mode and still picks where storage refuses to be read', () => {
	const refused = vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
		throw new DOMException('refused', 'SecurityError');
	});
	swapMode.adopt('wren', true);
	expect(refused).toHaveBeenCalledWith(KEPT_AS);
	expect(swapMode.on).toBe(false);

	swapMode.enter();
	swapMode.toggle(beach);
	expect(swapMode.chosen()).toEqual([{ kind: 'asset', id: 'a1' }]);
});

it('throws away what is kept there when it cannot be read as picks', () => {
	sessionStorage.setItem(KEPT_AS, '{"user":"wren","picks":[');
	swapMode.adopt('wren', true);
	expect(swapMode.on).toBe(false);
	expect(swapMode.picks).toEqual([]);
	expect(sessionStorage.getItem(KEPT_AS)).toBeNull();
});
