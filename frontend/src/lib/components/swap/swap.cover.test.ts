/* The paged lists a swap's screens ask for, and how a swap that stopped early is said. */
import { afterEach, describe, expect, it, vi } from 'vitest';
import { DIRECTION, SESSION } from './samples';
import {
	addedFiles,
	endedWords,
	groupFiles,
	leftOutFiles,
	refusedFiles,
	runningSwaps,
	sharedFiles,
	type Chosen,
	type SwapSession
} from './swap';

const mocks = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));

vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get: mocks.get, post: mocks.post }
}));

afterEach(() => vi.resetAllMocks());

describe('the lists behind a swap', () => {
	it('are each read a page at a time from where the last one ended, by the swap they are of', async () => {
		mocks.get.mockResolvedValue({ files: [], total: 0 });

		await sharedFiles('s/1');
		await sharedFiles('s/1', 100);
		await refusedFiles('s/1', 200);
		await addedFiles('s/1', 100);
		await groupFiles('s/1', 'person:7', 100);

		expect(mocks.get.mock.calls).toEqual([
			['/swap/sessions/s%2F1/shared-files', { query: { offset: 0, limit: 100 } }],
			['/swap/sessions/s%2F1/shared-files', { query: { offset: 100, limit: 100 } }],
			['/swap/sessions/s%2F1/refused-files', { query: { offset: 200, limit: 100 } }],
			['/swap/sessions/s%2F1/added-files', { query: { offset: 100, limit: 100 } }],
			['/swap/sessions/s%2F1/groups/person%3A7/files', { query: { offset: 100, limit: 100 } }]
		]);
	});

	it('weighs what the picks leave out from the picks themselves', async () => {
		const chosen = [{ kind: 'person', id: 'p1' }] as unknown as Chosen[];
		mocks.post.mockResolvedValue({ files: [], total: 3 });

		expect(await leftOutFiles(chosen, 100)).toEqual({ files: [], total: 3 });

		expect(mocks.post.mock.calls).toEqual([
			['/swap/weigh/left-out', { body: { chosen }, query: { offset: 100, limit: 100 } }]
		]);
	});

	it('asks for the swaps still running as many at a time as the list shows', async () => {
		await runningSwaps(10, 5);

		expect(mocks.get.mock.calls).toEqual([['/swap/running', { query: { offset: 10, limit: 5 } }]]);
	});
});

describe('a swap that ended early', () => {
	const ended = (over: Partial<SwapSession>) => endedWords({ ...SESSION, ...over });

	it('says who ended it and what had moved by then, by the side being told', () => {
		const you = { end_reason: 'ended by you' };
		expect(ended({ ...you, role: 'host', sent_files: 1200 })).toBe(
			'You ended the swap. 1,200 files sent.'
		);
		expect(ended({ ...you, role: 'guest', sent_files: 1 })).toBe(
			'You ended the swap. 1 file received.'
		);
	});

	it('says both ways of an exchange somebody ended here, or that was cut off', () => {
		const both = {
			two_way: true,
			sending: { ...DIRECTION, files: 1 },
			receiving: { ...DIRECTION, files: 1200 }
		};
		expect(ended({ ...both, end_reason: 'ended by you' })).toBe(
			'You ended the exchange. 1 file sent and 1,200 received.'
		);
		expect(ended({ ...both, end_reason: 'lost' })).toBe(
			'The connection was lost. 1 file sent and 1,200 received.'
		);
	});

	it('repeats a reason it has no words for, and says only that it ended where none was given', () => {
		expect(ended({ end_reason: 'the tunnel closed' })).toBe('The swap ended: the tunnel closed.');
		expect(ended({ end_reason: null })).toBe('The swap ended.');
	});
});
