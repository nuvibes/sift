/* A page whose remainder moved while it was asked for, the pager's presses, and a wall whose read
 * failed. */
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { PageAsk } from './anchor';
import { CardPaging, fillHeld, type HeldWall, type Page } from './cards.svelte';

afterEach(() => {
	vi.restoreAllMocks();
	vi.unstubAllGlobals();
	document.body.innerHTML = '';
});

/** A wall of 100 by 100 cards in a scrolling box of this size, measured once. */
function measured(paging: CardPaging, width: number, height: number): void {
	const box = document.body.appendChild(document.createElement('div'));
	box.style.overflowY = 'auto';
	const wall = box.appendChild(document.createElement('div'));
	const card = wall.appendChild(document.createElement('div'));
	Object.defineProperty(box, 'clientWidth', { value: width });
	vi.spyOn(box, 'getBoundingClientRect').mockReturnValue(new DOMRect(0, 0, width, height));
	vi.spyOn(card, 'getBoundingClientRect').mockReturnValue(new DOMRect(0, 0, 100, 100));
	paging.cards(wall)();
}

const read = (answer: Page<number>) => answer;
const run = (from: number, count: number) => Array.from({ length: count }, (_, at) => from + at);

describe('a window that grew', () => {
	it('reads the whole page again when the list moved under the rows it held', async () => {
		const paging = new CardPaging(4);
		const asked: PageAsk[] = [];
		let moved = false;
		const ask = async (query: PageAsk): Promise<Page<number>> => {
			asked.push(query);
			const offset = 'offset' in query ? (query.offset ?? 0) : 0;
			if (offset > 0) {
				moved = true;
				return { rows: run(50, 2), total: 40, offset: offset - 1 };
			}
			return { rows: run(moved ? 200 : 100, query.limit), total: 40, offset: 0 };
		};
		let rows = (await paging.fill('', () => [], ask, read))!.rows;
		expect(rows).toEqual([100, 101, 102, 103]);
		measured(paging, 300, 200);
		const size = paging.size;
		expect(size).toBeGreaterThan(4);

		rows = (await paging.fill('', () => rows, ask, read))!.rows;

		expect(asked).toEqual([
			{ limit: 4, offset: 0 },
			{ limit: size - 4, offset: 4 },
			{ limit: size, offset: 0 }
		]);
		expect(rows).toEqual(run(200, size));
	});
});

describe('the pager of a wall', () => {
	const pager = (paging: CardPaging) => paging.asPager(10, 95, 'people');

	it('says where the page starts, how much of the list it shows, and of what', () => {
		const paging = new CardPaging(10);
		paging.goTo(20, 95);

		expect(pager(paging)).toMatchObject({ offset: 20, shown: 10, total: 95, noun: 'people' });
	});

	it('goes a page either way, to either end, and to the row that was typed', () => {
		const paging = new CardPaging(10);

		pager(paging).onnext();
		expect(paging.offset).toBe(10);
		pager(paging).onlast();
		expect(paging.offset).toBe(90);
		pager(paging).onprevious();
		expect(paging.offset).toBe(80);
		pager(paging).onfirst();
		expect(paging.offset).toBe(0);
		pager(paging).onjump?.(35);
		expect(paging.offset).toBe(34);
	});

	it('stays inside the list', () => {
		const paging = new CardPaging(10);

		pager(paging).onprevious();
		expect(paging.offset).toBe(0);
		pager(paging).onjump?.(500);
		expect(paging.offset).toBe(94);
	});
});

describe('a wall whose read failed', () => {
	const held = (): HeldWall<number> => ({
		items: [1, 2],
		total: 2,
		at: 0,
		loaded: true,
		loading: false,
		failed: false,
		failure: null
	});

	it('says so and why, keeps the rows it had, and has stopped loading', async () => {
		const store = held();
		let during: boolean | null = null;
		const why = new Error('no');
		const ask = async (): Promise<Page<number>> => {
			during = store.loading;
			throw why;
		};

		await fillHeld(store, new CardPaging(10), '', ask, read, () => true);

		expect(during).toBe(true);
		expect(store).toEqual({ ...held(), failed: true, failure: why });
		expect(store.failure).toBe(why);
	});

	it('says nothing once the wall has moved on to another question', async () => {
		const store = held();
		const ask = (): Promise<Page<number>> => Promise.reject(new Error('no'));

		await fillHeld(store, new CardPaging(10), '', ask, read, () => false);

		expect(store.failed).toBe(false);
	});
});
