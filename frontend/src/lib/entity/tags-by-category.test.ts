/* The tags wall grouped by category: one list to page through, taken out of the server's lists. */
import { beforeEach, describe, expect, it, vi } from 'vitest';

const server = vi.hoisted(() => ({
	tags: [] as { id: string; category: string | null }[],
	asked: [] as [string, Record<string, unknown>][]
}));
vi.mock('$lib/api/client', () => ({
	api: {
		get: vi.fn(async (path: string, { query }: { query: Record<string, unknown> }) => {
			server.asked.push([path, query]);
			if (path === '/tags/facets') {
				const held = new Map<string, number>();
				for (const { category } of server.tags)
					if (category) held.set(category, (held.get(category) ?? 0) + 1);
				return { values: [...held].map(([value, count]) => ({ value, count, label: null })) };
			}
			const picks = (query.category as string[] | undefined) ?? [];
			const wanted = picks.filter((one) => !one.startsWith('-'));
			const listed = server.tags.filter((tag) =>
				wanted.length > 0
					? wanted.includes(`"${tag.category}"`)
					: !picks.includes(`-"${tag.category}"`)
			);
			const from = Number(query.offset);
			return {
				items: listed.slice(from, from + Number(query.limit)),
				total: listed.length,
				offset: from
			};
		})
	}
}));

import { NO_CATEGORY, pageByCategory } from './tags-by-category';

const QUESTION = { prefix: '', sort: 'largest' };
const read = async (limit: number, offset: number) => {
	const page = await pageByCategory(QUESTION, { limit, offset });
	return { ...page, items: page.items.map((tag) => `${tag.category_group}: ${tag.id}`) };
};

beforeEach(() => {
	server.asked = [];
	server.tags = [
		{ id: 'loose', category: null },
		{ id: 'dress', category: 'CLOTHING' },
		{ id: 'jump', category: 'ACTION' },
		{ id: 'hat', category: 'CLOTHING' },
		{ id: 'run', category: 'ACTION' }
	];
});

describe('a page of tags by category', () => {
	it('takes the categories by name, and the tags with none after them', async () => {
		expect(await read(10, 0)).toEqual({
			items: [
				'Action: jump',
				'Action: run',
				'Clothing: dress',
				'Clothing: hat',
				`${NO_CATEGORY}: loose`
			],
			total: 5,
			offset: 0
		});
	});

	it('takes only the categories a page falls in', async () => {
		expect((await read(2, 1)).items).toEqual(['Action: run', 'Clothing: dress']);
		const lists = server.asked.filter(([, query]) => query.category);
		expect(lists.map(([, query]) => [query.category, query.offset, query.limit])).toEqual([
			[['"ACTION"'], 1, 1],
			[['"CLOTHING"'], 0, 1]
		]);
	});

	it("opens an address's row at the place it had", async () => {
		const page = await pageByCategory(QUESTION, { limit: 2, from: 'hat', near: 3 });
		expect([page.offset, page.items.map((tag) => tag.id)]).toEqual([3, ['hat', 'loose']]);
		expect((await pageByCategory(QUESTION, { limit: 1, from: 'hat' })).offset).toBe(0);
	});

	it('is the plain list where no tag has a category', async () => {
		server.tags = [{ id: 'loose', category: null }];
		const page = await pageByCategory(QUESTION, { limit: 5, offset: 0 });
		expect(page).toEqual({ items: [{ id: 'loose', category: null }], total: 1, offset: 0 });
	});
});
