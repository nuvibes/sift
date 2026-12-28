/* Where a letter begins: a row the wall's own list names, and the place it says that row has. */
import { beforeEach, describe, expect, it, vi } from 'vitest';

const server = vi.hoisted(() => ({
	names: [] as { id: string; pinned?: boolean }[],
	asked: [] as Record<string, unknown>[]
}));
vi.mock('$lib/api/client', () => ({
	api: {
		get: vi.fn(async (_path: string, { query }: { query: Record<string, unknown> }) => {
			server.asked.push(query);
			if ('from' in query)
				return { items: [], offset: server.names.findIndex((one) => one.id === query.from) };
			const starts = String(query.prefix).toLowerCase();
			return { items: server.names.filter((one) => one.id.startsWith(starts)), offset: 0 };
		})
	}
}));

import { firstOfLetter, isNameOrder } from './first-of-letter';

beforeEach(() => {
	server.asked = [];
	server.names = [{ id: 'birch', pinned: true }, { id: 'ash' }, { id: 'beech' }, { id: 'oak' }];
});

const first = (letter: string, sort: 'name_az' | 'name_za' = 'name_az') =>
	firstOfLetter('/tags', { fav: ['yes'] }, sort, letter);

describe('the first of a letter', () => {
	it('is the first name under it that no pin moved, within the filters', async () => {
		expect(await first('B')).toBe(2);
		expect(server.asked).toEqual([
			{ fav: ['yes'], prefix: 'B', sort: 'name_az', limit: 50, offset: 0 },
			{ fav: ['yes'], sort: 'name_az', limit: 1, from: 'beech' }
		]);
	});

	it('is the next letter that has a name, the way the order runs', async () => {
		expect(await first('C')).toBe(3);
		expect(await first('P')).toBeNull();
		server.names = [{ id: 'oak' }, { id: 'beech' }, { id: 'ash' }];
		expect(await first('N', 'name_za')).toBe(1);
	});

	it('is the end the numbers stand at, asking nothing', async () => {
		expect([await first('#'), await first('#', 'name_za')]).toEqual([0, null]);
		expect(server.asked).toEqual([]);
	});

	it('is asked only of an order by name', () => {
		expect(['name_az', 'name_za', 'largest'].map(isNameOrder)).toEqual([true, true, false]);
	});
});
