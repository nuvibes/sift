/* What each press of search by look asks of the server. */
import { afterEach, expect, it, vi } from 'vitest';
import {
	fetchSemanticModels,
	removeSemanticIndex,
	semanticHeldBack,
	startSemanticSwitch,
	stopSemanticSwitch,
	switchSemanticNow
} from './semantic.svelte';

const mocks = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), del: vi.fn(), put: vi.fn() }));

vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get: mocks.get, post: mocks.post, del: mocks.del, put: mocks.put }
}));

afterEach(() => vi.resetAllMocks());

it('downloads the models, and downloads them over again only when asked to', async () => {
	mocks.post.mockResolvedValue({ job_id: 'j1' });

	expect(await fetchSemanticModels()).toEqual({ job_id: 'j1' });
	await fetchSemanticModels(true);

	expect(mocks.post.mock.calls).toEqual([
		['/semantic/models/fetch', {}],
		['/semantic/models/fetch', { query: { again: true } }]
	]);
});

it('removes the index, and leaves the models and the switch alone', async () => {
	mocks.del.mockResolvedValue({ removed: 3 });

	expect(await removeSemanticIndex()).toEqual({ removed: 3 });

	expect(mocks.del.mock.calls).toEqual([['/semantic/index']]);
	expect(mocks.post).not.toHaveBeenCalled();
});

it('begins a switch, makes it now, or stops it, each by its own press', async () => {
	await startSemanticSwitch();
	expect(mocks.post.mock.calls).toEqual([['/semantic/switch']]);

	await switchSemanticNow();
	expect(mocks.post).toHaveBeenLastCalledWith('/semantic/switch/now');
	expect(mocks.del).not.toHaveBeenCalled();

	await stopSemanticSwitch();
	expect(mocks.del.mock.calls).toEqual([['/semantic/switch']]);
	expect(mocks.post).toHaveBeenCalledTimes(2);
});

it('reads the files a switch waits for from where the list has got to', async () => {
	await semanticHeldBack(20, 40);

	expect(mocks.get.mock.calls).toEqual([
		['/semantic/switch/held-back', { query: { limit: 20, offset: 40 } }]
	]);
});
