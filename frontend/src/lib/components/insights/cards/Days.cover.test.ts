/* A month's days as squares: each says its day and figure under the pointer and the keyboard. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import { words } from '$lib/design/testing.svelte';
import { calendarDay } from '$lib/shell/when';
import Days from './Days.svelte';

let drawn: Record<string, unknown> | null = null;

/* Wednesday the 1st, so two empty squares stand before it. */
const DAYS = Array.from({ length: 9 }, (_, at) => ({
	day: `2025-01-0${at + 1}`,
	value: at === 4 ? 90 : at
}));

beforeEach(() => {
	drawn = mount(Days, {
		target: document.body,
		props: { days: DAYS, format: (value: number) => `${value} min`, label: 'time by day' }
	}) as Record<string, unknown>;
	flushSync();
});
afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	document.body.innerHTML = '';
});

const chart = () => document.querySelector<HTMLElement>('[role="group"]')!;
const said = () => chart().getAttribute('aria-label');
const square = (at: number) => document.querySelectorAll<HTMLElement>('.square')[at];

it('says the day under the pointer, in its bubble too, and lets go of it as the pointer leaves', async () => {
	const cell = square(4).closest('.cell')!;
	cell.dispatchEvent(new PointerEvent('pointerenter'));
	square(4).dispatchEvent(new PointerEvent('pointermove', { bubbles: true, pointerType: 'mouse' }));
	flushSync();

	expect(said()).toBe(`time by day: ${calendarDay('2025-01-05')}, 90 min`);
	await vi.waitFor(() => {
		flushSync();
		const bubble = words(document.querySelector('[role="tooltip"]')!);
		expect(bubble).toContain(calendarDay('2025-01-05'));
		expect(bubble).toContain('90 min');
	});

	cell.dispatchEvent(new PointerEvent('pointerleave'));
	flushSync();
	expect(said()).toBe('time by day');
});

it('walks a week at a time with the keyboard, and forgets the day as the keyboard leaves', () => {
	chart().focus();
	flushSync();
	expect(said()).toContain('0 min');

	chart().dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true }));
	flushSync();
	expect(said()).toBe(`time by day: ${calendarDay('2025-01-08')}, 7 min`);

	chart().blur();
	flushSync();
	expect(said()).toBe('time by day');
});
