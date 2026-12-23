// SPDX-License-Identifier: AGPL-3.0-or-later
/* The one key a control answers to, where a shortcut spans several. */
import { expect, it } from 'vitest';
import { keyAt, keysFor } from './shortcuts';

it("is that control's own key, where the shortcut as a whole reads as a range", () => {
	expect(keysFor('theater.cell')).toBe('1 to 4');
	expect([0, 2].map((at) => keyAt('theater.cell', at))).toEqual(['1', '3']);
});

it('is no key past the last one, or for a shortcut nobody declared', () => {
	expect(keyAt('theater.cell', 4)).toBeNull();
	expect(keyAt('theater.nothing', 0)).toBeNull();
});
