/*
 * What the selection bar gives up as its room runs out: the size, then the offer's total, then the
 * words on its presses, and never a scroll or a press cut short.
 *
 * jsdom lays nothing out, so the bar is told its widths: what it needs at each step, and the room
 * the screen has. The pixels are held in a real engine by `e2e/selection.spec.ts`.
 */
import { flushSync, mount, unmount } from 'svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import Probe from './ActionBarPhoneProbe.test.svelte';
import barSource from './ActionBar.svelte?raw';
import { OFFER_SHORT, givesWay } from './bar-room';
import { phoneWidth } from './phone-width.svelte';

/** What the bar needs at each step, widest first. */
const NEEDS = [760, 700, 620, 480];
let room = 0;
let resized: (() => void)[] = [];
let drawn: ReturnType<typeof mount> | null = null;

const needs = (node: Element): number => NEEDS[Number(node.getAttribute('data-gives-way') ?? 0)];

beforeEach(() => {
	resized = [];
	vi.stubGlobal(
		'ResizeObserver',
		class {
			constructor(told: () => void) {
				resized.push(told);
			}
			observe() {}
			unobserve() {}
			disconnect() {}
		}
	);
	vi.spyOn(Element.prototype, 'scrollWidth', 'get').mockImplementation(function (this: Element) {
		return needs(this);
	});
	vi.spyOn(Element.prototype, 'clientWidth', 'get').mockImplementation(function (this: Element) {
		return Math.min(needs(this), room);
	});
});

afterEach(() => {
	if (drawn) void unmount(drawn, { outro: false });
	drawn = null;
	phoneWidth.yes = false;
	document.body.innerHTML = '';
	vi.unstubAllGlobals();
	vi.restoreAllMocks();
});

function resize(to: number): void {
	room = to;
	for (const told of resized) told();
	flushSync();
}

describe('the order a bar gives way in', () => {
	it.each([
		[900, 0],
		[760, 0],
		[759, 1],
		[699, 2],
		[619, 3],
		[300, 3]
	])('in %i pixels it stands at step %i', (width, step) => {
		room = width;
		const node = document.createElement('div');
		const told = vi.fn();
		const stop = givesWay(node, told);
		expect(told).toHaveBeenLastCalledWith(step);
		expect(node.getAttribute('data-gives-way')).toBe(String(step));
		stop();
	});

	it('comes back a step at a time with the room, and to the whole bar once let go', () => {
		room = 500;
		const node = document.createElement('div');
		const told = vi.fn();
		const stop = givesWay(node, told);
		for (const [width, step] of [
			[650, 2],
			[720, 1],
			[800, 0]
		]) {
			resize(width);
			expect(told).toHaveBeenLastCalledWith(step);
		}
		resize(500);
		stop();
		expect(told).toHaveBeenLastCalledWith(0);
		expect(node.getAttribute('data-gives-way')).toBe('0');
	});

	it('reads itself again when what it holds changes', async () => {
		room = 800;
		const node = document.createElement('div');
		const told = vi.fn();
		const stop = givesWay(node, told);
		room = 650;
		node.append('one more file');
		await vi.waitFor(() => expect(told).toHaveBeenLastCalledWith(2));
		stop();
	});
});

describe('the first line on a phone, whose columns hold the bar to the window', () => {
	/** The bar as wide as the window whatever it holds, so only the count's own box is short. */
	function line(): { node: HTMLElement; said: HTMLElement } {
		const node = document.createElement('div');
		const said = document.createElement('span');
		node.append(said);
		Object.defineProperty(node, 'scrollWidth', { get: () => 377 });
		Object.defineProperty(node, 'clientWidth', { get: () => 377 });
		Object.defineProperty(said, 'scrollWidth', { get: () => needs(node) });
		Object.defineProperty(said, 'clientWidth', { get: () => Math.min(needs(node), room) });
		return { node, said };
	}

	it.each([
		[760, 0],
		[759, 1],
		[699, 2],
		[300, 2]
	])('with %i pixels for the count it stands at step %i, and never at glyphs', (width, step) => {
		room = width;
		const { node } = line();
		const told = vi.fn();
		const stop = givesWay(node, told, OFFER_SHORT);
		expect(told).toHaveBeenLastCalledWith(step);
		stop();
	});
});

function drawBar(): HTMLElement {
	drawn = mount(Probe, { target: document.body, props: {} });
	flushSync();
	return document.querySelector<HTMLElement>('[role="region"][aria-label="Selection"]')!;
}

async function labelOver(press: HTMLElement): Promise<string | undefined> {
	press.dispatchEvent(new PointerEvent('pointermove', { bubbles: true }));
	await new Promise((passed) => setTimeout(passed, 250));
	flushSync();
	return document.querySelector('[role="tooltip"]')?.textContent?.trim();
}

describe('the presses of a bar that has given way', () => {
	const named = (bar: HTMLElement, word: string) =>
		[...bar.querySelectorAll<HTMLElement>('button')].find(
			(one) => one.querySelector('.label')?.textContent?.trim() === word
		)!;

	it('wear their names as Labels once they are glyphs alone, and none while the words show', async () => {
		room = 900;
		const bar = drawBar();
		expect(await labelOver(named(bar, 'Rename'))).toBeUndefined();

		resize(500);
		expect(bar.getAttribute('data-gives-way')).toBe('3');
		expect(await labelOver(named(bar, 'Rename'))).toBe('Rename');
	});

	it('keep their words in the press, so each is still called what it was', () => {
		room = 500;
		const bar = drawBar();
		expect(named(bar, 'Remove')).toBeTruthy();
		expect(named(bar, 'Share')).toBeTruthy();
	});

	it('stand in no region that scrolls, at any width', () => {
		for (const width of [900, 650, 300]) {
			room = width;
			expect(drawBar().querySelector('[data-scroll-area-viewport]')).toBeNull();
			void unmount(drawn!, { outro: false });
			drawn = null;
		}
	});

	it('keep their words in the columns on a phone, however little room the line has', () => {
		phoneWidth.yes = true;
		room = 300;
		expect(drawBar().getAttribute('data-gives-way')).toBe('2');
	});
});

describe('the bar in its stylesheet', () => {
	const wide = barSource.slice(barSource.lastIndexOf('<style>'), barSource.indexOf('@media'));

	it('is its own width, not what is left of the screen from the middle', () => {
		expect(wide).toMatch(/inline-size: max-content;\s*max-inline-size: calc\(100% - /);
	});

	it('is as wide as the screen on a phone, whatever it holds', () => {
		const phone = barSource.slice(
			barSource.indexOf(
				'@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px)'
			)
		);
		expect(phone.slice(0, phone.indexOf('}'))).toContain('inline-size: auto;');
	});

	it('dresses the door at its end as the presses beside it', () => {
		expect(wide).toMatch(/\.actions :global\(button\),\s*\.more :global\(\.btn\) \{/);
		expect(wide).toMatch(
			/\.actions :global\(button:hover:not\(:disabled\)\),\s*\.more :global\(\.btn:hover:not\(:disabled\)\) \{/
		);
	});
});
