/* The recording a tab started goes on across a reload: kept in the tab's own storage, taken up
 * again only while the server still runs the same one. */

import { afterEach, beforeEach, expect, it, vi } from 'vitest';

import type { Collector } from './collector';

const held = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));

vi.mock('$lib/api/client', () => ({
	API_PREFIX: '/api',
	api: { get: held.get, post: held.post },
	fetchInSession: vi.fn(async () => ({ ok: false }))
}));

const ROUTES = ['/assets', '/people/{id}'];
const RUNNING = { running: { id: 'rec1' }, kept: [] };

function collector() {
	const fake = { start: vi.fn(), stop: vi.fn(() => ({})) };
	return { fake, as: fake as unknown as Collector };
}

/** The store as a page load finds it: the module read afresh, the tab's storage as it was. */
async function loaded() {
	vi.resetModules();
	return (await import('./recording.svelte')).recorder;
}

beforeEach(() => {
	sessionStorage.clear();
	vi.useFakeTimers();
	held.post.mockResolvedValue({ id: 'rec1', most_seconds: 300, routes: ROUTES, started_at: '' });
	held.get.mockResolvedValue(RUNNING);
});

afterEach(() => {
	vi.useRealTimers();
	vi.clearAllMocks();
});

it('goes on with its recording after a reload, collecting from the reload on', async () => {
	const first = await loaded();
	await first.start(collector().as);

	const after = await loaded();
	const again = collector();
	await after.resume(again.as);

	expect(after.running).toBe(true);
	expect(after.mine).toBe('rec1');
	expect(again.fake.start).toHaveBeenCalledWith(ROUTES);
});

it('asks the server nothing on a page load when this tab started no recording', async () => {
	const store = await loaded();
	await store.resume(collector().as);

	expect(held.get).not.toHaveBeenCalled();
	expect(store.mine).toBeNull();
});

it('forgets a recording the server no longer runs', async () => {
	const first = await loaded();
	await first.start(collector().as);
	held.get.mockResolvedValue({ running: null, kept: [] });

	const after = await loaded();
	const again = collector();
	await after.resume(again.as);

	expect(again.fake.start).not.toHaveBeenCalled();
	expect(after.mine).toBeNull();
	held.get.mockClear();
	await (await loaded()).resume(collector().as);
	expect(held.get).not.toHaveBeenCalled();
});

it('forgets its recording on Stop', async () => {
	const store = await loaded();
	await store.start(collector().as);
	held.post.mockResolvedValue({ id: 'rec1', findings: [] });
	await store.stop();
	held.get.mockClear();

	await (await loaded()).resume(collector().as);

	expect(held.get).not.toHaveBeenCalled();
});
