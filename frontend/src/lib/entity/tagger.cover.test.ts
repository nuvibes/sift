/* The pile of stash-box matches: what each read asks for, and what an answer sends. */
import { afterEach, describe, expect, it, vi } from 'vitest';
import {
	answeredFor,
	apply,
	refuse,
	toSettle,
	waiting,
	waitingFor,
	type Match
} from './tagger.svelte';

const mocks = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), del: vi.fn(), put: vi.fn() }));

vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get: mocks.get, post: mocks.post, del: mocks.del, put: mocks.put }
}));

afterEach(() => vi.resetAllMocks());

const match = (asset_id: string, box_id = 'b1') =>
	({ asset_id, box_id, grade: 'sure' }) as unknown as Match;

describe('reading the matches', () => {
	it('of one file asks for what waits apart from what was answered', async () => {
		mocks.get.mockResolvedValue({ matches: [], total: 0 });

		await waitingFor('a1');
		await answeredFor('a1', 5);

		expect(mocks.get.mock.calls).toEqual([
			['/stash-boxes/matches', { query: { limit: 24, asset: 'a1' } }],
			['/stash-boxes/matches', { query: { limit: 5, asset: 'a1', state: 'answered' } }]
		]);
	});

	it('of the pile asks by place, or by the row a page starts at, in the state wanted', async () => {
		await waiting({ limit: 24, offset: 48 });
		await waiting({ limit: 24, from: 'a7:b1', near: 48 }, 'answered');

		expect(mocks.get.mock.calls.map(([, { query }]) => query)).toEqual([
			{ limit: '24', offset: '48', state: 'waiting' },
			{ limit: '24', from: 'a7:b1', near: '48', state: 'answered' }
		]);
	});
});

describe('answering them', () => {
	it('sends which matches, the rows to create and the disagreements settled, and nothing else', async () => {
		mocks.post.mockResolvedValue({ files: 2 });
		const matches = [match('a1'), match('a2')];
		const settled = toSettle(matches, {
			'a1:b1': { title: 'theirs', date: 'mine' },
			'a2:b1': { tags: 'both' },
			'a9:b1': { title: 'theirs' }
		});

		await apply(matches, [{ kind: 'tag', name: 'beach' }], settled);

		expect(mocks.post.mock.calls).toEqual([
			[
				'/stash-boxes/matches/apply',
				{
					body: {
						matches: [
							{ asset_id: 'a1', box_id: 'b1' },
							{ asset_id: 'a2', box_id: 'b1' }
						],
						create: [{ kind: 'tag', name: 'beach' }],
						settle: [
							{ asset_id: 'a1', box_id: 'b1', key: 'title', take: 'theirs' },
							{ asset_id: 'a2', box_id: 'b1', key: 'tags', take: 'both' }
						]
					}
				}
			]
		]);
	});

	it('refuses the matches by name and creates nothing', async () => {
		await refuse([match('a1', 'b2')]);

		expect(mocks.post.mock.calls).toEqual([
			[
				'/stash-boxes/matches/refuse',
				{ body: { matches: [{ asset_id: 'a1', box_id: 'b2' }], create: [] } }
			]
		]);
	});
});
