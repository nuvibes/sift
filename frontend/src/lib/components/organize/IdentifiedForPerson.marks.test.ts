// SPDX-License-Identifier: AGPL-3.0-or-later
/*
 * What a face on a person's screen says of itself. A question wears the one mark. A named face
 * wears none, whoever gave the name, and says how the name came in when it is pointed at or read
 * out. Both old addresses open the one wall. The server's answers are faked.
 */
import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

const at = vi.hoisted(() => ({ url: new URL('http://localhost/organize/known-people/person-1') }));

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
const asked = vi.hoisted(() => [] as unknown[]);

/* A face Sift named, one a person confirmed that Sift learns from, and one named with its group. */
function face(id: string, over: Record<string, unknown>) {
	return {
		track_id: id,
		asset_id: `asset-${id}`,
		started_ms: 0,
		ended_ms: 0,
		art: 'a',
		person_id: 'person-1',
		person_name: 'Wren Halloway',
		confidence: null,
		named_by: null,
		is_reference: false,
		...over
	};
}
const NAMED = [
	face('sift', { attribution: 'matched', named_by: 'sift', confidence: 0.617 }),
	face('person', {
		attribution: 'confirmed',
		named_by: 'person',
		confidence: 1,
		is_reference: true
	}),
	face('group', { attribution: 'matched', named_by: 'person', confidence: 0.4 })
];
const ASKED = [face('asked', { attribution: 'suggested', confidence: 0.5 })];

vi.mock('$lib/api/client', async (importActual) => ({
	...(await importActual<typeof import('$lib/api/client')>()),
	api: {
		get: vi.fn(async (path: string, options?: { query?: { attribution?: string[] } }) => {
			if (!path.startsWith('/faces/identified/people/')) return { jobs: [] };
			asked.push(options?.query?.attribution);
			const items = options?.query?.attribution?.includes('matched') ? NAMED : ASKED;
			return {
				items,
				total: items.length,
				offset: 0,
				person_name: 'Wren Halloway',
				waiting: 1,
				confirmed: 1,
				matched: 2
			};
		}),
		post: vi.fn(async () => ({})),
		put: vi.fn(async () => ({})),
		del: vi.fn(async () => ({}))
	}
}));

import IdentifiedForPerson from './IdentifiedForPerson.svelte';
import codepoints from '$lib/generated/icon-codepoints.json';

let host: HTMLElement;
let mounted: Record<string, unknown> | null = null;

afterEach(() => {
	if (mounted) void unmount(mounted);
	mounted = null;
	host?.remove();
	document.body.innerHTML = '';
	asked.length = 0;
});

const glyph = (name: keyof typeof codepoints) =>
	String.fromCodePoint(parseInt(codepoints[name], 16));

/** Each crop's marks on a tab, as the glyphs drawn. */
async function marksOn(show: string): Promise<string[][]> {
	at.url = new URL(`http://localhost/organize/known-people/person-1?show=${show}`);
	host = document.createElement('div');
	document.body.append(host);
	mounted = mount(IdentifiedForPerson, { target: host }) as Record<string, unknown>;
	await vi.waitFor(() => {
		flushSync();
		expect(host.querySelectorAll('ul.faces > li').length).toBeGreaterThan(0);
	});
	return [...host.querySelectorAll('ul.faces > li')].map((crop) =>
		[...crop.querySelectorAll('.face-mark')].map(
			(mark) => mark.querySelector('.icon')?.textContent ?? ''
		)
	);
}

/** What a named crop says when its foot is pointed at. */
async function saysOn(crop: number): Promise<string> {
	document.querySelectorAll('[role="tooltip"]').forEach((bubble) => bubble.remove());
	const foot = host.querySelectorAll('ul.faces > li')[crop].querySelector('.when');
	foot?.closest('.wrap')?.dispatchEvent(new PointerEvent('pointermove', { bubbles: true }));
	let words = '';
	await vi.waitFor(() => {
		flushSync();
		words = document.querySelector('[role="tooltip"]')?.textContent?.trim() ?? '';
		expect(words).not.toBe('');
	});
	foot?.closest('.wrap')?.dispatchEvent(new PointerEvent('pointerleave'));
	return words.replace(/\s+/g, ' ');
}

const readOut = () =>
	[...host.querySelectorAll('ul.faces > li [aria-label*="found at"]')].map((one) =>
		one.getAttribute('aria-label')
	);

it('draws the question on a face waiting for an answer', async () => {
	expect(await marksOn('suggested')).toEqual([[glyph('help')]]);
	expect(readOut()).toEqual(['Needs your input, found at 0:00']);
});

it.each(['named', 'matched', 'confirmed'])(
	'opens one wall of every named face, with no mark on any, from ?show=%s',
	async (show) => {
		expect(await marksOn(show)).toEqual([[], [], []]);
		expect(asked).toEqual([['matched', 'confirmed']]);

		const tabs = [...host.querySelectorAll('nav a[href*="?show="]')];
		expect(tabs.map((one) => one.getAttribute('href')?.split('?')[1])).toEqual([
			'show=suggested',
			'show=named'
		]);
		expect(tabs.map((one) => one.getAttribute('aria-current'))).toEqual([null, 'page']);
		expect(tabs[1].textContent).toMatch(/Recognized\s*3/);
	}
);

it('says who gave each name, how sure Sift was of its own, and which faces Sift learns from', async () => {
	await marksOn('named');

	expect(readOut()).toEqual([
		'Recognized by Sift, 62% sure, found at 0:00',
		'Named by hand, found at 0:00, Sift uses this face to recognize Wren',
		'Named by hand, found at 0:00'
	]);
	expect(await saysOn(0)).toBe('Recognized by Sift, 62% sure');
	expect(await saysOn(1)).toBe('Named by handSift uses this face to recognize Wren.');
	expect(await saysOn(2)).toBe('Named by hand');
});
