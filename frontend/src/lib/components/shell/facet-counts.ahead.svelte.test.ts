/* The counts asked before the panel opens: once a question, and not again while it is closed. */

import { flushSync } from 'svelte';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';

const asked = vi.hoisted(() => [] as string[]);

vi.mock('$lib/api/client', () => ({
	api: {
		get: vi.fn(async (path: string, options?: { query?: Record<string, unknown> }) => {
			const facets = [options?.query?.facet ?? ''].flat().map(String);
			asked.push(`${path} ${JSON.stringify(options?.query?.starts ?? null)}`);
			const columns = facets.map((facet) => ({ facet, values: [] }));
			return path.endsWith('/columns') ? { columns } : columns[0];
		})
	}
}));
vi.mock('$lib/shell/session.svelte', () => ({ session: { isAdmin: true } }));

const { countsAhead, facetCounts, RE_ASKED_EVERY_MS } = await import('./facet-counts.svelte');
const { screenBar } = await import('./screen-bar.svelte');
const { arrivals, libraryChanges, TAKEN_EVERY_MS } = await import('$lib/library/changes.svelte');

let query = $state<Record<string, string>>({});
let count = $state(4);
let stop = () => {};

beforeEach(() => {
	vi.useFakeTimers();
	query = {};
	count = 4;
	stop = $effect.root(() => {
		$effect(() => {
			const owner = Symbol('people');
			screenBar.publish(owner, { subject: 'person', filterable: true, count });
			return () => screenBar.release(owner);
		});
		countsAhead(() => ({ query }));
	});
	flushSync();
});

afterEach(() => {
	stop();
	facetCounts.reset();
	asked.length = 0;
	vi.useRealTimers();
});

/** The questions asked since, a line each however many columns one has. */
async function questions(): Promise<string[]> {
	flushSync();
	await vi.advanceTimersByTimeAsync(0);
	return [...new Set(asked.splice(0))];
}

it('asks nothing again for an import while the panel is closed', async () => {
	expect(await questions()).toHaveLength(1);
	for (let second = 0; second < 60; second++) {
		arrivals.changed();
		libraryChanges.changed();
		// The wall read again for the same bells, and says how many it draws.
		count += 1;
		flushSync();
		await vi.advanceTimersByTimeAsync(1000);
	}
	expect(asked).toEqual([]);
});

it('asks for a new filter, and again once something is taken from this account', async () => {
	await questions();
	query = { starts: 'a' };
	expect(await questions()).toEqual(['/people/facets "a"']);
	await vi.advanceTimersByTimeAsync(TAKEN_EVERY_MS);
	libraryChanges.taken();
	expect(await questions()).toEqual(['/people/facets "a"']);
});

it("draws a closed panel's older counts as it opens, and asks for them then", async () => {
	await questions();
	libraryChanges.changed();
	await vi.advanceTimersByTimeAsync(RE_ASKED_EVERY_MS);
	expect(await questions()).toEqual([]);
	const { rememberedColumns } = await import('./facet-counts.svelte');
	const open = { noun: 'person' as const, facets: rememberedColumns('person'), query: {} };
	expect(facetCounts.answerTo(open)).toBeDefined();
	facetCounts.ask(open);
	expect(await questions()).toEqual(['/people/facets null']);
});
