import { untrack } from 'svelte';
import { describe, expect, it } from 'vitest';

import { CardPaging, scrollParent } from './cards.svelte';
import { PAGE_SCREENS } from './justify';

function measured(options: {
	fallback: number;
	area: { width: number; height: number };
	card: { width: number; height: number };
	gap: number;
}): CardPaging {
	const paging = new CardPaging(options.fallback);

	const area = document.createElement('div');
	area.style.overflowY = 'auto';
	const wall = document.createElement('div');
	const card = document.createElement('div');
	wall.append(card);
	area.append(wall);
	document.body.append(area);

	Object.defineProperty(area, 'clientWidth', { value: options.area.width, configurable: true });
	area.getBoundingClientRect = () => ({ height: options.area.height }) as DOMRect;
	card.getBoundingClientRect = () => options.card as DOMRect;
	wall.style.rowGap = `${options.gap}px`;

	paging.cards(wall);
	area.remove();
	return paging;
}

describe('before anything has been measured', () => {
	it('asks for the count the screen has always used', () => {
		expect(new CardPaging(24).size).toBe(24);
	});

	it('and keeps asking for it while a card has no size yet', () => {
		const paging = measured({
			fallback: 24,
			area: { width: 1600, height: 900 },
			card: { width: 0, height: 0 },
			gap: 16
		});
		expect(paging.size).toBe(24);
	});
});

describe('how many cards fill a page', () => {
	it('is whole rows of the window, one page-depth over', () => {
		const paging = measured({
			fallback: 24,
			area: { width: 1600, height: 900 },
			card: { width: 160, height: 200 },
			gap: 16
		});
		expect(paging.size).toBe(9 * 4 * PAGE_SCREENS);
	});

	it('grows with the screen, which is the whole point', () => {
		const laptop = measured({
			fallback: 24,
			area: { width: 1100, height: 700 },
			card: { width: 160, height: 200 },
			gap: 16
		});
		const monitor = measured({
			fallback: 24,
			area: { width: 3000, height: 1600 },
			card: { width: 160, height: 200 },
			gap: 16
		});
		expect(monitor.size).toBeGreaterThan(laptop.size);
	});

	it('never asks the server for more than it will hand back', () => {
		const huge = measured({
			fallback: 24,
			area: { width: 3840, height: 2160 },
			card: { width: 90, height: 90 },
			gap: 4
		});
		expect(huge.size).toBeLessThanOrEqual(200);
	});

	it('is at least one row on a window too short for one', () => {
		const cramped = measured({
			fallback: 24,
			area: { width: 300, height: 80 },
			card: { width: 160, height: 200 },
			gap: 16
		});
		expect(cramped.size).toBeGreaterThanOrEqual(1);
	});
});

describe('moving through the list', () => {
	const wall = () =>
		measured({
			fallback: 24,
			area: { width: 1600, height: 900 },
			card: { width: 160, height: 200 },
			gap: 16
		});

	it('steps forward by exactly a page', () => {
		const paging = wall();
		paging.step(1, 1000);
		expect(paging.offset).toBe(paging.size);
	});

	it('cannot step back past the beginning', () => {
		const paging = wall();
		paging.step(-1, 1000);
		expect(paging.offset).toBe(0);
	});

	it('cannot step past the end', () => {
		const paging = wall();
		paging.goTo(10_000, 1000);
		expect(paging.offset).toBe(999);
	});

	it('lands the last page on a page boundary, not on the last card', () => {
		const paging = wall();
		paging.last(1000);
		expect(paging.offset % paging.size).toBe(0);
		expect(paging.offset).toBeLessThan(1000);
		expect(paging.offset + paging.size).toBeGreaterThanOrEqual(1000);
	});

	it('has nowhere to go in an empty list', () => {
		const paging = wall();
		paging.last(0);
		expect(paging.offset).toBe(0);
		paging.step(1, 0);
		expect(paging.offset).toBe(0);
	});
});

describe('the row the address opened this wall at', () => {
	it('is not honoured until the address says so', () => {
		const paging = new CardPaging(24);

		expect(paging.query).toEqual({ limit: 24, offset: 0 });
	});

	it('is what the next request asks by, instead of a place in the list', () => {
		const paging = new CardPaging(24);
		paging.offset = 96;

		paging.arrive({ from: 'p7', near: null });

		expect(paging.query).toEqual({ limit: 24, from: 'p7' });
	});

	it('never goes out beside an offset', () => {
		const paging = new CardPaging(24);
		paging.arrive({ from: 'p7', near: null });

		expect(paging.query).not.toHaveProperty('offset');
	});

	it('starts from the top when the address named nothing', () => {
		const paging = new CardPaging(24);
		paging.offset = 96;

		paging.arrive(null);

		expect(paging.query).toEqual({ limit: 24, offset: 0 });
	});

	it('stops applying once the question changes', () => {
		const paging = new CardPaging(24);
		paging.arrive({ from: 'p7', near: null });

		paging.forget();

		expect(paging.query).toEqual({ limit: 24, offset: 0 });
	});

	it('starts a different question at its top, with no anchor carried across', () => {
		const paging = new CardPaging(24);
		paging.arrive({ from: 'p7', near: 48 });
		paging.offset = 48;

		expect(paging.restart()).toBe(true);
		expect(paging.query).toEqual({ limit: 24, offset: 0 });

		paging.arrive({ from: 'p7', near: 0 });
		expect(paging.restart()).toBe(false);
		expect(paging.query).toEqual({ limit: 24, offset: 0 });
	});

	it('stops applying the moment a page is turned', () => {
		const paging = new CardPaging(24);
		paging.arrive({ from: 'p7', near: null });

		paging.step(1, 500);

		expect(paging.query).toEqual({ limit: 24, offset: 24 });
	});

	it('stops applying on a jump to the last page', () => {
		const paging = new CardPaging(24);
		paging.arrive({ from: 'p7', near: null });

		paging.last(100);

		expect(paging.query).toEqual({ limit: 24, offset: 96 });
	});
});

describe('a box that is not there is not a measurement', () => {
	function attached(area: { width: number; height: number }) {
		const paging = new CardPaging(24);
		const box = document.createElement('div');
		box.style.overflowY = 'auto';
		const wall = document.createElement('div');
		const card = document.createElement('div');
		wall.append(card);
		box.append(wall);
		document.body.append(box);

		let width = area.width;
		let height = area.height;
		Object.defineProperty(box, 'clientWidth', { get: () => width, configurable: true });
		box.getBoundingClientRect = () => ({ height }) as DOMRect;
		card.getBoundingClientRect = () => ({ width: 200, height: 260 }) as DOMRect;
		wall.style.rowGap = '10px';

		let deliver: (() => void) | null = null;
		const had = (globalThis as { ResizeObserver?: unknown }).ResizeObserver;
		(globalThis as { ResizeObserver?: unknown }).ResizeObserver = class {
			constructor(callback: () => void) {
				deliver = callback;
			}
			observe() {}
			disconnect() {}
		};

		const detach = paging.cards(wall);

		return {
			paging,
			wall,
			observes(next: { width: number; height: number }) {
				this.becomes(next);
				deliver?.();
			},
			becomes(next: { width: number; height: number }) {
				width = next.width;
				height = next.height;
			},
			done() {
				detach?.();
				box.remove();
				(globalThis as { ResizeObserver?: unknown }).ResizeObserver = had;
			}
		};
	}

	it('keeps the last real width when the box comes back with none', () => {
		const set = attached({ width: 1200, height: 900 });
		const measuredSize = set.paging.size;

		set.observes({ width: 0, height: 900 });

		expect(
			set.paging.size,
			'a width of nothing was written down, so the page size changed and asked again'
		).toBe(measuredSize);
		set.done();
	});

	it('and the last real height too', () => {
		const set = attached({ width: 1200, height: 900 });
		const measuredSize = set.paging.size;

		set.observes({ width: 1200, height: 0 });

		expect(
			set.paging.size,
			'a height of nothing was written down, so the page size changed and asked again'
		).toBe(measuredSize);
		set.done();
	});

	it('and the size it keeps is a measured one, not the fallback', () => {
		const set = attached({ width: 1200, height: 900 });

		expect(set.paging.size).not.toBe(24);
		set.done();
	});

	it('takes a real measurement from the observer, so the guards are not simply ignoring it', () => {
		const set = attached({ width: 1200, height: 900 });
		const measuredSize = set.paging.size;

		set.observes({ width: 1200, height: 2000 });

		expect(set.paging.size).toBeGreaterThan(measuredSize);
		set.done();
	});

	it('does not re-read the box synchronously on a later attachment', () => {
		const set = attached({ width: 1200, height: 900 });
		const measuredSize = set.paging.size;

		set.becomes({ width: 1200, height: 400 });
		set.paging.cards(set.wall);

		expect(
			set.paging.size,
			'the second attachment measured the page again, before the browser had laid it out'
		).toBe(measuredSize);

		set.observes({ width: 1200, height: 400 });
		expect(set.paging.size, 'the observer was refused as well').toBeLessThan(measuredSize);
		set.done();
	});
});

describe('a page emptied under the wall', () => {
	function queue(size: () => number) {
		const asked: { limit: number; offset?: number; from?: string }[] = [];
		const ask = async (query: { limit: number; offset?: number; from?: string }) => {
			asked.push(query);
			const offset = Number(query.offset ?? 0);
			const count = Math.max(0, Math.min(query.limit, size() - offset));
			return {
				rows: Array.from({ length: count }, (_x, i) => offset + i),
				total: size(),
				offset
			};
		};
		return { asked, ask };
	}
	const read = (answer: { rows: number[]; total: number; offset: number }) => answer;

	it('steps back to the new last page when its last card is answered', async () => {
		const paging = new CardPaging(20);
		let size = 41;
		const { asked, ask } = queue(() => size);
		paging.goTo(40, size);
		expect((await paging.fill('', () => [], ask, read))?.rows).toEqual([40]);

		size = 40;
		const page = await paging.fill('', () => [40], ask, read);
		expect(asked.at(-1)).toEqual({ limit: 20, offset: 20 });
		expect(page?.offset).toBe(20);
		expect(page?.total).toBe(40);
		expect(page?.rows[0]).toBe(20);
	});

	it('goes to the top when nothing is left, asking the top once to be sure', async () => {
		const paging = new CardPaging(20);
		let size = 21;
		const { asked, ask } = queue(() => size);
		paging.goTo(20, size);
		await paging.fill('', () => [], ask, read);

		size = 0;
		const page = await paging.fill('', () => [20], ask, read);
		expect(asked).toHaveLength(3);
		expect(asked.at(-1)).toEqual({ limit: 20, offset: 0 });
		expect(page?.offset).toBe(0);
		expect(page?.total).toBe(0);
		expect(page?.rows).toEqual([]);
	});

	it('leaves the first page alone when it is empty', async () => {
		const paging = new CardPaging(20);
		const { asked, ask } = queue(() => 0);
		const page = await paging.fill('', () => [], ask, read);
		expect(asked).toHaveLength(1);
		expect(page?.offset).toBe(0);
	});
});

describe('coming back to a wall at its anchored row', () => {
	function anchored(at: number) {
		const asked: unknown[] = [];
		const ask = async (query: unknown) => {
			asked.push(query);
			return { rows: Array.from({ length: 12 }, (_x, i) => at + i), total: 100, offset: at };
		};
		return { asked, ask };
	}
	const read = (answer: { rows: number[]; total: number; offset: number }) => answer;

	it('reads the place it left until the anchored page lands', () => {
		const paging = new CardPaging(12);
		paging.arrive({ from: 'p7', near: 24 });

		expect(paging.asPager(0, 100, 'people').offset).toBe(24);
		expect(paging.place).toBe(24);
		expect(paging.query).toEqual({ limit: 12, from: 'p7', near: 24 });

		paging.land(36);
		expect(paging.place).toBe(36);
	});

	it('turns the page from the place it reads', () => {
		const paging = new CardPaging(12);
		paging.arrive({ from: 'p7', near: 24 });

		paging.step(1, 100);

		expect(paging.query).toEqual({ limit: 12, offset: 36 });
	});

	it('asks once for an anchored page that lands where it already stood', async () => {
		const paging = new CardPaging(12);
		const { asked, ask } = anchored(0);
		paging.arrive({ from: 'p7', near: 0 });
		let rows: number[] = [];
		const page = await paging.fill('q', () => rows, ask, read);
		rows = page!.rows;
		paging.land(page!.offset);

		await paging.fill('q', () => rows, ask, read);

		expect(asked).toHaveLength(1);
	});

	it('still asks on a re-read after the landing has settled', async () => {
		const paging = new CardPaging(12);
		const { asked, ask } = anchored(0);
		paging.arrive({ from: 'p7', near: 0 });
		let rows: number[] = [];
		const page = await paging.fill('q', () => rows, ask, read);
		rows = page!.rows;
		paging.land(page!.offset);
		await Promise.resolve();

		await paging.fill('q', () => rows, ask, read);

		expect(asked).toHaveLength(2);
	});

	it("skips the re-ask a wall's own effect makes as the rows land", async () => {
		const paging = new CardPaging(12);
		const { asked, ask } = anchored(0);
		const store = $state({ rows: [] as number[], loaded: false });
		paging.arrive({ from: 'p7', near: 0 });
		const stop = $effect.root(() => {
			$effect(() => {
				void paging.offset;
				void store.loaded;
				untrack(() => {
					void paging
						.fill('q', () => store.rows, ask, read)
						.then((page) => {
							if (page === null) return;
							store.rows = page.rows;
							store.loaded = true;
							paging.land(page.offset);
						});
				});
			});
		});
		for (let turn = 0; turn < 10; turn += 1) await Promise.resolve();
		stop();

		expect(asked).toHaveLength(1);
	});
});

describe('the box a wall scrolls in', () => {
	it('is the scroller around it before the scroller has been given its overflow', () => {
		const viewport = document.createElement('div');
		viewport.setAttribute('data-scroll-area-viewport', '');
		const wall = document.createElement('div');
		viewport.append(wall);
		document.body.append(viewport);

		expect(scrollParent(wall)).toBe(viewport);
		viewport.remove();
	});

	it('is the nearest box that scrolls, where no scroller holds it', () => {
		const box = document.createElement('div');
		box.style.overflowY = 'auto';
		const wall = document.createElement('div');
		box.append(wall);
		document.body.append(box);

		expect(scrollParent(wall)).toBe(box);
		box.remove();
	});
});

describe('what was asked for and is not on screen yet', () => {
	async function shown(paging: CardPaging, question: string) {
		const page = await paging.fill(
			question,
			() => [],
			async (query) => query,
			(query) => ({ rows: ['row'], total: 50, offset: 'offset' in query ? query.offset : 0 })
		);
		paging.land(page!.offset);
	}

	it('tells another list from another page, and neither from the same place read again', async () => {
		const paging = new CardPaging(10);
		expect(paging.turning('large'), 'nothing is on screen to be out of place').toBeNull();
		await shown(paging, 'large');
		expect(paging.turning('large')).toBeNull();

		expect(paging.turning('small')).toBe('list');
		paging.step(1, 50);
		expect(paging.turning('large')).toBe('page');
		await shown(paging, 'large');
		expect(paging.turning('large')).toBeNull();

		await shown(paging, 'small');
		expect(paging.turning('small')).toBeNull();
		expect(paging.turning('large')).toBe('list');
	});

	it('is settled by the rows, not by the answer they are read from', async () => {
		const paging = new CardPaging(10);
		await shown(paging, 'large');
		const page = await paging.fill(
			'small',
			() => [],
			async () => null,
			() => ({ rows: [], total: 0, offset: 0 })
		);
		expect(paging.turning('small')).toBe('list');
		paging.land(page!.offset);
		expect(paging.turning('small')).toBeNull();
	});
});
