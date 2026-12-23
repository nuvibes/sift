// SPDX-License-Identifier: AGPL-3.0-or-later
/* The playback preferences, read and not read. */
import { afterEach, expect, it, vi } from 'vitest';
import { dwell, LOOP_MODE_KEY } from './dwell.svelte';
import { DEFAULT_LOOP_MODE } from './loop-modes';
import { MUTED_KEY, readPlaybackPreferences } from './playback';

const fetchSettingValues = vi.hoisted(() => vi.fn());
vi.mock('$lib/settings-ui/settings', () => ({
	fetchSettingValues,
	saveSettings: vi.fn(),
	onSettingsSaved: vi.fn()
}));

afterEach(() => {
	fetchSettingValues.mockReset();
	dwell.repeats(DEFAULT_LOOP_MODE);
});

it('tells unread from not muted, and leaves the loop as it was', async () => {
	fetchSettingValues.mockResolvedValueOnce(
		new Map<string, unknown>([
			[MUTED_KEY, false],
			[LOOP_MODE_KEY, 'loop_all']
		])
	);
	await expect(readPlaybackPreferences()).resolves.toBe(false);

	fetchSettingValues.mockRejectedValueOnce(new Error('no answer'));
	await expect(readPlaybackPreferences()).resolves.toBeNull();
	expect(dwell.mode).toBe('loop_all');
});
