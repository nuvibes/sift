// SPDX-License-Identifier: AGPL-3.0-or-later
/*
 * One person's faces past the first page: a tab opened from deep in the other starts at its top,
 * and the page asked for last is the one drawn. Picking by a long press, and the menu's answer
 * about the faces picked alone. The server's answers are faked.
 */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import { SvelteURL } from 'svelte/reactivity';

const at = vi.hoisted(() => ({ url: null as unknown as URL }));
const server = vi.hoisted(() => ({
	posted: [] as { path: string; body: unknown }[],
	asked: [] as string[],
	/** Held answers, by the place asked for. */
	held: new Map<number, Promise<void>>()
}));

vi.mock('$app/state', () => ({
	page: {
		get url() {
			return at.url;
		},
		params: { id: 'person-1' },
		state: {}
	},
	navigating: { to: null, from: null, type: null, complete: null, delta: null, willUnload: false }
}));
vi.mock('$app/navigation', () => ({ goto: vi.fn(), replaceState: () => {}, pushState: () => {} }));
vi.mock('$lib/library/changes.svelte', async () => ({
	...(await vi.importActual<typeof import('$lib/library/changes.svelte')>(
		'$lib/library/changes.svelte'
	)),
	reloadOnLibraryChange: () => {}
}));

vi.mock('$lib/api/client', async (importActual) => ({
	...(await importActual<typeof import('$lib/api/client')>()),
	api: {
		get: vi.fn(async (path: string, options?: { query?: Record<string, unknown> }) => {
			if (path === '/faces/groups') return { groups: [], total: 0 };
			if (!path.startsWith('/faces/identified/people/')) return { jobs: [] };
			const attribution = options?.query?.attribution as string[];
			const named = attribution.includes('matched');
			const offset = Number(options?.query?.offset ?? 0);
			server.asked.push(`${named ? 'named' : 'suggested'} ${offset}`);
			await server.held.get(offset);
			return {
				items: [1, 2].map((nth) => ({
					track_id: `${named ? 'n' : 's'}${offset + nth}`,
					asset_id: `asset-${offset + nth}`,
					started_ms: 1000,
					ended_ms: 4000,
					picture_ms: 2500,
					art: 'a',
					person_id: 'person-1',
					person_name: 'Wren Halloway',
					confidence: null,
					attribution: named ? 'matched' : 'suggested',
					is_reference: false
				})),
				total: 200,
				offset,
				person_name: 'Wren Halloway',
				waiting: 200,
				confirmed: 0,
				matched: 200
			};
		}),
		post: vi.fn(async (path: string, options?: { body?: unknown }) => {
			server.posted.push({ path, body: options?.body });
			return { changed: 2, skipped: 0, decision_id: null };
		}),
		put: vi.fn(async () => ({})),
		del: vi.fn(async () => ({}))
	}
}));

import { PRESS_HOLD_MS } from '$lib/components/common/tile-gesture.svelte';
import IdentifiedForPerson from './IdentifiedForPerson.svelte';

let host: HTMLElement;
let mounted: Record<string, unknown> | null = null;

const words = (one: Element) => (one.textContent ?? '').replace(/[\uE000-\uF8FF]/g, '').trim();
const tile = (id: string) => document.querySelector<HTMLElement>(`[data-tile-id="${id}"]`);
const drawn = () =>
	[...document.querySelectorAll('[data-tile-id]')].map((one) => one.getAttribute('data-tile-id'));
const menuRows = () => [...document.querySelectorAll<HTMLElement>('[role="menuitem"]')];
const pickedCount = () => document.querySelectorAll('[data-tile-id] .selected-check').length;

async function settle() {
	for (let round = 0; round < 12; round += 1) {
		flushSync();
		await Promise.resolve();
	}
	await new Promise((done) => setTimeout(done, 0));
	flushSync();
}

async function open(show: string) {
	at.url = new SvelteURL(`http://localhost/organize/known-people/person-1?show=${show}`);
	host = document.createElement('div');
	document.body.append(host);
	mounted = mount(IdentifiedForPerson, { target: host }) as Record<string, unknown>;
	await vi.waitFor(async () => {
		await settle();
		expect(drawn()).toHaveLength(2);
	});
}

async function press(label: string) {
	document.querySelector<HTMLElement>(`button[aria-label="${label}"]`)!.click();
	await settle();
}

async function pick(id: string) {
	tile(id)!.dispatchEvent(
		new MouseEvent('click', { bubbles: true, cancelable: true, ctrlKey: true })
	);
	await settle();
}

beforeEach(() => {
	for (const name of ['setPointerCapture', 'releasePointerCapture', 'hasPointerCapture'] as const) {
		if (!(name in Element.prototype)) {
			Object.defineProperty(Element.prototype, name, { value: () => false, writable: true });
		}
	}
});

afterEach(() => {
	if (mounted) void unmount(mounted);
	mounted = null;
	host?.remove();
	document.body.innerHTML = '';
	server.posted.length = 0;
	server.asked.length = 0;
	server.held.clear();
});

it('starts the other tab at its top when it is opened from a later page', async () => {
	await open('suggested');
	await press('Next page');
	expect(drawn()).toEqual(['s61', 's62']);

	at.url.searchParams.set('show', 'named');
	await settle();

	expect(drawn()).toEqual(['n1', 'n2']);
	expect(server.asked).toEqual(['suggested 0', 'suggested 60', 'named 0']);
});

it('draws the page asked for last, whichever answers last', async () => {
	await open('named');
	let release = () => {};
	server.held.set(60, new Promise<void>((done) => (release = done)));

	await press('Next page');
	await press('Go to the last page');
	release();
	await settle();

	expect(drawn()).toEqual(['n181', 'n182']);
});

it('picks a face held down, and none where the browser took the press over', async () => {
	await open('named');
	const held = async (id: string, ends: string) => {
		tile(id)!.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, button: 0 }));
		if (ends === 'pointercancel') tile(id)!.dispatchEvent(new PointerEvent(ends));
		await new Promise((done) => setTimeout(done, PRESS_HOLD_MS + 20));
		if (ends === 'pointerup')
			tile(id)!.dispatchEvent(new PointerEvent(ends, { bubbles: true, button: 0 }));
		await settle();
	};

	await held('n1', 'pointercancel');
	expect(pickedCount()).toBe(0);
	await held('n2', 'pointerup');
	expect(pickedCount()).toBe(1);
	expect([...document.querySelectorAll('button')].map(words)).toContain('Not Wren (1)');
});

it('takes a No to the faces picked alone from the menu beside Yes, after asking', async () => {
	await open('suggested');
	await pick('s1');
	await pick('s2');
	document
		.querySelector('button[aria-label="More choices for these faces"]')!
		.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, button: 0 }));
	await vi.waitFor(() => expect(menuRows().map(words)).toContain('No'));
	const no = menuRows().find((one) => words(one) === 'No')!;
	no.focus();
	no.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight', bubbles: true }));
	await vi.waitFor(() => expect(menuRows().map(words)).toContain('The 2 selected'));

	menuRows()
		.find((one) => words(one) === 'The 2 selected')
		?.click();
	await settle();
	expect(server.posted).toEqual([]);
	[...document.querySelectorAll<HTMLButtonElement>('[role="alertdialog"] button')]
		.find((one) => words(one) === 'Clear the name Wren Halloway')!
		.click();
	await settle();

	expect(server.posted).toEqual([
		{
			path: '/faces/look-alikes/person-1/reject',
			body: { scope: 'picked', track_ids: ['s1', 's2'] }
		}
	]);
});
