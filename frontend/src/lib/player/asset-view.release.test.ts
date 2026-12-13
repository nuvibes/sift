/* A file view closed for good lets go of the list it walked; one handed to the corner keeps it. */

import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('$app/navigation', () => ({ pushState: vi.fn(), replaceState: vi.fn() }));
vi.mock('$app/state', () => ({
	page: { state: {}, route: { id: '/browse' }, url: new URL('http://sift.test/browse'), params: {} }
}));
const fetched = vi.fn(async () => [{ id: 'z', runs: true }]);
vi.mock('$lib/api/client', () => ({ api: { get: vi.fn(async () => ({})) } }));
vi.mock('$lib/player/playback', () => ({ planFor: vi.fn(async () => ({ route: 'direct' })) }));

import {
	dismissingAsset,
	neighboursOf,
	openAsset,
	playOn,
	runGoesOn,
	takeDismissal
} from './asset-view';
import { run } from './run.svelte';

const CLIP = (id: string) => ({ id, runs: true });

beforeEach(() => {
	run.shuffle = false;
	fetched.mockClear();
	openAsset('a', [CLIP('a'), CLIP('b'), CLIP('c')], undefined, undefined, {
		from: 0,
		total: 500,
		shuffles: false,
		fetch: fetched
	});
});

describe('the list behind an open file', () => {
	it('steps while the file view is open', () => {
		expect(neighboursOf('b')).toEqual({ previous: 'a', next: 'c' });
		expect(runGoesOn('c')).toBe(true);
	});

	it('is let go of when the file view is dismissed', async () => {
		dismissingAsset();
		takeDismissal();

		expect(neighboursOf('b'), 'the wall was still held after the close').toEqual({
			previous: null,
			next: null
		});
		expect(runGoesOn('c'), 'the reader past the page was still held').toBe(false);
		await playOn('c');
		expect(fetched).not.toHaveBeenCalled();
	});

	it('is kept while nobody dismissed it (a run carried on in the corner)', async () => {
		expect(await playOn('c')).toBe('z');
		expect(fetched).toHaveBeenCalledOnce();
	});
});
