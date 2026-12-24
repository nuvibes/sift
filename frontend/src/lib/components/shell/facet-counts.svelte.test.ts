/* The facet counts held for the tab: asked once a question, coalesced, refreshed in place. */

import { afterEach, describe, expect, it, vi } from 'vitest';

const sent = vi.hoisted(() => ({
	asked: [] as string[],
	/* Holds every answer back until the test lets them go. */
	gate: null as Promise<void> | null,
	count: 7
}));

vi.mock('$lib/api/client', () => ({
	api: {
		/* One entry per column, whether asked alone or several to a request. */
		get: vi.fn(async (path: string, options?: { query?: Record<string, unknown> }) => {
			const facets = [options?.query?.facet ?? ''].flat().map(String);
			for (const facet of facets) {
				sent.asked.push(`${facet}:${JSON.stringify(options?.query?.media ?? null)}`);
			}
			if (sent.gate) await sent.gate;
			if (facets.includes('broken')) throw new Error('refused');
			const columns = facets.map((facet) => ({
				facet,
				values: [{ value: 'video', count: sent.count }]
			}));
			return path.endsWith('/columns') ? { columns } : columns[0];
		})
	}
}));
vi.mock('$lib/shell/session.svelte', () => ({ session: { isAdmin: true } }));

import type { FacetQuestion } from './facet-counts.svelte';

const { FacetCountStore, columnQuery, rememberedColumns, columnsKey, RE_ASKED_EVERY_MS } =
	await import('./facet-counts.svelte');
const { libraryChanges } = await import('$lib/library/changes.svelte');
const { vault } = await import('$lib/shell/vault.svelte');

const settle = () => new Promise((done) => setTimeout(done, 0));

function held() {
	let open = () => {};
	sent.gate = new Promise((resolve) => (open = resolve));
	return () => {
		sent.gate = null;
		open();
	};
}

const question = (media?: string): FacetQuestion => ({
	noun: 'asset' as const,
	facets: ['media', 'tags'],
	query: media ? { media } : {},
	within: {}
});

afterEach(() => {
	sent.asked = [];
	sent.gate = null;
	sent.count = 7;
	localStorage.clear();
});

describe('asking', () => {
	it('asks each column once for a question, however often it is asked', async () => {
		const store = new FacetCountStore();
		store.ask(question());
		store.ask(question());
		await settle();
		store.ask(question());
		await settle();
		expect(sent.asked).toEqual(['media:null', 'tags:null']);
		expect(store.answerTo(question())?.media?.[0]?.count).toBe(7);
	});

	it('keeps one batch out and only the newest question waiting behind it', async () => {
		const store = new FacetCountStore();
		const open = held();
		store.ask(question());
		store.ask(question('video'));
		store.ask(question('image'));
		open();
		await settle();
		await settle();
		expect(sent.asked).toEqual(['media:null', 'tags:null', 'media:null', 'tags:"image"']);
		expect(store.answerTo(question('video'))).toBeUndefined();
		expect(store.answerTo(question('image'))).toBeDefined();
	});

	it('draws nothing for a question never asked, and names the column of one refused', async () => {
		const store = new FacetCountStore();
		expect(store.answerTo(question())).toBeUndefined();
		store.ask({ ...question(), facets: ['broken'] });
		store.ask({ ...question(), facets: [] });
		await settle();
		expect(store.answerTo({ ...question(), facets: ['broken'] })).toEqual({});
		expect(store.failedOf({ ...question(), facets: ['broken'] })).toEqual(['broken']);
		expect(store.failedOf(question())).toEqual([]);
	});
});

describe('the live feed', () => {
	it('re-asks on a bell and keeps the old numbers drawn until the new ones land', async () => {
		vi.useFakeTimers();
		try {
			const store = new FacetCountStore();
			store.ask(question());
			await vi.advanceTimersByTimeAsync(0);
			sent.count = 9;
			libraryChanges.generation += 1;
			const open = held();
			store.ask(question());
			await vi.advanceTimersByTimeAsync(RE_ASKED_EVERY_MS);
			expect(store.answerTo(question())?.media?.[0]?.count).toBe(7);
			open();
			await vi.advanceTimersByTimeAsync(0);
			expect(store.answerTo(question())?.media?.[0]?.count).toBe(9);
		} finally {
			vi.useRealTimers();
		}
	});

	it('bells within ten seconds of an answer ask once more, at the end of the ten', async () => {
		vi.useFakeTimers();
		try {
			const store = new FacetCountStore();
			store.ask(question());
			await vi.advanceTimersByTimeAsync(0);
			expect(sent.asked).toEqual(['media:null', 'tags:null']);
			for (let bell = 0; bell < 5; bell++) {
				libraryChanges.generation += 1;
				store.ask(question());
				await vi.advanceTimersByTimeAsync(1000);
			}
			expect(sent.asked).toHaveLength(2);
			await vi.advanceTimersByTimeAsync(RE_ASKED_EVERY_MS);
			expect(sent.asked).toHaveLength(4);
			libraryChanges.generation += 1;
			store.ask(question());
			await vi.advanceTimersByTimeAsync(0);
			expect(sent.asked).toHaveLength(4);
			store.reset();
		} finally {
			vi.useRealTimers();
		}
	});

	it('asks again within a second for something taken, a bell waiting or not', async () => {
		vi.useFakeTimers();
		try {
			const store = new FacetCountStore();
			store.ask(question());
			await vi.advanceTimersByTimeAsync(0);
			libraryChanges.changed();
			store.ask(question());
			await vi.advanceTimersByTimeAsync(500);
			libraryChanges.taken();
			store.ask(question());
			await vi.advanceTimersByTimeAsync(499);
			expect(sent.asked).toHaveLength(2);
			await vi.advanceTimersByTimeAsync(1);
			expect(sent.asked).toHaveLength(4);
			// The ordinary window after it.
			libraryChanges.changed();
			store.ask(question());
			await vi.advanceTimersByTimeAsync(RE_ASKED_EVERY_MS - 1);
			expect(sent.asked).toHaveLength(4);
			await vi.advanceTimersByTimeAsync(1);
			expect(sent.asked).toHaveLength(6);
			store.reset();
		} finally {
			vi.useRealTimers();
		}
	});

	it('never draws counts taken with the vault open once it has locked', async () => {
		const store = new FacetCountStore();
		store.ask(question());
		await settle();
		vault.generation += 1;
		expect(store.answerTo(question())).toBeUndefined();
	});
});

describe('the columns', () => {
	it('opens on the remembered columns, refusing what the noun does not offer', () => {
		expect(rememberedColumns('asset')).toHaveLength(5);
		localStorage.setItem(columnsKey('asset'), 'nonsense,rating,rating');
		const columns = rememberedColumns('asset');
		expect(columns[0]).toBe('rating');
		expect(columns).toHaveLength(5);
		expect(new Set(columns).size).toBe(5);
	});

	it("counts a column without its own pick, within the target's", () => {
		expect(
			columnQuery(
				{ noun: 'asset', facets: [], query: { media: 'video', tags: 'a' }, within: { tags: 'b' } },
				'media'
			)
		).toEqual({ tags: ['a', 'b'] });
	});
});
