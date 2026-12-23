// SPDX-License-Identifier: AGPL-3.0-or-later
/* A screen offered with nothing of its own laid over it, one that names this browser and keeps
 * this browser's clock, and the phones it knows of when they cannot be read again. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';

vi.mock('$lib/api/client', () => ({
	api: { get: vi.fn(), post: vi.fn(), put: vi.fn(), del: vi.fn() }
}));

import { api } from '$lib/api/client';
import { screenChanges } from '$lib/library/changes.svelte';
import {
	offerViewer,
	REPORT_EVERY_MS,
	ScreenOffer,
	screenOffer,
	type ScreenState,
	type Surface
} from './offer.svelte';

const mocked = vi.mocked(api);
const PAUSED: ScreenState = {
	playing: false,
	position: 10,
	length: 100,
	file: 'f1',
	volume: 80,
	muted: false
};
const player = (): Surface => ({ kind: 'player', actions: {}, state: () => PAUSED });
let withdraw: (() => void) | null = null;

beforeEach(() => {
	vi.useFakeTimers();
	vi.resetAllMocks();
	mocked.post.mockResolvedValue(undefined);
	mocked.del.mockResolvedValue(undefined);
});

afterEach(() => {
	withdraw?.();
	withdraw = null;
	vi.useRealTimers();
	vi.restoreAllMocks();
});

it('offers what a viewer shows exactly as it is where the viewer adds nothing', () => {
	const offer = vi.spyOn(screenOffer, 'offer').mockReturnValue(() => {});
	const playPause = () => true;
	offerViewer(() => ({ actions: { 'player.playPause': playPause }, state: () => PAUSED }));
	const [surface] = offer.mock.calls[0];
	expect(surface.actions).toEqual({ 'player.playPause': playPause });
	expect(surface.state()).toEqual(PAUSED);
});

it('is named for this browser, and says it is still there once the time is up', async () => {
	vi.spyOn(navigator, 'userAgent', 'get').mockReturnValue(
		'Mozilla/5.0 (X11; Linux x86_64; rv:140.0) Gecko/20100101 Firefox/140.0'
	);
	const screen = new ScreenOffer(() => true);
	withdraw = screen.offer(player());
	await vi.advanceTimersByTimeAsync(REPORT_EVERY_MS - 1000);
	expect(mocked.post).toHaveBeenCalledTimes(1);
	expect(mocked.post.mock.calls[0][1]).toMatchObject({
		body: { label: 'The Sift app on Linux', file: 'f1' }
	});
	await vi.advanceTimersByTimeAsync(1000);
	expect(mocked.post).toHaveBeenCalledTimes(2);
});

it('keeps naming the phones it knew of while they cannot be read', async () => {
	const screen = new ScreenOffer(() => true);
	withdraw = screen.offer(player());
	mocked.get.mockResolvedValueOnce({
		screens: [{ screen: screen.screen, controlled_by: ['Chrome on Android'] }]
	});
	screenChanges.changed();
	await vi.advanceTimersByTimeAsync(0);
	expect(screen.controlledBy).toEqual(['Chrome on Android']);

	mocked.get.mockRejectedValueOnce(new Error('no'));
	screenChanges.changed();
	await vi.advanceTimersByTimeAsync(0);
	expect(mocked.get).toHaveBeenCalledTimes(2);
	expect(screen.controlledBy).toEqual(['Chrome on Android']);
	expect(screen.controlledSurface).toBe('player');
});
