/* Downloads that finished, read from the queue and said on whatever screen is open. */
import { afterEach, expect, it, vi } from 'vitest';
import { wordsOf } from '$lib/components/common/toast-pieces';
import { FinishedDownloads, type FinishedToast } from './toasts-downloads.svelte';

const mocks = vi.hoisted(() => ({ get: vi.fn(), show: vi.fn() }));

vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get: mocks.get }
}));
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: mocks.show } }));

afterEach(() => vi.resetAllMocks());

const page = (...ids: string[]) => ({
	downloads: ids.map((id) => ({ id, status: 'done', asset_id: null, filename: `${id}.mp4` })),
	summary: { running: 0, queued: 0 }
});

it('reads the newest finished downloads, and says a new one as a success', async () => {
	mocks.get.mockResolvedValueOnce(page('dune')).mockResolvedValueOnce(page('reed', 'dune'));
	const listener = new FinishedDownloads();
	listener.answer = 'each';

	await listener.look();
	expect(mocks.show).not.toHaveBeenCalled();
	await listener.look();

	expect(mocks.get).toHaveBeenLastCalledWith('/downloads', {
		query: { show: 'done', sort: 'newest', limit: 50, offset: 0 }
	});
	expect(mocks.show.mock.calls.map(([said, how]) => [wordsOf(said), how])).toEqual([
		['Downloaded reed.mp4', { tone: 'success' }]
	]);
});

it('reads once more for every bell that rang during a read, so none is missed', async () => {
	const lands: ((answer: ReturnType<typeof page>) => void)[] = [];
	const said: FinishedToast[] = [];
	const listener = new FinishedDownloads(
		() => new Promise((land) => lands.push(land as never)),
		(toast) => said.push(toast)
	);
	listener.answer = 'each';
	const looking = listener.look();
	await listener.look();
	await listener.look();
	expect(lands).toHaveLength(1);

	lands[0](page('dune'));
	await vi.waitFor(() => expect(lands).toHaveLength(2));
	lands[1](page('reed', 'dune'));
	await looking;

	expect(lands).toHaveLength(2);
	expect(said.map((one) => wordsOf(one.message))).toEqual(['Downloaded reed.mp4']);
});
