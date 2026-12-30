/* Something taken from this account while a wall's page is on its way: the answer coming was read
   before it, so the page is asked for again and the first answer is never drawn. */
import { flushSync } from 'svelte';
import { afterEach, describe, expect, it, vi } from 'vitest';

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock('$app/state', () => ({ page: { state: {} } }));
vi.mock('$lib/api/client', async (original) => ({
	...(await original<typeof import('$lib/api/client')>()),
	api: { get }
}));

import { WallCatchUp } from '$lib/components/wall-catch-up.svelte';
import { EntitySubject } from '$lib/entity/subject.svelte';
import { Grid } from '$lib/grid/grid.svelte';
import { asTheFeed, libraryChanges, RE_ASKED_EVERY_MS, whenChanged } from './changes.svelte';

const file = (id: string) => ({ id, width: 100, height: 100 });
const answer = (...ids: string[]) => ({
	items: ids.map(file),
	total: ids.length,
	total_bytes: 0,
	limit: 60,
	offset: 0,
	complete: true,
	problems: [],
	username: null,
	shuffle_width: null
});

let stop: (() => void) | undefined;
afterEach(() => {
	stop?.();
	stop = undefined;
	get.mockReset();
	vi.useRealTimers();
});

/** The answers asked for, handed over by the test. */
function pending<T>() {
	const out: ((value: T) => void)[] = [];
	return { out, ask: () => new Promise<T>((settle) => out.push(settle)) };
}

const settled = () => new Promise((done) => setTimeout(done, 0));

/** A wall as a screen mounts one: its catch-up following the library's bell. */
function mounted() {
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
			remember: () => undefined
		} as unknown as ConstructorParameters<typeof WallCatchUp>[0]);
		whenChanged(libraryChanges, current.pace);
	});
	flushSync();
	return grid;
}

function ring(...rings: ('changed' | 'taken')[]) {
	asTheFeed(() => {
		for (const one of rings) libraryChanges[one]();
	});
	flushSync();
}

describe('something taken while a page is on its way', () => {
	it.each([true, false])('is read for now, the first answer dropped (quiet: %s)', async (quiet) => {
		const { out, ask } = pending<ReturnType<typeof answer>>();
		get.mockImplementation(ask);
		const grid = mounted();
		if (quiet) {
			void grid.loadAt({}, { at: 0 });
			out[0]!(answer('a', 'b'));
			await settled();
			flushSync();
			out.splice(0);
			get.mockClear();
		}
		void grid.loadAt({}, { at: 0 }, { quiet });
		expect(out).toHaveLength(1);

		ring('changed', 'taken');
		expect(out, 'the read waited for the one still out').toHaveLength(2);

		out[1]!(answer());
		await settled();
		expect(grid.items).toHaveLength(0);
		expect(grid.reading).toBe(false);
		out[0]!(answer('a', 'b'));
		await settled();
		expect(grid.items, 'the answer from before the taking was drawn').toHaveLength(0);
	});

	it("is read for now on a collection's page, which re-reads its own grid", async () => {
		const { out, ask } = pending<ReturnType<typeof answer>>();
		get.mockImplementation(ask);
		const grid = new Grid();
		grid.containerWidth = 1000;
		void grid.loadAt({}, { at: 0 });
		void grid.reread({}, true);
		expect(out).toHaveLength(2);
		out[0]!(answer('a', 'b'));
		out[1]!(answer());
		await settled();
		expect(grid.items).toHaveLength(0);
		expect(grid.reading).toBe(false);
	});

	it('leaves a plain bell to wait for the page on its way', async () => {
		const { out, ask } = pending<ReturnType<typeof answer>>();
		get.mockImplementation(ask);
		const grid = mounted();
		void grid.loadAt({}, { at: 0 });
		ring('changed');
		expect(out).toHaveLength(1);
		out[0]!(answer('a'));
		await settled();
		expect(grid.items).toHaveLength(1);
	});
});

describe("a page's own row, read slower than the bells come", () => {
	it('lands, and a taking is read beside it', async () => {
		vi.useFakeTimers();
		const { out, ask } = pending<{ id: string; name: string }>();
		const subject = new EntitySubject<{ id: string; name: string }>(ask);
		stop = $effect.root(() => subject.follow(() => 'one'));
		flushSync();
		out[0]!({ id: 'one', name: 'First' });
		await vi.advanceTimersByTimeAsync(0);
		vi.advanceTimersByTime(RE_ASKED_EVERY_MS);
		ring('changed');
		expect(out).toHaveLength(2);

		await vi.advanceTimersByTimeAsync(RE_ASKED_EVERY_MS + 1);
		ring('changed');
		expect(out, 'a bell asked again and dropped the answer on its way').toHaveLength(2);
		ring('taken');
		expect(out).toHaveLength(3);
		out[2]!({ id: 'one', name: 'After' });
		out[1]!({ id: 'one', name: 'Before' });
		await vi.advanceTimersByTimeAsync(0);
		expect(subject.value?.name).toBe('After');
	});
});
