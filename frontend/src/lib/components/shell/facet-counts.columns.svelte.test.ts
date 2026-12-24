/* The columns of a wall of files asked together: one request per set of columns that share their
 * own question, mapped back by name, and stopped when a newer question supersedes it. */

import { afterEach, describe, expect, it, vi } from 'vitest';

interface Call {
	path: string;
	query: Record<string, unknown>;
	signal?: AbortSignal;
}

const sent = vi.hoisted(() => ({
	calls: [] as Call[],
	/* Holds every answer back until the test lets them go. */
	gate: null as Promise<void> | null,
	/* The columns whose request is refused. */
	refused: [] as string[],
	/* The name a column is answered under, where the server spells it otherwise. */
	answeredAs: {} as Record<string, string>
}));

vi.mock('$lib/api/client', () => ({
	api: {
		get: vi.fn(
			async (path: string, options?: { query?: Record<string, unknown>; signal?: AbortSignal }) => {
				const query = options?.query ?? {};
				sent.calls.push({ path, query, signal: options?.signal });
				/* Stopped as `fetch` is: immediately, without waiting for the answer. */
				const stopped = new Promise<never>((_, refuse) =>
					options?.signal?.addEventListener('abort', () =>
						refuse(new DOMException('stopped', 'AbortError'))
					)
				);
				if (sent.gate) await Promise.race([sent.gate, stopped]);
				const facets = [query.facet ?? ''].flat().map(String);
				if (facets.some((facet) => sent.refused.includes(facet))) throw new Error('refused');
				const columns = facets.map((facet) => ({
					facet: sent.answeredAs[facet] ?? facet,
					values: [{ value: `${facet}-value`, count: 3, label: null }]
				}));
				return path.endsWith('/columns') ? { columns } : columns[0];
			}
		)
	}
}));
vi.mock('$lib/shell/session.svelte', () => ({ session: { isAdmin: true } }));

import type { FacetQuestion } from './facet-counts.svelte';

const { FacetCountStore, columnGroups, RE_ASKED_EVERY_MS } = await import('./facet-counts.svelte');

const settle = () => new Promise((done) => setTimeout(done, 0));

const FIVE = ['media', 'tags', 'people', 'sites', 'collections'];

const question = (query: Record<string, string> = {}, facets = FIVE): FacetQuestion => ({
	noun: 'asset',
	facets,
	query,
	within: {}
});

afterEach(() => {
	sent.calls = [];
	sent.gate = null;
	sent.refused = [];
	sent.answeredAs = {};
});

describe('asked together', () => {
	it('asks five columns sharing a question in one request', async () => {
		const store = new FacetCountStore();
		store.ask(question());
		await settle();
		expect(sent.calls).toHaveLength(1);
		expect(sent.calls[0].path).toBe('/assets/facets/columns');
		expect(sent.calls[0].query).toEqual({ facet: FIVE, limit: 200 });
		const answer = store.answerTo(question());
		for (const facet of FIVE) expect(answer?.[facet]?.[0]?.value).toBe(`${facet}-value`);
	});

	it('asks in two requests when a column leaves its own pick out of the question', async () => {
		const store = new FacetCountStore();
		const asked = question({ media: 'video' });
		expect(columnGroups(asked)).toEqual([['media'], ['tags', 'people', 'sites', 'collections']]);
		store.ask(asked);
		await settle();
		expect(sent.calls.map((one) => one.query)).toEqual([
			{ facet: ['media'], limit: 200 },
			{ media: 'video', facet: ['tags', 'people', 'sites', 'collections'], limit: 200 }
		]);
		expect(store.answerTo(asked)?.tags?.[0]?.count).toBe(3);
	});

	it('maps a column answered under another name back to the name it was asked under', async () => {
		sent.answeredAs = { folder: 'in' };
		const store = new FacetCountStore();
		const asked = question({}, ['folder', 'tags']);
		store.ask(asked);
		await settle();
		expect(store.answerTo(asked)?.folder?.[0]?.value).toBe('folder-value');
		expect(store.answerTo(asked)?.tags?.[0]?.value).toBe('tags-value');
	});

	it('says which columns were refused, holds none of them as empty, and keeps the other group', async () => {
		sent.refused = ['media'];
		const store = new FacetCountStore();
		const asked = question({ media: 'video' });
		store.ask(asked);
		await settle();
		const answer = store.answerTo(asked);
		expect(answer?.media).toBeUndefined();
		expect(store.failedOf(asked)).toEqual(['media']);
		expect(answer?.tags?.[0]?.count).toBe(3);
	});

	it('asks a refused question again when it is next asked, and a whole answer once', async () => {
		vi.useFakeTimers();
		try {
			sent.refused = ['tags'];
			const store = new FacetCountStore();
			store.ask(question());
			await vi.advanceTimersByTimeAsync(0);
			expect(store.failedOf(question())).toEqual(FIVE);
			sent.refused = [];
			store.ask(question());
			await vi.advanceTimersByTimeAsync(RE_ASKED_EVERY_MS);
			expect(store.failedOf(question())).toEqual([]);
			expect(store.answerTo(question())?.tags?.[0]?.count).toBe(3);
			store.ask(question());
			await vi.advanceTimersByTimeAsync(RE_ASKED_EVERY_MS);
			expect(sent.calls).toHaveLength(2);
		} finally {
			vi.useRealTimers();
		}
	});

	it('asks another noun one column at a time', async () => {
		const store = new FacetCountStore();
		const asked: FacetQuestion = { noun: 'person', facets: ['gender', 'hair'], query: {} };
		store.ask(asked);
		await settle();
		expect(sent.calls.map((one) => one.path)).toEqual(['/people/facets', '/people/facets']);
		expect(store.answerTo(asked)?.hair?.[0]?.value).toBe('hair-value');
	});
});

describe('superseded', () => {
	it('stops the request out when a newer question asks the same columns', async () => {
		const store = new FacetCountStore();
		let open = () => {};
		sent.gate = new Promise((resolve) => (open = resolve));
		store.ask(question());
		expect(sent.calls).toHaveLength(1);
		store.ask(question({ media: 'video' }));
		expect(sent.calls[0].signal?.aborted).toBe(true);
		/* The newer question is asked immediately, not once the older answer lands. */
		await settle();
		expect(sent.calls).toHaveLength(3);
		open();
		await settle();
		await settle();
		expect(store.answerTo(question())).toBeUndefined();
		expect(store.answerTo(question({ media: 'video' }))?.tags?.[0]?.count).toBe(3);
		expect(sent.calls.slice(1).every((one) => one.signal?.aborted === false)).toBe(true);
	});

	it('leaves the request out alone for a question about other columns', () => {
		const store = new FacetCountStore();
		sent.gate = new Promise(() => {});
		store.ask(question());
		store.ask(question({}, ['tags', 'media', 'people', 'sites', 'collections']));
		expect(sent.calls[0].signal?.aborted).toBe(false);
		store.reset();
	});
});
