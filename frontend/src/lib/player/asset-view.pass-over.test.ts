/* Picked files played in turn, and a run that meets one gone or locked since the list was read. */

import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('$app/navigation', () => ({ pushState: vi.fn(), replaceState: vi.fn() }));
vi.mock('$app/state', () => ({
	page: { state: {}, route: { id: '/browse' }, url: new URL('http://sift.test/browse'), params: {} }
}));

class Missing extends Error {}
/* The files the server no longer has, and the ones it answers locked. */
const gone = new Set<string>();
const locked = new Set<string>();
const get = vi.fn(async (path: string) => {
	const id = path.split('/').pop() ?? '';
	if (gone.has(id)) throw new Missing(id);
	return { id, media_type: 'video', concealed: locked.has(id) };
});
vi.mock('$lib/api/client', () => ({
	api: { get: (path: string) => get(path) },
	isMissing: (error: unknown) => error instanceof Missing
}));
vi.mock('$lib/player/playback', () => ({
	planFor: async (id: string) => ({ route: 'direct', url: `/api/assets/${id}/stream` })
}));

import { canStepBack, lookAhead, openAsset, playOn, stepBack, stepForward } from './asset-view';
import { run } from './run.svelte';

const CLIP = (id: string) => ({ id, runs: true });

async function settle(): Promise<void> {
	for (let i = 0; i < 10; i += 1) await Promise.resolve();
}

beforeEach(() => {
	gone.clear();
	locked.clear();
	run.shuffle = false;
	openAsset('b', [CLIP('b'), CLIP('d'), CLIP('a')]);
});

describe('picked files played in turn', () => {
	it('walks the picks in the order given, Next and Previous alike, and nothing else', async () => {
		expect(canStepBack('b')).toBe(false);
		expect(await stepForward('b')).toBe('d');
		expect(await stepForward('d')).toBe('a');
		expect(await stepForward('a')).toBeNull();
		expect(stepBack('a')).toBe('d');
	});

	it('goes on to the next pick when a clip ends', async () => {
		expect(await playOn('b', { pictures: false })).toBe('d');
		expect(await playOn('a', { pictures: false, wraps: true })).toBe('b');
	});
});

describe('a run meeting a file it cannot play', () => {
	it('steps past one deleted since, and lets go of it', async () => {
		gone.add('d');
		lookAhead('b', { pictures: false });
		await settle();
		expect(await playOn('b', { pictures: false })).toBe('a');
		expect(await stepForward('b')).toBe('a');
	});

	it('steps past one hidden behind the vault since, keeping it for Next by hand', async () => {
		locked.add('d');
		lookAhead('b', { pictures: false });
		await settle();
		expect(await playOn('b', { pictures: false })).toBe('a');
		expect(await stepForward('b')).toBe('d');
	});

	it('goes to the file found ahead when it can play', async () => {
		lookAhead('b', { pictures: false });
		await settle();
		expect(await playOn('b', { pictures: false })).toBe('d');
	});
});
