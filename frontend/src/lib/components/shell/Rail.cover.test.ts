/* The menu on a row of the rail: moving it, putting it away, and ending an arranging. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { noServerAt } from '../../../test-setup';

noServerAt('/api/downloads/seen');

vi.mock('$lib/shell/session.svelte', () => ({ session: { isAdmin: true, isSignedIn: true } }));
vi.mock('$app/state', () => ({
	navigating: { to: null },
	page: { url: new URL('http://localhost/browse') }
}));
const slide = vi.hoisted(() => vi.fn());
vi.mock('$lib/shell/motion.svelte', async (original) => ({
	...(await original<typeof import('$lib/shell/motion.svelte')>()),
	slide
}));

import { words } from '$lib/design/testing.svelte';
import { DEFAULT_RAIL_ORDER } from './nav';
import Rail from './Rail.svelte';
import { rail } from './rail-state.svelte';

/** Longer than the rows take to slide. */
const SLID = 200;

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

beforeEach(() => {
	slide.mockReset();
	rail.reset();
	host = document.body.appendChild(document.createElement('div'));
	drawn = mount(Rail, { target: host }) as Record<string, unknown>;
	flushSync();
});

afterEach(() => {
	vi.useRealTimers();
	if (drawn) unmount(drawn, { outro: false });
	drawn = null;
	rail.reset();
	rail.editing = false;
	document.body.innerHTML = '';
});

const link = (id: string) => host.querySelector<HTMLElement>(`a[data-rail-row="${id}"]`);
const drawnOrder = () =>
	[...host.querySelectorAll<HTMLElement>('a[data-rail-row]')].map((one) => one.dataset.railRow);
const rows = () => [...document.querySelectorAll<HTMLElement>('.ui-menu [role="menuitem"]')];

/** Opens one row's menu and finds a line of it. */
async function line(id: string, label: string): Promise<HTMLElement> {
	link(id)!
		.closest('.row')!
		.querySelector('[data-context-menu-trigger]')!
		.dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true }));
	return vi.waitFor(() => {
		flushSync();
		const found = rows().find((one) => words(one) === label);
		if (!found) throw new Error(`no line called ${label}`);
		return found;
	});
}

async function choose(id: string, label: string): Promise<void> {
	(await line(id, label)).click();
	await vi.waitFor(() => {
		flushSync();
		expect(rows()).toHaveLength(0);
	});
}

describe("a row's menu", () => {
	it('moves the row a place up or down without starting an arranging', async () => {
		await choose('sites', 'Move up');
		expect(drawnOrder().slice(0, 3)).toEqual(['browse', 'sites', 'people']);
		expect(rail.editing).toBe(false);
		await choose('browse', 'Move down');
		expect(drawnOrder().slice(0, 3)).toEqual(['sites', 'browse', 'people']);
	});

	it('puts the row away, and leaves the others as they were', async () => {
		await choose('tags', 'Hide');
		expect(link('tags')).toBeNull();
		expect(rail.shows('tags')).toBe(false);
		expect(drawnOrder()).toEqual(
			DEFAULT_RAIL_ORDER.filter((id) => id !== 'tags' && rail.order.includes(id) && link(id))
		);
	});

	it('will not put away Settings, where things are put back', async () => {
		const hide = await line('settings', 'Hide');
		expect(hide.getAttribute('aria-disabled')).toBe('true');
		hide.click();
		flushSync();
		expect(link('settings')).not.toBeNull();
		expect(rail.shows('settings')).toBe(true);
	});

	it('starts an arranging, and ends it with what was moved kept', async () => {
		await choose('sites', 'Edit the sidebar');
		expect(rail.editing).toBe(true);
		rail.placeBy('people', 'sites', 'after');
		flushSync();

		await choose('people', 'Done');
		expect(rail.editing).toBe(false);
		expect(drawnOrder().slice(0, 3)).toEqual(['browse', 'sites', 'people']);
		expect(host.querySelector('.zone')).toBeNull();
	});
});

describe('moving rows quickly', () => {
	it('makes every move at once, and slides the rows only when they are at rest', async () => {
		vi.useFakeTimers();
		rail.editing = true;
		flushSync();
		const down = async () => {
			link('browse')!.dispatchEvent(
				new KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true, cancelable: true })
			);
			await vi.advanceTimersByTimeAsync(0);
			flushSync();
		};

		await down();
		await down();
		expect(drawnOrder().slice(0, 3)).toEqual(['people', 'sites', 'browse']);
		expect(slide, 'a slide began over another').toHaveBeenCalledOnce();

		await vi.advanceTimersByTimeAsync(SLID);
		await down();
		expect(drawnOrder()[3]).toBe('browse');
		expect(slide).toHaveBeenCalledTimes(2);
	});
});
