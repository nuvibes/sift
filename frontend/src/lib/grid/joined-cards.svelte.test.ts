import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, tick, untrack } from 'svelte';
import type { PageAsk } from './anchor';
import { CardPaging, fillHeld, forgetMeasurements, type HeldWall } from './cards.svelte';
import { Reads } from './reads';
import { BETWEEN_CARDS } from './joined-cards.svelte';
import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import { pageScroll, scrollingBody } from '$lib/components/shell/page-scroll';

const [SCREEN, TALL, ACROSS, HEADER, PAGE] = [400, 100, 2, 50, 32];

let stop: () => void;
let list: string[];
let asks: PageAsk[];
let refusing: boolean;
let area: HTMLElement;
let wall: HTMLElement;
let paging: CardPaging;
let store: HeldWall<string>;
let question: () => string;
let ask: (next: string) => void;
let resized: (() => void)[];
let release: () => void;
let reads: Reads;
let answering: Promise<void>;

function boxOf(element: HTMLElement): DOMRect {
	if (element === area) return new DOMRect(0, 0, 400, SCREEN);
	const top = HEADER - area.scrollTop;
	if (element === wall) {
		const rows = Math.ceil(wall.querySelectorAll('.card').length / ACROSS);
		return new DOMRect(0, top, 400, rows * TALL);
	}
	const index = [...wall.querySelectorAll('.card')].indexOf(element);
	return new DOMRect((index % ACROSS) * 200, top + Math.floor(index / ACROSS) * TALL, 200, TALL);
}

async function settled() {
	for (let round = 0; round < 12; round += 1) {
		await tick();
		flushSync();
		await new Promise((done) => setTimeout(done, 0));
	}
}

function draw(rows: readonly string[]) {
	const had = new Map(
		[...wall.querySelectorAll<HTMLElement>('.card')].map((one) => [one.textContent, one])
	);
	const heading = document.createElement('div');
	heading.setAttribute(BETWEEN_CARDS, '');
	wall.replaceChildren(
		heading,
		...rows.map((row) => {
			const kept = had.get(row);
			if (kept) return kept;
			const card = document.createElement('div');
			card.className = 'card';
			card.textContent = row;
			return card;
		})
	);
}

beforeEach(() => {
	list = Array.from({ length: 100 }, (_, at) => `row-${at}`);
	[asks, refusing, resized] = [[], false, []];
	phoneWidth.yes = true;
	[reads, answering] = [new Reads(), Promise.resolve()];
	vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function (
		this: HTMLElement
	) {
		return boxOf(this);
	});
	vi.stubGlobal(
		'ResizeObserver',
		class {
			constructor(callback: () => void) {
				resized.push(callback);
			}
			observe() {}
			disconnect() {}
		}
	);
	area = document.createElement('div');
	area.style.overflowY = 'auto';
	Object.defineProperty(area, 'clientHeight', { value: SCREEN });
	Object.defineProperty(area, 'clientWidth', { value: 400 });
	wall = document.createElement('div');
	wall.style.rowGap = '0px';
	area.append(wall);
	document.body.append(area);
	release = scrollingBody(area);
});

afterEach(() => {
	stop();
	release();
	area.remove();
	forgetMeasurements();
	phoneWidth.yes = false;
	vi.restoreAllMocks();
	vi.unstubAllGlobals();
});

async function open(before?: (paging: CardPaging) => void) {
	stop = $effect.root(() => {
		let asked = $state('all');
		question = () => asked;
		ask = (next) => (asked = next);
		const held = $state({
			items: [] as string[],
			total: 0,
			at: 0,
			loaded: false,
			loading: false,
			failed: false,
			failure: null as unknown
		});
		store = held;
		paging = new CardPaging(PAGE, null, true);
		before?.(paging);
		$effect(() => {
			void [paging.offset, paging.size, question()];
			untrack(() => void fillAgain());
		});
		$effect(() => draw(held.items));
		$effect(() => paging.cards(wall));
	});
	await settled();
	for (const laid of resized) laid();
	await settled();
}

function fillAgain(): Promise<void> {
	return fillHeld(
		store,
		paging,
		question(),
		async (query: PageAsk) => {
			asks.push(query);
			if (refusing) throw new Error('not answering');
			const offset = 'from' in query ? list.indexOf(query.from) : query.offset;
			const answer = { rows: list.slice(offset, offset + query.limit), total: list.length, offset };
			await answering;
			return answer;
		},
		(answer) => answer,
		reads.begin()
	);
}

async function scrollTo(top: number) {
	area.scrollTop = top;
	area.dispatchEvent(new Event('scroll'));
	await settled();
}

const rested = () => new Promise((done) => setTimeout(done, 260)).then(settled);
const yOf = (row: string) => {
	const card = [...wall.querySelectorAll<HTMLElement>('.card')].find(
		(one) => one.textContent === row
	);
	return card ? boxOf(card).top : null;
};

describe('a joined wall of cards', () => {
	it('joins the rows after as the end comes near, asking only for them', async () => {
		await open();
		expect(asks).toEqual([{ limit: PAGE, offset: 0 }]);
		expect(store.items).toHaveLength(PAGE);
		expect(paging.said(PAGE)).toEqual({ joined: true, offset: 0, shown: 8 });

		await scrollTo(HEADER + 800);
		expect(store.items).toEqual(list.slice(0, store.items.length));
		expect(store.items.length).toBeGreaterThan(PAGE);
		expect(asks[1]).toEqual({ limit: PAGE, offset: PAGE });
		expect(paging.said(0).offset).toBe(16);
	});

	it('keeps a write that overtook the next rows, and its place', async () => {
		await open();
		let answer = () => {};
		answering = new Promise((done) => (answer = done));
		await scrollTo(HEADER + 800);
		expect(store.items).toHaveLength(PAGE);

		reads.wrote();
		list = ['written', ...list.slice(1)];
		store.items = ['written', ...store.items.slice(1)];
		answer();
		await settled();

		expect(store.items.length).toBeGreaterThan(PAGE);
		expect(store.items).toEqual(list.slice(0, store.items.length));
		expect([store.loading, area.scrollTop]).toEqual([false, HEADER + 800]);
	});

	it('stops at the end of the list', async () => {
		list = list.slice(0, 40);
		await open();
		await scrollTo(HEADER + 600);
		expect(store.items).toEqual(list);
		expect(asks).toHaveLength(2);
	});

	it('goes to a position, and joins the rows before it without moving it', async () => {
		await open();
		asks = [];
		paging.goTo(61);
		await settled();
		expect(asks[0]).toEqual({ limit: PAGE, offset: 60 });
		expect(yOf('row-60')).toBe(0);
		expect(paging.offset).toBeLessThan(60);
		expect(store.items).toEqual(list.slice(paging.offset, paging.offset + store.items.length));
		expect(paging.said(0)).toEqual({ joined: true, offset: 60, shown: 8 });

		await scrollTo(0);
		await scrollTo(0);
		expect(paging.offset).toBe(0);
		expect(store.items[0]).toBe('row-0');
	});

	it('comes back to where it is when asked for the place it holds', async () => {
		list = list.slice(0, 10);
		await open();
		await scrollTo(200);
		paging.goTo(0);
		await settled();
		expect(area.scrollTop).toBe(0);
	});

	it('starts from the top on another question', async () => {
		await open();
		paging.goTo(60);
		await settled();
		ask('fewer');
		paging.offset = 0;
		await settled();
		expect(paging.offset).toBe(0);
		expect(area.scrollTop).toBe(0);
		expect(store.items[0]).toBe('row-0');
	});

	it('keeps the card on screen as newer rows come in over it, and shows them at the top', async () => {
		await open();
		await scrollTo(HEADER + 400);
		const stood = yOf('row-8');
		list = ['new-0', 'new-1', ...list];
		await fillAgain();
		await settled();
		expect(store.items[0]).toBe('new-0');
		expect(yOf('row-8')).toBe(stood);

		await scrollTo(0);
		list = ['new-2', 'new-3', ...list];
		await fillAgain();
		await settled();
		expect(area.scrollTop).toBe(0);
	});

	it('reads a wall longer than one answer in several', async () => {
		list = Array.from({ length: 900 }, (_, at) => `row-${at}`);
		await open();
		for (let down = 1; store.items.length <= 210; down += 1) await scrollTo(down * 700);
		asks = [];
		await fillAgain();
		expect(asks.map((one) => one.limit)[0]).toBe(200);
		expect(asks.length).toBeGreaterThan(1);
		expect(store.items).toEqual(list.slice(0, store.items.length));
		expect(store.items.length).toBeGreaterThan(210);
	});

	it('keeps what it holds when the next rows cannot be read, and asks again', async () => {
		await open();
		refusing = true;
		await scrollTo(HEADER + 800);
		expect(paging.failed).toBe('after');
		expect(store.failed).toBe(false);
		expect(store.items).toHaveLength(PAGE);

		refusing = false;
		paging.again();
		await scrollTo(HEADER + 810);
		expect(store.items.length).toBeGreaterThan(PAGE);
	});

	it('asks again for the rows before once a scroll has rested', async () => {
		await open();
		paging.goTo(90);
		await settled();
		refusing = true;
		await scrollTo(0);
		expect(paging.failed).toBe('before');
		const from = paging.offset;
		refusing = false;
		area.dispatchEvent(new Event('scroll'));
		await rested();
		expect(paging.failed).toBeNull();
		expect(paging.offset).toBeLessThan(from);
	});

	it('reads the whole again where the list moved under the rows before', async () => {
		await open();
		paging.goTo(60);
		await settled();
		list = list.slice(1);
		await scrollTo(0);
		expect(store.items).toEqual(list.slice(paging.offset, paging.offset + store.items.length));
	});

	it('says where it stands once a scroll has rested, and is put back there', async () => {
		const said: number[] = [];
		await open((one) => (one.rested = (position) => said.push(position)));
		await scrollTo(HEADER + 430);
		await rested();
		expect(said.at(-1)).toBe(8);
		const kept = pageScroll.capture();
		expect(kept).toEqual({ at: 8, past: 30 });

		stop();
		wall.replaceChildren();
		area.scrollTop = 0;
		await open((one) => one.arrive({ from: 'row-8', near: 8 }));
		pageScroll.restore(kept);
		await new Promise((done) => setTimeout(done, 60));
		await settled();
		expect(yOf('row-8')).toBe(-30);
	});

	it('goes to a kept place the address did not name', async () => {
		await open();
		pageScroll.restore({ at: 60, past: 0 });
		await new Promise((done) => setTimeout(done, 60));
		await settled();
		expect(yOf('row-60')).toBe(0);
	});

	it('puts the card back when the wall is laid out again', async () => {
		await open();
		await scrollTo(HEADER + 400);
		area.scrollTop += 37;
		for (const laid of resized) laid();
		expect(yOf('row-8')).toBe(0);
	});

	it('turns pages on a desk', async () => {
		phoneWidth.yes = false;
		await open();
		await scrollTo(HEADER + 800);
		expect(store.items).toHaveLength(PAGE);
		expect(paging.said(PAGE)).toEqual({ joined: false, offset: 0, shown: PAGE });
		expect(paging.join('after')).toBe(false);
		paging.goTo(61);
		await settled();
		expect(paging.offset).toBe(61);
	});
});
