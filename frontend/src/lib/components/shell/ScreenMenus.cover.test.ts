// SPDX-License-Identifier: AGPL-3.0-or-later
/* What the row's menus do when pressed, pointed at and left, and which choice reaches the screen. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createRawSnippet, flushSync, mount, unmount, type Component } from 'svelte';
import { pressWithMouse } from '../../../test-setup';
import { words } from '$lib/design/testing.svelte';
import { LEAVE_MS } from '$lib/components/common/popover-leave.svelte';
import ScreenMenus from './ScreenMenus.svelte';
import {
	FILTERS_PANEL,
	SORT_MENU,
	filtersSaid,
	screenBar,
	type SortChoice
} from './screen-bar.svelte';

/* jsdom has no pointer capture, and the primitives release it on the way down. */
for (const name of ['setPointerCapture', 'releasePointerCapture', 'hasPointerCapture'] as const) {
	if (!(name in Element.prototype)) {
		Object.defineProperty(Element.prototype, name, { value: () => false, writable: true });
	}
}

const SCREEN = Symbol('a screen under the bar');
const LAYOUT = 'layout';
const WALLS = 'walls';
/* Longer than the pause before pointing opens anything. */
const DWELL_MS = 200;

const onSort = vi.fn();
const onChoose = vi.fn();
let host: HTMLElement;
let mounted: Record<string, unknown>;

beforeEach(() => {
	vi.useFakeTimers();
	screenBar.publish(SCREEN, {
		filterable: true,
		sorts: [
			{ value: 'newest', label: 'Newest' },
			{ value: 'oldest', label: 'Oldest' },
			{ value: 'shuffle', label: 'Shuffle again', action: true }
		],
		sort: 'newest',
		onSort,
		menus: [
			{
				id: LAYOUT,
				icon: 'settings',
				label: 'Layout',
				options: [
					{ value: 'two', label: 'Two' },
					{ value: 'four', label: 'Four' }
				],
				value: 'two',
				onChoose,
				preview: createRawSnippet((option: () => SortChoice) => ({
					render: () => `<i class="shape">${option().value}</i>`
				}))
			}
		],
		panels: [
			{
				id: WALLS,
				icon: 'browse',
				label: 'Walls',
				lead: true,
				content: (() => undefined) as unknown as Component<Record<string, never>>
			}
		]
	});
	host = document.createElement('div');
	document.body.append(host);
	mounted = mount(ScreenMenus, { target: host }) as Record<string, unknown>;
	flushSync();
});

it('lights Filter while anything filters the screen, and says what', () => {
	const filter = () => host.querySelector<HTMLButtonElement>('[data-tip="filter"]')!;
	const now = () => [filter().getAttribute('aria-label'), filter().classList.contains('in-use')];
	expect(now()).toEqual(['Filter', false]);

	screenBar.filtersOn = { count: 7, saved: null };
	flushSync();
	expect(now()).toEqual(['Filter, 7 filters on', true]);
	// Its outline alone: a filled glyph is the panel being open.
	expect(filter().querySelector('.icon')?.classList.contains('filled')).toBe(false);

	screenBar.filtersOn = { count: 1, saved: null };
	flushSync();
	expect(now()).toEqual(['Filter, 1 filter on', true]);

	screenBar.filtersOn = { count: 2, saved: 'Beach clips' };
	flushSync();
	expect(now()).toEqual(['Filter, saved filter "Beach clips" on', true]);

	screenBar.publish(SCREEN, { filterable: 'Nothing here can be filtered' });
	flushSync();
	expect(now(), 'a greyed control says nothing is on').toEqual(['Filter', false]);
});

it('says the same under its heading', () => {
	expect(
		[null, { count: 1, saved: null }, { count: 4, saved: null }, { count: 4, saved: 'Dusk' }].map(
			filtersSaid
		)
	).toEqual(['', '1 filter is on.', '4 filters are on.', 'The saved filter "Dusk" is on.']);
});

afterEach(async () => {
	screenBar.filtersOn = null;
	screenBar.close();
	flushSync();
	await unmount(mounted, { outro: false });
	screenBar.release(SCREEN);
	document.body.innerHTML = '';
	vi.useRealTimers();
	vi.clearAllMocks();
});

function trigger(name: string): HTMLElement {
	const button = host.querySelector<HTMLElement>(`button[aria-label="${name}"]`);
	if (!button) throw new Error(`the ${name} trigger is not on the row`);
	return button;
}

function send(to: Element, type: string, bubbles = true): void {
	to.dispatchEvent(new MouseEvent(type, { bubbles, cancelable: true }));
	flushSync();
}

function wait(ms: number): void {
	vi.advanceTimersByTime(ms);
	flushSync();
}

function pointAt(name: string): void {
	send(trigger(name), 'mousemove');
}

const row = () => host.querySelector('.menus')!;
const list = () => document.querySelector<HTMLElement>('[role="listbox"]');
const options = () => [...(list()?.querySelectorAll<HTMLElement>('.ui-select-item') ?? [])];

function choose(label: string): void {
	const option = options().find((one) => words(one).includes(label));
	if (!option) throw new Error(`no ${label} in ${options().map(words).join(' / ')}`);
	pressWithMouse(option);
	flushSync();
}

describe('a press on the row', () => {
	for (const [name, id] of [
		['Filter', FILTERS_PANEL],
		['Walls', WALLS]
	]) {
		it(`opens ${name} straight away, says so, and shuts it on the next`, () => {
			expect(trigger(name).getAttribute('aria-expanded')).toBe('false');
			trigger(name).click();
			flushSync();
			expect(screenBar.open).toBe(id);
			expect(trigger(name).getAttribute('aria-expanded')).toBe('true');
			trigger(name).click();
			flushSync();
			expect(screenBar.open).toBeNull();
		});

		it(`during the pause over ${name} is not undone when the pause ends`, () => {
			pointAt(name);
			trigger(name).click();
			wait(DWELL_MS);
			expect(screenBar.open).toBe(id);
			/* Pressed open, so leaving does not shut it, as it would one opened by pointing. */
			send(row(), 'mouseleave', false);
			wait(LEAVE_MS * 2);
			expect(screenBar.open).toBe(id);
		});

		it(`or the keyboard reaching ${name} gives up the pause`, () => {
			pointAt(name);
			trigger(name).focus();
			wait(DWELL_MS);
			expect(screenBar.open).toBeNull();
		});
	}
});

describe('leaving the row', () => {
	it('before the pause is over opens nothing', () => {
		pointAt('Filter');
		send(row(), 'mouseleave', false);
		wait(DWELL_MS);
		expect(screenBar.open).toBeNull();
	});

	it('shuts what pointing opened, unless the pointer comes back in time', () => {
		pointAt('Filter');
		wait(DWELL_MS);
		expect(screenBar.open).toBe(FILTERS_PANEL);
		send(row(), 'mouseleave', false);
		wait(LEAVE_MS - 1);
		send(row(), 'mouseenter', false);
		wait(LEAVE_MS * 2);
		expect(screenBar.open).toBe(FILTERS_PANEL);
		send(row(), 'mouseleave', false);
		wait(LEAVE_MS);
		expect(screenBar.open).toBeNull();
	});
});

for (const [name, id] of [
	['Sort by', SORT_MENU],
	['Layout', LAYOUT]
]) {
	describe(`the ${name} list`, () => {
		it('opens on a press and shuts on the next', () => {
			pressWithMouse(trigger(name));
			flushSync();
			expect(screenBar.open).toBe(id);
			expect(list()).not.toBeNull();
			pressWithMouse(trigger(name));
			flushSync();
			expect(screenBar.open).toBeNull();
		});

		it('opens after a pause, and not for a pointer that moved on', () => {
			pointAt(name);
			send(trigger(name).closest('.order')!, 'mouseleave', false);
			wait(DWELL_MS);
			expect(screenBar.open).toBeNull();
			pointAt(name);
			wait(DWELL_MS);
			expect(screenBar.open).toBe(id);
		});

		it('stays while the pointer is on it, and shuts once the pointer leaves it', () => {
			pointAt(name);
			wait(DWELL_MS);
			send(row(), 'mouseleave', false);
			send(list()!, 'mouseenter', false);
			wait(LEAVE_MS * 2);
			expect(screenBar.open).toBe(id);
			send(list()!, 'mouseleave', false);
			wait(LEAVE_MS);
			expect(screenBar.open).toBeNull();
		});

		it('gives way to another opened in its place', async () => {
			screenBar.show(id);
			flushSync();
			screenBar.show(WALLS);
			flushSync();
			await vi.advanceTimersByTimeAsync(LEAVE_MS);
			flushSync();
			expect(list()).toBeNull();
			expect(screenBar.open).toBe(WALLS);
		});
	});
}

describe('a choice', () => {
	it('of an order reaches the screen, and shuts the list', () => {
		screenBar.show(SORT_MENU);
		flushSync();
		choose('Oldest');
		expect(onSort).toHaveBeenCalledExactlyOnceWith('oldest');
		expect(screenBar.open).toBeNull();
	});

	it('of a row that is a press reaches the screen as well', () => {
		screenBar.show(SORT_MENU);
		flushSync();
		choose('Shuffle again');
		expect(onSort).toHaveBeenCalledExactlyOnceWith('shuffle');
	});

	it("of the screen's own menu reaches that menu, drawn with its pictures", () => {
		screenBar.show(LAYOUT);
		flushSync();
		expect(options().map((one) => words(one.querySelector('.shape')))).toEqual(['two', 'four']);
		choose('Four');
		expect(onChoose).toHaveBeenCalledExactlyOnceWith('four');
		expect(onSort).not.toHaveBeenCalled();
		expect(screenBar.open).toBeNull();
	});
});
