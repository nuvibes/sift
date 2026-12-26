/* A long list opens on five, each press adds as many as are drawn and says how many, and it folds
 * back to five with the keyboard on a press that is still there. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';

import { FIRST_FEW } from './first-few';
import { FirstFew, FirstFewEach, nextStep } from './show-more.svelte';
import ShowMore from './ShowMore.svelte';

let drawn: Record<string, unknown> | null = null;
let scrolled: ReturnType<typeof vi.fn>;

beforeEach(() => {
	scrolled = vi.fn();
	Element.prototype.scrollIntoView = scrolled as unknown as Element['scrollIntoView'];
});

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	document.body.innerHTML = '';
});

const rows = (count: number) => Array.from({ length: count }, (_, at) => `row ${at + 1}`);

function draw(of: FirstFew | ReturnType<FirstFewEach['of']>, noun = 'devices') {
	const host = document.createElement('div');
	document.body.append(host);
	drawn = mount(ShowMore, { target: host, props: { of, noun } }) as Record<string, unknown>;
	flushSync();
	return host;
}

const presses = (host: HTMLElement) =>
	[...host.querySelectorAll('button')].map((one) => one.textContent?.trim());
const press = (host: HTMLElement, words: RegExp) =>
	[...host.querySelectorAll('button')].find((one) => words.test(one.textContent ?? ''))!;
const settle = async () => {
	flushSync();
	await tick();
	await tick();
	flushSync();
};

describe('FirstFew, a list held whole', () => {
	it('adds as many as are drawn on each press, and says what is left on the last', async () => {
		const steps = new FirstFew(() => 100);
		const said: number[][] = [];
		for (let press = 0; press < 10; press += 1) {
			said.push([steps.shown, nextStep(steps)]);
			if (nextStep(steps) === 0) break;
			await steps.more();
		}
		expect(said).toEqual([
			[5, 5],
			[10, 10],
			[20, 20],
			[40, 40],
			[80, 20],
			[100, 0]
		]);
		steps.fewer();
		expect([steps.shown, nextStep(steps)]).toEqual([5, 5]);
	});

	it('draws the first few again after Show fewer', async () => {
		const list = rows(12);
		const steps = new FirstFew(() => list.length);
		expect(steps.of(list)).toHaveLength(FIRST_FEW);
		await steps.more();
		expect(steps.of(list)).toHaveLength(FIRST_FEW * 2);
		expect(nextStep(steps)).toBe(2);
		await steps.more();
		expect(steps.of(list)).toEqual(list);
		steps.fewer();
		expect(steps.of(list)).toHaveLength(FIRST_FEW);
	});

	it('never says more are drawn than the list holds', () => {
		const steps = new FirstFew(() => 3);
		expect(steps.shown).toBe(3);
		expect(nextStep(steps)).toBe(0);
	});
});

describe('FirstFew, a list read from the server a page at a time', () => {
	it('asks for the next page only when the next step reaches past what is read', async () => {
		let held = rows(FIRST_FEW);
		const fetch = vi.fn(async () => {
			held = [...held, ...rows(25).map((one) => `${one} more`)].slice(0, 40);
		});
		const steps = new FirstFew(() => 40, { held: () => held.length, fetch });
		expect(steps.of(held)).toHaveLength(FIRST_FEW);
		await steps.more();
		expect(fetch).toHaveBeenCalledTimes(1);
		expect(steps.of(held)).toHaveLength(FIRST_FEW * 2);
		await steps.more();
		expect(fetch).toHaveBeenCalledTimes(1);
		expect(steps.shown).toBe(FIRST_FEW * 4);
	});

	/** A list of `total`, `page` rows a read, the reads counted. */
	function paged(total: number, page: number) {
		const list = { held: Math.min(FIRST_FEW, total), reads: 0, serves: true };
		const fetch = async () => {
			list.reads += 1;
			if (list.reads > 200) throw new Error('read without end');
			if (list.serves) list.held = Math.min(total, list.held + page);
		};
		return { list, steps: new FirstFew(() => total, { held: () => list.held, fetch }) };
	}

	it('reads as many pages as hold what the press promised', async () => {
		const { list, steps } = paged(100, 3);
		for (let press = 0; press < 10; press += 1) {
			const promised = steps.shown + nextStep(steps);
			await steps.more();
			expect(steps.shown).toBe(promised);
			if (nextStep(steps) === 0) break;
		}
		expect(steps.shown).toBe(100);
		expect(list.reads, 'nothing is read twice, or past the end').toBe(32);
	});

	it('stops at a read that adds nothing, and asks again on the next press', async () => {
		const { list, steps } = paged(40, 5);
		list.serves = false;
		await steps.more();
		expect([list.reads, steps.shown]).toEqual([1, 5]);
		list.serves = true;
		await steps.more();
		expect([list.reads, steps.shown]).toEqual([2, 10]);
	});

	it('stays folded when Show fewer is pressed while the pages are read', async () => {
		const { list, steps } = paged(100, 5);
		await steps.more();
		await steps.more();
		const reading = steps.more();
		steps.fewer();
		await reading;
		expect(steps.shown).toBe(FIRST_FEW);
		expect(list.reads, 'the read on its way was the last').toBe(4);
	});
});

describe('FirstFewEach, several lists side by side', () => {
	it('steps each list on its own', () => {
		const each = new FirstFewEach();
		const a = each.of('a', () => 12);
		const b = each.of('b', () => 12);
		void a.more();
		expect(each.of('a', () => 12).shown).toBe(FIRST_FEW * 2);
		expect(b.shown).toBe(FIRST_FEW);
		a.fewer();
		expect(each.of('a', () => 12).shown).toBe(FIRST_FEW);
	});
});

it('grows the step of a list side by side with others too', () => {
	const one = new FirstFewEach().of('a', () => 50);
	const drawn = [5, 10, 20, 40, 50].map((expected) => {
		const shown = one.shown;
		void one.more();
		return [shown, expected];
	});
	for (const [shown, expected] of drawn) expect(shown).toBe(expected);
});

describe('ShowMore', () => {
	it('draws nothing for a list no longer than the first few', () => {
		const host = draw(new FirstFew(() => FIRST_FEW));
		expect(host.querySelector('.show-more')).toBeNull();
	});

	it('says what the next press adds, and how many of how many are drawn', async () => {
		const host = draw(new FirstFew(() => 32));
		expect(presses(host)).toEqual(['Show 5 more']);
		expect(
			host.querySelector('[aria-live="polite"]')?.textContent?.replace(/\s+/g, ' ').trim()
		).toBe('5 of 32 devices');
		press(host, /more/).click();
		await settle();
		expect(presses(host)).toEqual(['Show 10 more', 'Show fewer']);
		expect(host.textContent).toContain('10 of 32 devices');
		press(host, /more/).click();
		await settle();
		expect(presses(host)).toEqual(['Show 12 more', 'Show fewer']);
	});

	it('moves the keyboard to Show fewer when the last step takes its own press away', async () => {
		const host = draw(new FirstFew(() => 7));
		const more = press(host, /more/);
		more.focus();
		more.click();
		await settle();
		expect(presses(host)).toEqual(['Show fewer']);
		expect(document.activeElement?.textContent?.trim()).toBe('Show fewer');
	});

	it('folds back to the first few, keeps the keyboard on Show more and brings the list back', async () => {
		const steps = new FirstFew(() => 30);
		const host = draw(steps);
		await steps.more();
		await steps.more();
		await settle();
		const fewer = press(host, /fewer/);
		fewer.focus();
		vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockReturnValue({
			top: -400,
			bottom: -360
		} as DOMRect);
		fewer.click();
		await settle();
		expect(steps.shown).toBe(FIRST_FEW);
		expect(presses(host)).toEqual(['Show 5 more']);
		expect(document.activeElement?.textContent?.trim()).toBe('Show 5 more');
		expect(scrolled).toHaveBeenCalledWith({ block: 'end' });
		vi.restoreAllMocks();
	});
});
