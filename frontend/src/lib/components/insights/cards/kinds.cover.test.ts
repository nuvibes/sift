/* The two reads a year's deck makes beside its recap, and keeping its lists as Collections. */
import { afterEach, describe, expect, it, vi } from 'vitest';
import { keepAsCollections, readKeep, readSession, type KeptList } from './kinds';

const mocks = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));

vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get: mocks.get, post: mocks.post }
}));

afterEach(() => vi.resetAllMocks());

const list = (key: string, over: Partial<KeptList> = {}): KeptList => ({
	key,
	name: `the ${key} list`,
	asset_ids: [`${key}-1`, `${key}-2`],
	kept: null,
	ticked: true,
	...over
});

it('reads the longest session and the lists to keep of the one recap it is given', async () => {
	mocks.get.mockImplementation(async (path: string) => ({ path }));

	expect(await readSession('y/2026')).toEqual({ path: '/insights/recaps/y%2F2026/session' });
	expect(await readKeep('y/2026')).toEqual({ path: '/insights/recaps/y%2F2026/keep' });
});

describe('keeping lists as Collections', () => {
	it('creates each one, fills it, and answers them by the names they were given', async () => {
		mocks.post.mockImplementation(async (path: string, { body }: { body: { name?: string } }) =>
			path === '/collections' ? { id: `made/${body.name?.split(' ')[1]}`, name: body.name } : {}
		);

		const kept = await keepAsCollections([list('top'), list('new')]);

		expect(kept).toEqual([
			{ id: 'made/top', name: 'the top list' },
			{ id: 'made/new', name: 'the new list' }
		]);
		expect(mocks.post.mock.calls).toEqual([
			['/collections', { body: { name: 'the top list' } }],
			['/collections/made%2Ftop/items', { body: { asset_ids: ['top-1', 'top-2'], action: 'add' } }],
			['/collections', { body: { name: 'the new list' } }],
			['/collections/made%2Fnew/items', { body: { asset_ids: ['new-1', 'new-2'], action: 'add' } }]
		]);
	});

	it('leaves alone a list that is kept already', async () => {
		expect(await keepAsCollections([list('top', { kept: 'c1' })])).toEqual([]);
		expect(mocks.post).not.toHaveBeenCalled();
	});

	it('goes no further once one is refused, and says so to whoever asked', async () => {
		mocks.post.mockRejectedValue(new Error('no'));

		await expect(keepAsCollections([list('top'), list('new')])).rejects.toThrow('no');

		expect(mocks.post).toHaveBeenCalledTimes(1);
	});
});
