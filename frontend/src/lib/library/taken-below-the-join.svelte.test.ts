/* Something taken from this account while a wall's page is on its way, with the real client under
   the wall: only the network is stood in for, so a read joined to an older one is seen. */
import { flushSync } from 'svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('$app/state', () => ({ page: { state: {} } }));

import { WallCatchUp } from '$lib/components/wall-catch-up.svelte';
import { Grid } from '$lib/grid/grid.svelte';
import { asTheFeed, libraryChanges, TAKEN_EVERY_MS, whenChanged } from './changes.svelte';

const page = (...ids: string[]) =>
	new Response(
		JSON.stringify({
			items: ids.map((id) => ({ id, width: 100, height: 100 })),
			total: ids.length,
			total_bytes: 0,
			limit: 60,
			offset: 0,
			complete: true,
			problems: [],
			username: null,
			shuffle_width: null
		}),
		{ headers: { 'content-type': 'application/json' } }
	);

const network = globalThis.fetch;
let stop: (() => void) | undefined;
/* Each request sent, answered by the test. */
let sent: ((...ids: string[]) => void)[] = [];

beforeEach(() => {
	sent = [];
	globalThis.fetch = (() =>
		new Promise<Response>((answer) =>
			sent.push((...ids) => answer(page(...ids)))
		)) as unknown as typeof fetch;
});

afterEach(() => {
	stop?.();
	stop = undefined;
	globalThis.fetch = network;
	vi.useRealTimers();
});

const settled = () => new Promise((done) => setTimeout(done, 0));

/** A wall as a screen mounts one: its catch-up following the library's bell. */
function mounted(remember: () => void = () => undefined) {
	const grid = new Grid();
	grid.containerWidth = 1000;
	stop = $effect.root(() => {
		const current = new WallCatchUp({
			grid,
			order: { byMeaning: false, fullQuery: {} },
			source: () => grid.source,
			media: () => ({ onScreen: new Set(), rearm: () => undefined }),
			reader: { row: () => 0, still: true, waiting: false, tooMany: false, picking: () => false },
			shown: { view: { top: 0 }, height: 900 },
			remember
		} as unknown as ConstructorParameters<typeof WallCatchUp>[0]);
		whenChanged(libraryChanges, current.pace);
	});
	flushSync();
	return grid;
}

function taken() {
	asTheFeed(() => libraryChanges.taken());
	flushSync();
}

describe('something taken while a page is on its way, below the client', () => {
	it('is asked of the server again, not handed the page sent before it', async () => {
		const grid = mounted();
		void grid.loadAt({}, { at: 0 });
		expect(sent).toHaveLength(1);

		taken();
		expect(sent, 'the page asked again was the one already on its way').toHaveLength(2);

		sent[0]!('a', 'b');
		sent[1]!();
		await settled();
		expect(grid.items, 'the answer from before the taking was drawn').toHaveLength(0);
	});

	it('remembers the page that landed, for one somebody asked for', async () => {
		const remember = vi.fn();
		const grid = mounted(remember);
		void grid.loadAt({}, { at: 0 });
		taken();

		sent[0]!('a');
		await settled();
		expect(remember, 'remembered before its page landed').not.toHaveBeenCalled();
		sent[1]!('b');
		await settled();
		expect(grid.items.map((one) => one.id)).toEqual(['b']);
		expect(remember).toHaveBeenCalledTimes(1);
	});

	it('lands a page slower than the takings come', async () => {
		vi.useFakeTimers();
		const slow = TAKEN_EVERY_MS * 1.5;
		globalThis.fetch = (() =>
			new Promise<Response>((answer) => {
				const mine = sent.push(() => undefined);
				setTimeout(() => answer(page(`file-${mine}`)), slow);
			})) as unknown as typeof fetch;
		const grid = mounted();
		void grid.loadAt({}, { at: 0 });

		await vi.advanceTimersByTimeAsync(100);
		for (let ring = 0; ring < 4; ring += 1) {
			taken();
			await vi.advanceTimersByTimeAsync(TAKEN_EVERY_MS);
		}
		expect(grid.items, 'every page was dropped for the next taking').toHaveLength(1);
		// The first page is never drawn: it was sent before the first taking.
		expect(grid.items[0]!.id).not.toBe('file-1');
	});

	it('reads for a taking that came while the read for the last one was out', async () => {
		vi.useFakeTimers();
		const slow = TAKEN_EVERY_MS * 1.5;
		const sentAt: number[] = [];
		globalThis.fetch = (() =>
			new Promise<Response>((answer) => {
				sentAt.push(Date.now());
				setTimeout(() => answer(page()), slow);
			})) as unknown as typeof fetch;
		const grid = mounted();

		taken();
		await vi.advanceTimersByTimeAsync(TAKEN_EVERY_MS);
		const last = Date.now();
		taken();
		expect(sentAt, 'asked beside the read still out').toHaveLength(1);

		await vi.advanceTimersByTimeAsync(slow * 3);
		expect(grid.reading).toBe(false);
		expect(sentAt.at(-1), 'the last taking was never read for').toBeGreaterThanOrEqual(last);
	});
});
