/* A long list opens five at a time, says what the next press adds, folds back to five and keeps
 * the keyboard on a press that is still there. */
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
	it('draws the first few, then a step of the same number each press', async () => {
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
		expect(steps.shown).toBe(FIRST_FEW * 3);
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

describe('ShowMore', () => {
	it('draws nothing for a list no longer than the first few', () => {
		const host = draw(new FirstFew(() => FIRST_FEW));
		expect(host.querySelector('.show-more')).toBeNull();
	});

	it('says what the next press adds, and how many of how many are drawn', async () => {
		const host = draw(new FirstFew(() => 12));
		expect(presses(host)).toEqual(['Show 5 more']);
		expect(
			host.querySelector('[aria-live="polite"]')?.textContent?.replace(/\s+/g, ' ').trim()
		).toBe('5 of 12 devices');
		press(host, /more/).click();
		await settle();
		expect(presses(host)).toEqual(['Show 2 more', 'Show fewer']);
		expect(host.textContent).toContain('10 of 12 devices');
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
