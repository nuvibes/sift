// SPDX-License-Identifier: AGPL-3.0-or-later
/* The typed filters on the bar and their editor, the screen's own controls on it, and what it
   reopens. The address is a value this file sets; where the bar navigates is the assertion. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createRawSnippet, flushSync, mount, unmount } from 'svelte';
import { pressWithMouse } from '../../../test-setup';
import type { ParsedClause, ParsedQuery } from '$lib/search/search.svelte';

const held = vi.hoisted(() => ({
	url: new URL('http://x/browse'),
	gone: [] as string[],
	parsed: null as unknown
}));

vi.mock('$app/state', () => ({
	get page() {
		return { url: held.url };
	}
}));
vi.mock('$app/navigation', () => ({
	goto: vi.fn((where: URL | string) => {
		held.gone.push(String(where));
		return Promise.resolve();
	})
}));
vi.mock('$lib/api/client', () => ({
	api: {
		get: vi.fn(async (path: string, options?: { query?: Record<string, unknown> }) => {
			if (path === '/search/parse') return held.parsed;
			if (path === '/assets/facets/columns') {
				const columns = [options?.query?.facet ?? ''].flat().map(String);
				return { columns: columns.map((facet) => ({ facet, values: [] })) };
			}
			return { items: [] };
		}),
		post: vi.fn(async () => ({})),
		patch: vi.fn(async () => ({})),
		del: vi.fn(async () => ({}))
	},
	ApiError: class extends Error {}
}));
vi.mock('$lib/shell/session.svelte', () => ({ session: { isAdmin: true } }));

import { words } from '$lib/design/testing.svelte';
import type { Verb } from '$lib/components/common/verbs';
import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import { savedSearches } from '$lib/search/saved-searches.svelte';
import Separator from '$lib/components/common/Separator.svelte';
import FilterBar from './FilterBar.svelte';
import { columnsKey } from './facet-counts.svelte';
import { keptClear } from './kept-clear.svelte';
import { FILTERS_PANEL, PHONE_SHEET, screenBar } from './screen-bar.svelte';

/* jsdom has no pointer capture, and the primitives release it on the way down. */
for (const name of ['setPointerCapture', 'releasePointerCapture', 'hasPointerCapture'] as const) {
	if (!(name in Element.prototype)) {
		Object.defineProperty(Element.prototype, name, { value: () => false, writable: true });
	}
}

type Tools = Parameters<typeof screenBar.publish>[1];

const owner = Symbol('a screen');
let host: HTMLElement;
let drawn: Record<string, unknown> | undefined;

function clause(query: string, more: Partial<ParsedClause> = {}): ParsedClause {
	const [field, value] = query.split(':');
	return {
		field,
		match: 'any',
		negated: false,
		present: null,
		query,
		values: [value],
		...more
	};
}

function answer(clauses: ParsedClause[], more: Partial<ParsedQuery> = {}): void {
	held.parsed = { text: '', clauses, terms: {}, problems: [], ...more };
}

async function settle(): Promise<void> {
	for (let turn = 0; turn < 8; turn += 1) {
		await Promise.resolve();
		flushSync();
	}
}

async function draw(at = '', tools: Tools = { filterable: true }): Promise<void> {
	held.url = new URL(`http://x/browse${at}`);
	screenBar.publish(owner, tools);
	drawn = mount(FilterBar, { target: host }) as Record<string, unknown>;
	await settle();
}

function chips(): HTMLElement[] {
	return [...host.querySelectorAll<HTMLElement>('.filters .chip')];
}

/** The chip on the bar reading exactly this, its cross and box left out. */
function chip(said: string): HTMLElement {
	const found = chips().find((one) => words(one) === said);
	if (!found) throw new Error(`no chip "${said}" among ${chips().map(words).join(' / ')}`);
	return found;
}

async function press(within: Element, selector: string): Promise<void> {
	const target = within.querySelector<HTMLElement>(selector);
	if (!target) throw new Error(`nothing to press at ${selector}`);
	target.click();
	await settle();
}

function editor(): HTMLElement | null {
	return host.querySelector<HTMLElement>('[aria-label="Edit this filter"]');
}

/** The typed query the last navigation carried. */
function asked(): string | null {
	const last = held.gone.at(-1);
	if (last === undefined) throw new Error('the bar went nowhere');
	return new URL(last, 'http://x').searchParams.get('q');
}

async function matchBy(label: string): Promise<void> {
	pressWithMouse(editor()?.querySelector('.ui-select'));
	await settle();
	const row = [...document.querySelectorAll<HTMLElement>('.ui-select-item')].find(
		(one) => words(one) === label
	);
	expect(row, `no way to match called ${label}`).toBeTruthy();
	pressWithMouse(row);
	await settle();
}

async function apply(): Promise<void> {
	[...(editor()?.querySelectorAll('button') ?? [])].find((one) => words(one) === 'Apply')?.click();
	await settle();
}

beforeEach(() => {
	// The chips and what acts on them are what this file reads, so the bar is pinned.
	localStorage.setItem('sift.filters.bar.pinned', 'yes');
	held.gone.length = 0;
	answer([]);
	savedSearches.items = [];
	savedSearches.loaded = true;
	savedSearches.editing = null;
	host = document.createElement('div');
	document.body.append(host);
});

afterEach(async () => {
	if (drawn) await unmount(drawn, { outro: false });
	drawn = undefined;
	document.body.innerHTML = '';
	screenBar.release(owner);
	screenBar.close();
	savedSearches.items = [];
	savedSearches.loaded = false;
	savedSearches.editing = null;
	keptClear.row = null;
	phoneWidth.yes = false;
	localStorage.clear();
	vi.restoreAllMocks();
});

describe('a typed filter on the bar', () => {
	it('takes off the one filter whose cross is pressed, keeping the rest and the words', async () => {
		answer([clause('tags:beach'), clause('media:video')], { text: 'dusk' });
		await draw('?q=tags:beach media:video dusk');
		await press(chip('tags: beach'), '.remove');
		expect(asked()).toBe('media:video dusk');
	});

	it('leaves no typed query in the address once its last filter goes', async () => {
		answer([clause('tags:beach')]);
		await draw('?q=tags:beach&fav=yes');
		await press(chip('tags: beach'), '.remove');
		expect(asked()).toBeNull();
		expect(held.gone.at(-1)).toContain('fav=yes');
	});

	it('marks a value the server could not read, and only that one', async () => {
		answer([clause('added:someday'), clause('tags:beach')], {
			problems: [{ field: 'added', value: 'someday', reason: 'not a date' }]
		} as Partial<ParsedQuery>);
		await draw('?q=added:someday tags:beach');
		expect(chip('added: someday').className).toContain('state');
		expect(chip('tags: beach').className).not.toContain('state');
	});

	it('says a presence question whole, a missing one refused but not struck through', async () => {
		answer([
			clause('tags:any', { present: true, values: [] }),
			clause('-people', { field: 'people', present: false, values: [] })
		]);
		await draw('?q=tags:any -people');
		const said = chips().map(words);
		expect(said[0]).toBe('tags: Has tags');
		expect(said[1]).toBe('people: No people');
		expect(chips()[1].className).toContain('refused');
		expect(chips()[1].querySelector('.struck')).toBeNull();
	});
});

describe('the editor under a typed filter', () => {
	beforeEach(async () => {
		answer([clause('tags:beach'), clause('media:video')], { text: 'dusk' });
		await draw('?q=tags:beach media:video dusk');
	});

	it('opens on the filter pressed, holding its values, and shuts on a second press', async () => {
		expect(editor()).toBeNull();
		await press(chip('tags: beach'), '.body');
		expect(editor()?.querySelector('input')?.value).toBe('beach');
		await press(chip('tags: beach'), '.body');
		expect(editor()).toBeNull();
	});

	it('writes the changed values in place, leaving the other filters and the words', async () => {
		await press(chip('tags: beach'), '.body');
		const box = editor()!.querySelector('input')!;
		box.value = 'pier, dusk sky';
		box.dispatchEvent(new Event('input', { bubbles: true }));
		await matchBy('all of');
		await apply();
		expect(asked()).toBe('tags:pier,"dusk sky" media:video dusk');
		expect(editor(), 'the editor stayed up after Apply').toBeNull();
	});

	it('hides the values for a filter that takes none', async () => {
		await press(chip('tags: beach'), '.body');
		await matchBy('has none');
		expect(editor()?.querySelector('input')).toBeNull();
		await apply();
		expect(asked()).toBe('-tags media:video dusk');
	});

	it('takes the filter off when it is applied with no values', async () => {
		await press(chip('tags: beach'), '.body');
		const box = editor()!.querySelector('input')!;
		box.value = ' ';
		box.dispatchEvent(new Event('input', { bubbles: true }));
		await apply();
		expect(asked()).toBe('media:video dusk');
	});
});

it('offers no editor on a filter it could not write back unchanged', async () => {
	answer([clause('(tags:beach OR people:any)', { field: null, values: ['beach'] })]);
	await draw('?q=x');
	expect(chips()).toHaveLength(1);
	expect(chips()[0].querySelector('button.body')).toBeNull();
	expect(chips()[0].querySelector('.remove')).not.toBeNull();
});

describe("the screen's own controls on the row", () => {
	const panel = (id: string, label: string, more = {}) => ({
		id,
		label,
		icon: 'settings' as const,
		content: Separator as never,
		...more
	});

	it('draws a button for each trailing panel, which opens it and shuts it', async () => {
		await draw('', {
			filterable: true,
			panels: [
				panel('looks', 'How it looks'),
				panel('first', 'Drawn at the front', { lead: true }),
				panel('keys', 'Drawn at the top', { atTheTop: true })
			]
		});
		const tools = host.querySelector('.tools')!;
		expect([...tools.querySelectorAll('button')].map((one) => one.ariaLabel)).toEqual([
			'How it looks'
		]);
		await press(tools, '[aria-label="How it looks"]');
		expect(screenBar.open).toBe('looks');
		expect(tools.querySelector('button')?.getAttribute('aria-pressed')).toBe('true');
		expect(host.querySelector('.drawer.down')).not.toBeNull();
		await press(tools, '[aria-label="How it looks"]');
		expect(screenBar.open).toBeNull();
	});

	it('names what is filtered when it is not the screen, with no cross on the name', async () => {
		await draw('', { filterable: true, narrowingName: 'Cell 2' });
		expect(chip('Cell 2').querySelector('.remove')).toBeNull();
	});

	it("answers a right-click on a thing's chip with that thing's verbs", async () => {
		const run = vi.fn();
		const chipVerbs = vi.fn((field: string): Verb[] =>
			field === 'tags' ? [{ id: 'open', label: 'Open the tag', icon: 'shoppingmode', run }] : []
		);
		await draw('?tags=beach&fav=yes', { filterable: true, chipVerbs });
		expect(chipVerbs).toHaveBeenCalledWith('tags', 'beach', 'beach');
		const doors = host.querySelectorAll('[data-context-menu-trigger]');
		expect(doors).toHaveLength(1);
		expect(words(doors[0])).toContain('tags: beach');
		doors[0].dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true }));
		await vi.waitFor(() => expect(document.querySelector('[role="menuitem"]')).not.toBeNull());
		const menu = document.querySelector('[role="menu"]')!;
		expect(menu.getAttribute('aria-label')).toBe('Actions for beach');
		const row = menu.querySelector<HTMLElement>('[role="menuitem"]')!;
		expect(words(row)).toBe('Open the tag');
		pressWithMouse(row);
		await vi.waitFor(() => expect(run).toHaveBeenCalledWith(['beach']));
	});

	it("draws the screen's extras beside the name and at the end of the row", async () => {
		const mark = (said: string) => createRawSnippet(() => ({ render: () => `<i>${said}</i>` }));
		await draw('', { filterable: true, besideTheName: mark('hush'), extra: mark('extra') });
		expect(words(host.querySelector('.filters i'))).toBe('hush');
		expect(words(host.querySelector('.tools i'))).toBe('extra');
	});
});

describe('the filter panel', () => {
	it('comes back open where it was left open, on a wall that filters', async () => {
		localStorage.setItem('sift.filters.panel', 'open');
		await draw();
		expect(screenBar.open).toBe(FILTERS_PANEL);
	});

	it("stays shut on a phone, which has a sheet in its place, and keeps the wide window's answer", async () => {
		localStorage.setItem('sift.filters.panel', 'open');
		phoneWidth.yes = true;
		await draw();
		expect(screenBar.open).toBeNull();
		expect(localStorage.getItem('sift.filters.panel')).toBe('open');
		phoneWidth.yes = false;
		await settle();
		expect(screenBar.open).toBe(FILTERS_PANEL);
	});

	it('is put away as its window narrows to a phone, and is back as it widens', async () => {
		await draw();
		screenBar.show(FILTERS_PANEL);
		await settle();
		phoneWidth.yes = true;
		await settle();
		expect(screenBar.open).toBeNull();
		screenBar.show(PHONE_SHEET);
		await settle();
		expect(screenBar.open).toBe(PHONE_SHEET);
		screenBar.close();
		phoneWidth.yes = false;
		await settle();
		expect(screenBar.open).toBe(FILTERS_PANEL);
	});

	it('stays shut on arrival at a screen with nothing to filter', async () => {
		localStorage.setItem('sift.filters.panel', 'open');
		await draw('', { filterable: 'Nothing here' });
		expect(screenBar.open).toBeNull();
		expect(localStorage.getItem('sift.filters.panel')).toBe('open');
	});

	it('hangs clear of the title row below the bar, and follows it when the window changes', async () => {
		const title = document.createElement('h1');
		let foot = 90.4;
		title.getBoundingClientRect = () => ({ bottom: foot }) as DOMRect;
		keptClear.row = title;
		await draw();
		screenBar.show(FILTERS_PANEL);
		await settle();
		const row = host.querySelector<HTMLElement>('.bar-row')!;
		expect(row.style.getPropertyValue('--panel-clear')).toBe('90px');
		foot = -20;
		window.dispatchEvent(new Event('resize'));
		flushSync();
		expect(row.style.getPropertyValue('--panel-clear')).toBe('0px');
	});

	describe('its span of days', () => {
		beforeEach(async () => {
			localStorage.setItem(columnsKey('asset'), 'added');
			await draw('?added=2026-01-02..2026-02-03&fav=yes&offset=60', {
				filterable: true,
				count: 12
			});
			screenBar.show(FILTERS_PANEL);
			await settle();
		});

		it('counts what it matches by the number the screen shows', () => {
			expect(words(host.querySelector('.column'))).toContain('12 files');
		});

		it('writes the whole span as one filter when a day changes', async () => {
			const day = host.querySelector<HTMLElement>('.when [data-segment="day"]')!;
			day.focus();
			day.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowUp', bubbles: true }));
			await settle();
			const went = new URL(held.gone.at(-1) ?? '', 'http://x').searchParams;
			expect(went.getAll('added')).toEqual(['2026-01-03..2026-02-03']);
			expect(went.get('fav')).toBe('yes');
			expect(went.has('offset'), 'the old page was kept').toBe(false);
		});

		it('takes the span off whole with Clear', async () => {
			const clear = [...host.querySelectorAll<HTMLElement>('.when button')].find(
				(one) => words(one) === 'Clear'
			);
			clear?.click();
			await settle();
			const went = new URL(held.gone.at(-1) ?? '', 'http://x').searchParams;
			expect(went.has('added')).toBe(false);
			expect(went.get('fav')).toBe('yes');
		});
	});

	it('switches any-of to all-of on the draft of a saved filter, not on the screen', async () => {
		savedSearches.items = [
			{ id: 'kept', name: 'Evenings', query: 'tags=beach%7Cpier', kind: 'asset' }
		];
		await draw('?fav=yes');
		screenBar.show(FILTERS_PANEL);
		savedSearches.editing = {
			id: 'kept',
			name: 'Evenings',
			draft: 'tags=beach%7Cpier',
			kind: 'asset'
		};
		await settle();
		const edit = host.querySelector('[aria-label="Editing a saved filter"]')!;
		await press(edit, '[aria-label="Any of these tags"]');
		expect(new URLSearchParams(savedSearches.editing?.draft).get('tags')).toBe('beach,pier');
		expect(held.gone).toEqual([]);
	});
});

it('says the words searched for over the wall on a phone, unpinned, and takes them off', async () => {
	phoneWidth.yes = true;
	localStorage.removeItem('sift.filters.bar.pinned');
	held.parsed = { text: 'harbour lights', clauses: [], terms: {}, problems: [] };
	await draw('?q=harbour+lights');
	expect(words(host.querySelector('.filters .chip'))).toContain('harbour lights');
	await press(host, '[aria-label="Remove the words harbour lights"]');
	expect(held.gone).toEqual(['/browse?']);
});

it("tells the screen the order chosen in the phone's sheet", async () => {
	phoneWidth.yes = true;
	const onSort = vi.fn();
	await draw('', {
		filterable: true,
		sorts: [
			{ value: 'newest', label: 'Newest first' },
			{ value: 'oldest', label: 'Oldest first' }
		],
		sort: 'newest',
		onSort
	});
	screenBar.show(PHONE_SHEET);
	await settle();
	pressWithMouse(document.querySelector('.phone-sheet .ui-select'));
	await settle();
	const row = [...document.querySelectorAll<HTMLElement>('.ui-select-item')].find((one) =>
		words(one).includes('Oldest first')
	);
	pressWithMouse(row);
	await settle();
	expect(onSort).toHaveBeenCalledExactlyOnceWith('oldest');
});

describe('a search that holds all the filters it can', () => {
	async function answerColumns(): Promise<void> {
		const { api } = await import('$lib/api/client');
		vi.mocked(api.get).mockImplementation((async (
			path: string,
			options?: { query?: Record<string, unknown> }
		) => {
			if (path === '/search/parse') return held.parsed;
			if (path !== '/assets/facets/columns') return { items: [] };
			return {
				most_filters: 3,
				columns: [options?.query?.facet ?? ''].flat().map((facet) => ({
					facet,
					values: [{ value: 'cove', label: 'cove', count: 2 }],
					problems: []
				}))
			};
		}) as never);
	}

	function greyed(): number {
		return host.querySelectorAll('.column .value:disabled').length;
	}

	it("counts the typed filters and the clicked ones, never the words or the screen's own", async () => {
		await answerColumns();
		answer([clause('people:wren')], { text: 'sunset', filters: 1 });
		await draw('?q=sunset+people:wren&tags=beach', {
			filterable: true,
			query: { sites: 'one' }
		} as Tools);
		screenBar.open = FILTERS_PANEL;
		await settle();
		await settle();
		expect(greyed()).toBe(0);
		const { api } = await import('$lib/api/client');
		const asked = vi.mocked(api.get).mock.calls.filter(([to]) => to === '/assets/facets/columns');
		expect(asked.at(-1)?.[1]?.query).toMatchObject({ sites: 'one', own: 'sites' });
	});

	it("counts every column within the page's own files, beside what was chosen there", async () => {
		await answerColumns();
		answer([]);
		await draw('?people=wren', { filterable: true, query: { people: 'ada' } } as Tools);
		screenBar.open = FILTERS_PANEL;
		await settle();
		await settle();
		const { api } = await import('$lib/api/client');
		const over = (facet: string) =>
			vi
				.mocked(api.get)
				.mock.calls.filter(([to]) => to === '/assets/facets/columns')
				.map(([, options]) => options?.query as Record<string, unknown>)
				.findLast((asked) => [asked.facet].flat().includes(facet))?.people;
		expect(over('tags'), 'the wall shows both, so the counts are of both').toEqual(['wren', 'ada']);
		expect(over('people'), 'their column counted the whole library').toBe('ada');
	});

	it('greys what is left once a person has chosen the most', async () => {
		await answerColumns();
		answer([clause('people:wren')], { text: 'sunset', filters: 1 });
		await draw('?q=sunset+people:wren&tags=beach|pier', {
			filterable: true,
			query: { sites: 'one' }
		} as Tools);
		screenBar.open = FILTERS_PANEL;
		await settle();
		await settle();
		expect(greyed()).toBeGreaterThan(0);
		expect(host.querySelector('.limit')?.textContent).toContain('the 3 filters a search can hold');
	});

	it('leaves every row pressable one filter below', async () => {
		await answerColumns();
		answer([], { text: 'sunset', filters: 0 });
		await draw('?q=sunset&tags=beach|pier');
		screenBar.open = FILTERS_PANEL;
		await settle();
		await settle();
		expect(host.querySelectorAll('.column .value').length).toBeGreaterThan(0);
		expect(greyed()).toBe(0);
	});

	/** The rows not ticked, one from each column, in the order drawn. */
	function rows(): HTMLButtonElement[] {
		return [...host.querySelectorAll<HTMLButtonElement>('.column .value')].filter(
			(one) => !one.disabled
		);
	}

	it('keeps both of two presses with no gap, the second in the address of the first', async () => {
		await answerColumns();
		answer([], { text: '', filters: 0 });
		await draw('?tags=beach');
		screenBar.open = FILTERS_PANEL;
		await settle();
		await settle();
		const [one, other] = rows();
		held.gone = [];
		one.click();
		other.click();
		await settle();
		expect(held.gone).toHaveLength(2);
		expect(held.gone.map((at) => at.split('cove').length - 1)).toEqual([1, 2]);
		expect(held.gone[1]).toContain('beach');
	});

	it('takes a pick back off with a second press before its address has landed', async () => {
		await answerColumns();
		answer([], { text: '', filters: 0 });
		await draw('?tags=beach');
		screenBar.open = FILTERS_PANEL;
		await settle();
		await settle();
		const [one] = rows();
		held.gone = [];
		one.click();
		one.click();
		await settle();
		expect(held.gone.at(-1)).toBe('/browse?tags=beach');
	});

	it('takes no press past the most, however close behind the one that filled it', async () => {
		await answerColumns();
		answer([], { text: '', filters: 0 });
		await draw('?tags=beach|pier');
		screenBar.open = FILTERS_PANEL;
		await settle();
		await settle();
		const [one, other] = rows();
		held.gone = [];
		one.click();
		other.click();
		await settle();
		expect(held.gone).toHaveLength(1);
		expect(held.gone[0]).toContain('cove');
	});

	it('counts the words of the saved filter being edited, not the ones on the wall', async () => {
		await answerColumns();
		const { api } = await import('$lib/api/client');
		const columns = vi.mocked(api.get).getMockImplementation()!;
		vi.mocked(api.get).mockImplementation((async (
			path: string,
			options?: { query?: Record<string, unknown> }
		) =>
			path === '/search/parse'
				? {
						text: '',
						clauses: [],
						terms: {},
						problems: [],
						filters: options?.query?.q === 'people:wren sites:one' ? 2 : 0
					}
				: columns(path as never, options as never)) as never);
		await draw('?fav=yes');
		screenBar.show(FILTERS_PANEL);
		savedSearches.editing = {
			id: 'kept',
			name: 'Evenings',
			draft: 'q=people:wren+sites:one&tags=beach',
			kind: 'asset'
		};
		await settle();
		await settle();
		expect(greyed()).toBeGreaterThan(0);
	});

	it("lends its Clear all to a refused wall, which takes typed filters' words too", async () => {
		answer([], { text: 'a', filters: 33 });
		await draw('?q=tags:a&tags=beach&sort=added');
		screenBar.clearAll?.();
		await settle();
		expect(asked()).toBeNull();
		expect(new URL(held.gone.at(-1)!, 'http://x').searchParams.get('tags')).toBeNull();
		unmount(drawn!);
		drawn = undefined;
		expect(screenBar.clearAll).toBeNull();
	});
});
