/* A period's bars as a skyline: the tallest named, and each bar read out under the pointer or the
 * keyboard. */
import { afterEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import { words } from '$lib/design/testing.svelte';
import Skyline, { type Tower } from './Skyline.svelte';

const BARS: Tower[] = [
	{ when: 'Monday', value: 2 },
	{ when: 'Tuesday', value: 0 },
	{ when: 'Wednesday', value: 8 },
	{ when: 'Thursday', value: 8 }
];

let drawn: Record<string, unknown> | null = null;

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	document.body.innerHTML = '';
});

function draw(bars = BARS) {
	drawn = mount(Skyline, {
		target: document.body,
		props: { bars, format: (value: number) => `${value} hours`, label: 'Viewing' }
	}) as Record<string, unknown>;
	flushSync();
}

const plot = () => document.querySelector<HTMLElement>('.plot')!;
const columns = () => [...document.querySelectorAll<HTMLElement>('.column')];
const reads = () => plot().getAttribute('aria-label');

function key(name: string) {
	plot().dispatchEvent(new KeyboardEvent('keydown', { key: name, bubbles: true }));
	flushSync();
}

function point(event: 'pointerenter' | 'pointerleave', index: number) {
	columns()[index].dispatchEvent(new PointerEvent(event));
	flushSync();
}

describe('the skyline', () => {
	it('names its tallest bar over it, the first of two as tall', () => {
		draw();

		const named = document.querySelector<HTMLElement>('.named');
		expect(words(named)).toBe('Wednesday');
		expect(Number(named?.style.getPropertyValue('--at'))).toBeCloseTo(2 / 3);
		expect(columns().map((one) => one.classList.contains('peak'))).toEqual([
			false,
			false,
			true,
			false
		]);
	});

	it('draws each bar as tall as its share of the tallest, and none for nothing', () => {
		draw();

		const towers = columns().map(
			(one) => one.querySelector<HTMLElement>('.tower')?.style.blockSize ?? null
		);
		expect(towers).toEqual(['25%', null, '100%', '100%']);
	});

	it('names no bar where there was nothing at all', () => {
		draw(BARS.map((one) => ({ ...one, value: 0 })));

		expect(document.querySelector('.named')).toBeNull();
		expect(document.querySelector('.peak')).toBeNull();
		expect(document.querySelector('.tower')).toBeNull();
	});
});

describe('a bar', () => {
	it('is read out while the pointer is on it, and the whole again after', () => {
		draw();
		expect(reads()).toBe('Viewing');

		point('pointerenter', 1);
		expect(reads()).toBe('Viewing: Tuesday, 0 hours');
		expect(columns()[1].classList.contains('pointed')).toBe(true);

		point('pointerleave', 1);
		expect(reads()).toBe('Viewing');
		expect(document.querySelector('.pointed')).toBeNull();
	});

	it('is walked to with the arrows, its figure held up beside it', async () => {
		draw();
		plot().focus();
		flushSync();
		expect(reads()).toBe('Viewing: Monday, 2 hours');

		key('End');
		key('ArrowLeft');

		expect(reads()).toBe('Viewing: Wednesday, 8 hours');
		await vi.waitFor(() => {
			flushSync();
			const said = words(document.querySelector('[role="tooltip"]'));
			expect(said).toContain('Wednesday');
			expect(said).toContain('8 hours');
		});

		plot().blur();
		flushSync();
		expect(reads()).toBe('Viewing');
	});
});
