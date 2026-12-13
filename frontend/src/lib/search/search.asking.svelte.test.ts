/* What the search box asks the server as somebody types: how often, for which words, and what is
 * stopped when a newer keystroke makes it useless. */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

interface Call {
	path: string;
	q: string;
	signal?: AbortSignal;
}

const sent = vi.hoisted(() => ({
	calls: [] as Call[],
	/* Holds every answer back until the test lets them go. */
	gate: null as Promise<void> | null
}));

vi.mock('$lib/api/client', () => ({
	api: {
		get: vi.fn(async (path: string, options?: { query?: { q?: string }; signal?: AbortSignal }) => {
			const q = options?.query?.q ?? '';
			sent.calls.push({ path, q, signal: options?.signal });
			if (sent.gate) await sent.gate;
			if (options?.signal?.aborted) throw new DOMException('stopped', 'AbortError');
			return {
				token: null,
				filters: [],
				matches: [{ kind: 'tag', value: q, label: q, count: 1 }],
				recent: [],
				replace_from: null,
				matched_from: null,
				for_query: q
			};
		})
	}
}));

const { SearchBox, SHORTEST_WORD, worthAsking } = await import('./search.svelte');

beforeEach(() => vi.useFakeTimers());

afterEach(() => {
	vi.useRealTimers();
	sent.calls = [];
	sent.gate = null;
});

/* A word typed a letter at a time, `gap` ms between keys, then left alone. */
async function typeWord(box: InstanceType<typeof SearchBox>, word: string, gap: number) {
	for (let at = 1; at <= word.length; at++) {
		box.suggest(word.slice(0, at));
		await vi.advanceTimersByTimeAsync(gap);
	}
	await vi.advanceTimersByTimeAsync(1000);
}

describe('which words are asked about as they are typed', () => {
	it('waits for a third letter on a bare word, and asks a field token or a finished word', () => {
		expect(SHORTEST_WORD).toBe(3);
		for (const text of ['b', 'be', '-b', '"be', 'holiday be', 'tags:beach b']) {
			expect(worthAsking(text), text).toBe(false);
		}
		for (const text of ['', 'bea', 'tags:b', 'tags:', 'be ', 'holiday bea', 'tags:beach ']) {
			expect(worthAsking(text), text).toBe(true);
		}
	});
});

describe('typing in the search box', () => {
	it('asks nothing for one or two letters, then once per pause from the third', async () => {
		const box = new SearchBox();
		await typeWord(box, 'beach', 200);
		expect(sent.calls.map((one) => one.q)).toEqual(['bea', 'beac', 'beach']);
		expect(box.suggestions.for_query).toBe('beach');
	});

	it('asks once for a word typed faster than the pause', async () => {
		const box = new SearchBox();
		await typeWord(box, 'beach', 50);
		expect(sent.calls.map((one) => one.q)).toEqual(['beach']);
	});

	it('empties the list for a short word rather than keeping the rows of an older one', async () => {
		const box = new SearchBox();
		await typeWord(box, 'beach', 200);
		box.suggest('be');
		await vi.advanceTimersByTimeAsync(1000);
		expect(sent.calls).toHaveLength(3);
		expect(box.suggestions.for_query).toBe('be');
		expect(box.rows).toEqual([]);
	});

	it('stops the answer on its way when a newer keystroke supersedes it', async () => {
		const box = new SearchBox();
		let open = () => {};
		sent.gate = new Promise((resolve) => (open = resolve));
		box.suggest('bea');
		await vi.advanceTimersByTimeAsync(200);
		expect(sent.calls).toHaveLength(1);
		box.suggest('beac');
		expect(sent.calls[0].signal?.aborted).toBe(true);
		await vi.advanceTimersByTimeAsync(200);
		expect(sent.calls[1].signal?.aborted).toBe(false);
		open();
		await vi.advanceTimersByTimeAsync(0);
		expect(box.suggestions.for_query).toBe('beac');
	});

	it('stops the answer on its way for a short word too', async () => {
		const box = new SearchBox();
		sent.gate = new Promise(() => {});
		box.suggest('bea');
		await vi.advanceTimersByTimeAsync(200);
		box.suggest('be');
		expect(sent.calls[0].signal?.aborted).toBe(true);
	});
});
