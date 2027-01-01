import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { saveSettings } from '$lib/settings-ui/settings';
import { loudness } from './loudness.svelte';

vi.mock('$lib/settings-ui/settings', () => ({
	saveSettings: vi.fn(async () => {}),
	onSettingsSaved: vi.fn()
}));

beforeEach(() => {
	vi.mocked(saveSettings).mockClear();
	vi.useFakeTimers();
	loudness.heard(100);
});

afterEach(() => {
	vi.useRealTimers();
});

describe('how loud Sift is', () => {
	it('writes a level down once the moving stops, rather than on every step of it', () => {
		loudness.set(40);
		loudness.set(30);
		loudness.set(25);

		expect(
			vi.mocked(saveSettings),
			'a drag is one decision and a hundred events'
		).not.toHaveBeenCalled();

		vi.runAllTimers();

		expect(vi.mocked(saveSettings)).toHaveBeenCalledTimes(1);
		expect(vi.mocked(saveSettings)).toHaveBeenCalledWith({ 'playback.volume': 25 });
	});

	it('writes nothing at all for a level that ends where it started', () => {
		loudness.set(60);
		vi.runAllTimers();
		vi.mocked(saveSettings).mockClear();

		loudness.set(30);
		loudness.set(60);
		vi.runAllTimers();

		expect(vi.mocked(saveSettings)).not.toHaveBeenCalled();
	});

	it('does not write back a level the account just told it', () => {
		loudness.heard(35);
		vi.runAllTimers();

		expect(loudness.level).toBe(35);
		expect(vi.mocked(saveSettings)).not.toHaveBeenCalled();
	});

	it('keeps a level inside what an element will take, whatever it is handed', () => {
		loudness.set(140);
		expect(loudness.level).toBe(100);

		loudness.set(-20);
		expect(loudness.level).toBe(0);

		loudness.heard('not a number');
		expect(loudness.level, 'a settings row that is not a number emptied the level').toBe(0);
	});

	it('flushes what is still waiting when a player is on its way out', () => {
		loudness.set(45);

		loudness.settle();

		expect(vi.mocked(saveSettings)).toHaveBeenCalledWith({ 'playback.volume': 45 });
	});
});
