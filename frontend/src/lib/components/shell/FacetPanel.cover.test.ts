// SPDX-License-Identifier: AGPL-3.0-or-later
/* The Added column's days, which dimension each column shows, and a search the server refuses. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createRawSnippet, flushSync, mount, unmount, type ComponentProps } from 'svelte';

const mocks = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock('$lib/api/client', async (real) => {
	const actual = await real<typeof import('$lib/api/client')>();
	return { ...actual, api: { ...actual.api, get: mocks.get } };
});
vi.mock('$lib/shell/session.svelte', () => ({ session: { isAdmin: true } }));

import { words } from '$lib/design/testing.svelte';
import { noServerAt, pressWithMouse } from '../../../test-setup';
import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import { facetCounts } from './facet-counts.svelte';
import { pinnedFilterTypes, rememberPinnedFilterTypes } from '$lib/shell/interface-state.svelte';
import FacetPanel from './FacetPanel.svelte';

/* A pin is kept on the account, which is not what these are about. */
noServerAt('/api/settings/interface');

type Asked = { query?: { facet?: string | string[]; match?: string } };

let host: HTMLElement;
let drawn: Record<string, unknown> | undefined;
const onset = vi.fn();

function draw(more: Partial<ComponentProps<typeof FacetPanel>> = {}): void {
	drawn = mount(FacetPanel, {
		target: host,
		props: { query: {}, onpick: () => {}, onset, stance: () => 'off', chosen: () => [], ...more }
	}) as Record<string, unknown>;
	flushSync();
}

async function settle(): Promise<void> {
	for (let turn = 0; turn < 12; turn += 1) await Promise.resolve();
	flushSync();
}

const headings = () => [...host.querySelectorAll<HTMLElement>('.column .ui-select')];
const columns = () => headings().map(words);
const named = (label: string) =>
	host.querySelector<HTMLButtonElement>(`button[aria-label="${label}"]`)!;
const options = () => [...document.querySelectorAll<HTMLElement>('.ui-select-item')];

async function openChooser(at: number): Promise<void> {
	pressWithMouse(headings()[at]);
	await vi.waitFor(() => {
		flushSync();
		expect(options().length).toBeGreaterThan(0);
	});
}

function option(label: string): HTMLElement {
	const found = options().find(
		(one) => words(one.querySelector('.ui-select-item-label')) === label
	);
	if (!found) throw new Error(`no ${label} among ${options().map(words).join(', ')}`);
	return found;
}

beforeEach(() => {
	for (const name of ['setPointerCapture', 'releasePointerCapture', 'hasPointerCapture']) {
		if (!(name in Element.prototype)) {
			Object.defineProperty(Element.prototype, name, { configurable: true, value: () => false });
		}
	}
	mocks.get.mockImplementation(async (_: string, { query }: Asked = {}) => ({
		columns: [query?.facet ?? []].flat().map((facet) => ({ facet, values: [] })),
		facet: query?.facet,
		values: []
	}));
	host = document.body.appendChild(document.createElement('div'));
});

afterEach(async () => {
	vi.useRealTimers();
	if (drawn) await unmount(drawn, { outro: false });
	drawn = undefined;
	document.body.innerHTML = '';
	localStorage.clear();
	facetCounts.reset();
	mocks.get.mockReset();
	onset.mockReset();
});

describe('the Added column', () => {
	const added = (query: Record<string, string | string[]>, total?: number) =>
		draw({ lead: ['added'], query, total });
	const when = () => host.querySelector<HTMLElement>('.when')!;
	const clear = () => [...when().querySelectorAll('button')].find((one) => words(one) === 'Clear');

	function step(end: number, key: string): void {
		const day = when().querySelectorAll<HTMLElement>('[data-segment="day"]')[end];
		day.focus();
		day.dispatchEvent(new KeyboardEvent('keydown', { key, bubbles: true, cancelable: true }));
		flushSync();
	}

	it('filters by both days as one range', () => {
		added({ added: '2026-03-04..2026-03-09' });
		step(0, 'ArrowUp');
		expect(onset).toHaveBeenCalledExactlyOnceWith('added', '2026-03-05..2026-03-09');
	});

	it('reads the last of a filter written twice, as the server does', () => {
		added({ added: ['2020-01-01..2020-01-02', '2026-03-04..2026-03-09'] });
		step(1, 'ArrowUp');
		expect(onset).toHaveBeenCalledExactlyOnceWith('added', '2026-03-04..2026-03-10');
	});

	it('is taken off by Clear, offered only while a day is chosen', async () => {
		added({ added: '2026-03-04..' });
		clear()!.click();
		expect(onset).toHaveBeenCalledExactlyOnceWith('added', '');
		await unmount(drawn!, { outro: false });
		added({});
		expect(clear()).toBeUndefined();
	});

	it('says how many files are left in place of a list, once that is known', async () => {
		added({}, 1204);
		await settle();
		const said = () => words(host.querySelector('.column .none'));
		expect(said()).toBe('1,204 files');
		await unmount(drawn!, { outro: false });
		added({});
		await settle();
		expect(said()).toBe('Counting\u2026');
	});
});

describe('the filters on a phone', () => {
	beforeEach(() => {
		phoneWidth.yes = true;
	});
	afterEach(() => {
		phoneWidth.yes = false;
	});

	it('counts only the filter that is open, and keeps the columns a desktop left', async () => {
		localStorage.setItem('sift.filters.columns.asset', 'size,rating,media,tags,people');
		draw({ chosen: (facet) => (facet === 'tags' ? ['beach'] : []) });
		await settle();
		mocks.get.mockClear();
		expect(host.querySelector('.bar-panel')).toBeNull();
		expect(words(host.querySelector('[data-facet="tags"] .says'))).toBe('beach');

		host.querySelector<HTMLElement>('[data-facet="tags"]')!.click();
		await settle();
		const asked = mocks.get.mock.calls.map(([, options]) => (options as Asked).query?.facet);
		expect(asked).toEqual([['tags']]);
		expect(localStorage.getItem('sift.filters.columns.asset')).toBe(
			'size,rating,media,tags,people'
		);
	});

	it('pins a filter to the top of the rows, in the record the chooser reads', async () => {
		rememberPinnedFilterTypes([]);
		draw({});
		await settle();
		const first = () => host.querySelector<HTMLElement>('.facet-row')!.dataset.facet;
		const press = (name: RegExp) =>
			[...host.querySelectorAll<HTMLElement>('.pin button')]
				.find((one) => name.test(one.getAttribute('aria-label') ?? ''))!
				.click();
		expect(first()).not.toBe('tags');
		press(/^Pin Tags /);
		await settle();
		expect([first(), pinnedFilterTypes()]).toEqual(['tags', ['tags']]);
		press(/^Unpin Tags$/);
		await settle();
		expect(pinnedFilterTypes()).toEqual([]);
		expect(first()).not.toBe('tags');
	});

	it('says under the rows that nothing matches', () => {
		draw({ none: 'No files match these filters.' });
		expect(words(host.querySelector('.limit'))).toContain('No files match these filters.');
	});
});

describe('which dimension a column shows', () => {
	it('is chosen from its heading, the others staying where they were', async () => {
		draw();
		expect(columns()).toEqual(['Media type', 'Tags', 'People', 'Folder', 'Rating']);
		await openChooser(1);
		pressWithMouse(option('Added'));
		flushSync();
		expect(columns()).toEqual(['Media type', 'Added', 'People', 'Folder', 'Rating']);
	});

	it('trades places with a column that already shows it', async () => {
		draw();
		await openChooser(0);
		pressWithMouse(option('Folder'));
		flushSync();
		expect(columns()).toEqual(['Folder', 'Tags', 'People', 'Media type', 'Rating']);
	});

	it('pages five on and five back, and stops at the first', () => {
		draw();
		const first = columns();
		expect(named('Show earlier filters').disabled).toBe(true);
		named('Show further filters').click();
		flushSync();
		expect(columns().filter((one) => first.includes(one))).toEqual([]);
		named('Show earlier filters').click();
		flushSync();
		expect(columns()).toEqual(first);
		expect(named('Show earlier filters').disabled).toBe(true);
	});

	it('says why a filter is not offered here, under its own mark, and does not choose it', async () => {
		draw({ fixed: ['media'] });
		const before = columns();
		await openChooser(0);
		document.querySelector<HTMLInputElement>('.ui-select-filter input')!.value = 'media type';
		document
			.querySelector('.ui-select-filter input')!
			.dispatchEvent(new Event('input', { bubbles: true }));
		flushSync();
		const greyed = option('Media type');
		expect(words(greyed.querySelector('.ui-select-item-note'))).not.toBe('');
		expect(greyed.querySelector('.ui-select-item-preview .icon')).not.toBeNull();
		expect(greyed.querySelector('.ui-select-pin'), 'it can be pinned').toBeNull();
		pressWithMouse(greyed);
		flushSync();
		expect(columns()).toEqual(before);
	});

	it('comes first in the list once it is pinned there', async () => {
		draw();
		await openChooser(0);
		const last = words(options()[1].querySelector('.ui-select-item-label'));
		expect(words(options()[0])).not.toContain(last);
		option(last).querySelector<HTMLElement>('.ui-select-pin')!.click();
		flushSync();
		expect(words(options()[0].querySelector('.ui-select-item-label'))).toBe(last);
		expect(columns()[0], 'the pin also chose it').toBe('Media type');
	});
});

it('draws what it is told the columns are about above them', () => {
	draw({ head: createRawSnippet(() => ({ render: () => '<b>every player</b>' })) });
	const head = host.querySelector('.head')!;
	expect(words(head)).toBe('every player');
	expect(
		head.compareDocumentPosition(host.querySelector('.columns')!) & Node.DOCUMENT_POSITION_FOLLOWING
	).toBeTruthy();
});

it('keeps the matches it holds when the server refuses the search', async () => {
	mocks.get.mockImplementation(async (_: string, { query }: Asked = {}) => {
		if (query?.match !== undefined) throw new Error('down');
		const values = [
			{ value: 'f1', label: 'bunny hill', count: 8 },
			{ value: 'f2', label: 'marsh', count: 3 }
		];
		return { columns: [query?.facet ?? []].flat().map((facet) => ({ facet, values })) };
	});
	draw({ lead: ['in'] });
	await settle();
	const names = () =>
		[...host.querySelectorAll('.column:first-child .value .name')].map((one) => words(one));
	expect(names()).toEqual(['bunny hill', 'marsh']);

	vi.useFakeTimers();
	const box = host.querySelector<HTMLInputElement>('.column input.narrow')!;
	box.value = 'bunny';
	box.dispatchEvent(new Event('input', { bubbles: true }));
	flushSync();
	await vi.advanceTimersByTimeAsync(200);
	await settle();
	expect(mocks.get.mock.calls.filter(([, one]) => (one as Asked).query?.match)).toHaveLength(1);
	expect(names()).toEqual(['bunny hill']);
});
