// SPDX-License-Identifier: AGPL-3.0-or-later
/* Marking a second loop on a clip whose first was cleared. */
import { expect, it } from 'vitest';
import { Loop } from './loop.svelte';

it('starts a new loop on the same clip after a third press cleared the last', () => {
	const loop = new Loop();
	for (const at of [2, 5, 6]) loop.mark('beach', at);
	expect(loop.owns('beach')).toBe(true);
	expect(loop.nextAction).toBe('Set the loop start');

	loop.mark('beach', 8);
	expect([loop.a, loop.b, loop.running]).toEqual([8, null, false]);
	expect(loop.nextAction).toBe('Set the loop end');

	loop.mark('beach', 11);
	expect(loop.running).toBe(true);
	expect(loop.wrapAt('beach', 11)).toBe(8);
});
