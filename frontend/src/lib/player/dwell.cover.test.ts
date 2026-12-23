// SPDX-License-Identifier: AGPL-3.0-or-later
/* Whether a run plays on through the list, by the loop mode in force. */
import { afterEach, expect, it, vi } from 'vitest';
import { dwell, LOOP_MODE_KEY } from './dwell.svelte';
import { DEFAULT_LOOP_MODE } from './loop-modes';

vi.mock('$lib/settings-ui/settings', () => ({
	fetchSettingValues: vi.fn(),
	saveSettings: vi.fn(),
	onSettingsSaved: vi.fn()
}));

afterEach(() => dwell.repeats(DEFAULT_LOOP_MODE));

it('plays on through the list only while the whole list is looped', () => {
	dwell.follow({ [LOOP_MODE_KEY]: 'loop_all' });
	expect([dwell.playThrough, dwell.stopsAtTheEnd]).toEqual([true, false]);
	dwell.follow({ [LOOP_MODE_KEY]: 'once' });
	expect([dwell.playThrough, dwell.stopsAtTheEnd]).toEqual([false, true]);
});

it('keeps the mode in force when told one it does not know', () => {
	dwell.follow({ [LOOP_MODE_KEY]: 'loop_all' });
	dwell.follow({ [LOOP_MODE_KEY]: 'sideways' });
	expect(dwell.playThrough).toBe(true);
});
