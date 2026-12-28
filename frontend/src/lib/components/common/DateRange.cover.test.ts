// SPDX-License-Identifier: AGPL-3.0-or-later
/* A span of days, picked off the calendar or typed in the box, handed back as plain days. */
import { afterEach, expect, it, vi } from 'vitest';
import { createRawSnippet, flushSync, mount, unmount } from 'svelte';
import { pressWithMouse } from '../../../test-setup';
import { words } from '$lib/design/testing.svelte';
import { hasCloseWatcher, pressBack } from '$lib/shell/close-watcher.fixtures';
import DateRange, { type DaySpan } from './DateRange.svelte';
import { phoneWidth } from './phone-width.svelte';

let drawn: Record<string, unknown> | undefined;

afterEach(async () => {
	if (drawn) await unmount(drawn, { outro: false });
	drawn = undefined;
	document.body.innerHTML = '';
});

function draw(value?: DaySpan) {
	const onchange = vi.fn<(value: DaySpan) => void>();
	drawn = mount(DateRange, {
		target: document.body,
		props: {
			value,
			onchange,
			label: 'Added between',
			beside: createRawSnippet(() => ({ render: () => '<b class="clear">Clear</b>' }))
		}
	}) as Record<string, unknown>;
	flushSync();
	return onchange;
}

const field = () => document.querySelector<HTMLElement>('.date-field')!;
const calendar = () => document.querySelector<HTMLElement>('.date-content');

/** What the box says for each end, in year, month, day order. */
function ends(): (string | undefined)[] {
	const said = (part: string) =>
		[...field().querySelectorAll(`[data-segment="${part}"]`)].map((one) => words(one));
	const [years, months, days] = [said('year'), said('month'), said('day')];
	return years.map((year, at) => `${year}-${months[at]}-${days[at]}`);
}

async function opened(): Promise<HTMLElement> {
	return vi.waitFor(() => {
		flushSync();
		const found = calendar();
		if (!found?.querySelector('.day')) throw new Error('the calendar never opened');
		return found;
	});
}

function day(which: string): HTMLElement {
	const found = calendar()?.querySelector<HTMLElement>(`.day[data-value="${which}"]`);
	if (!found) throw new Error(`no ${which} on the calendar`);
	return found;
}

it('says both days it was given, under its label', () => {
	draw({ from: '2026-03-04', to: '2026-03-09' });
	expect(ends()).toEqual(['2026-03-04', '2026-03-09']);
	expect(words(document.querySelector('.date-label'))).toBe('Added between');
	expect(words(document.querySelector('.line > .clear'))).toBe('Clear');
});

it('reads a malformed day as none, and keeps the other end', () => {
	draw({ from: 'last spring', to: '2026-03-09' });
	const [from, to] = ends();
	expect(from).not.toMatch(/\d/);
	expect(to).toBe('2026-03-09');
});

it('opens on the month of the span when the box is pressed, and marks it unfinished', async () => {
	draw({ from: '2026-03-04', to: '2026-03-09' });
	expect(calendar()).toBeNull();
	expect(field().hasAttribute('data-unfinished')).toBe(false);
	pressWithMouse(field().querySelector('.to'));
	const shown = await opened();
	expect(field().hasAttribute('data-unfinished')).toBe(true);
	expect(words(shown.querySelector('.month'))).toBe('March 2026');
	expect(words(shown.querySelector('.weekday'))).toMatch(/^[A-Z][a-z]$/);
	expect(shown.querySelectorAll('.weekday')).toHaveLength(7);
	expect(day('2026-03-04').hasAttribute('data-selection-start')).toBe(true);
	expect(day('2026-03-09').hasAttribute('data-selection-end')).toBe(true);
});

it('opens from its button, and a second press of the button shuts it', async () => {
	draw({ from: '2026-03-04', to: '2026-03-09' });
	const button = field().querySelector<HTMLElement>('[aria-label="Open the calendar"]');
	pressWithMouse(button);
	await opened();
	pressWithMouse(button);
	await vi.waitFor(() => {
		flushSync();
		expect(calendar()).toBeNull();
	});
	expect(field().hasAttribute('data-unfinished')).toBe(false);
});

it('steps a month at a time either way', async () => {
	draw({ from: '2026-03-04', to: '2026-03-09' });
	pressWithMouse(field());
	const shown = await opened();
	const [before, after] = shown.querySelectorAll('.step');
	pressWithMouse(after);
	flushSync();
	expect(words(shown.querySelector('.month'))).toBe('April 2026');
	for (let press = 0; press < 2; press += 1) {
		pressWithMouse(before);
		flushSync();
	}
	expect(words(shown.querySelector('.month'))).toBe('February 2026');
	expect(day('2026-02-28')).toBeTruthy();
});

it('hands back the two days pressed, as they are on the calendar', async () => {
	const onchange = draw({ from: '2026-03-04', to: '2026-03-09' });
	pressWithMouse(field());
	await opened();
	pressWithMouse(day('2026-03-11'));
	flushSync();
	pressWithMouse(day('2026-03-20'));
	flushSync();
	expect(onchange).toHaveBeenLastCalledWith({ from: '2026-03-11', to: '2026-03-20' });
});

it('hands back a day changed in the box, padded as the address writes it', () => {
	const onchange = draw({ from: '2026-03-04', to: '2026-03-09' });
	const first = field().querySelector<HTMLElement>('[data-segment="day"]')!;
	first.focus();
	first.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowUp', bubbles: true }));
	flushSync();
	expect(onchange).toHaveBeenLastCalledWith({ from: '2026-03-05', to: '2026-03-09' });
});

it("is closed by a phone's Back, the span as it was", async () => {
	phoneWidth.yes = true;
	hasCloseWatcher();
	try {
		const onchange = draw({ from: '2026-03-04', to: '2026-03-09' });
		pressWithMouse(field());
		await opened();
		expect(pressBack()).toBe(true);
		await vi.waitFor(() => {
			flushSync();
			expect(calendar()).toBeNull();
		});
		expect(onchange).not.toHaveBeenCalled();
	} finally {
		phoneWidth.yes = false;
		vi.unstubAllGlobals();
	}
});
