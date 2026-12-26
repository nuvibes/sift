/*
 * Running a search from the box, and choosing from its list by the keyboard and the pointer: the
 * words row, a match that opens its page, Show more, the recent rows and their Clear, taking chips
 * off, Select all and the box's own clear.
 */

import { afterEach, describe, expect, it, onTestFinished, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import { goto } from '$app/navigation';
import { api } from '$lib/api/client';
import { availability } from '$lib/jobs/semantic-runs.svelte';
import { screenBar } from './screen-bar.svelte';
import SearchBox from './SearchBox.svelte';
import { searchBox } from '$lib/search/search.svelte';

const NOTHING = { text: '', clauses: [], terms: {}, problems: [] };

vi.mock('$lib/api/client', () => ({
	api: {
		get: vi.fn(),
		del: vi.fn(async () => undefined),
		post: vi.fn(async () => undefined)
	},
	ApiError: class extends Error {}
}));

const at = vi.hoisted(() => ({ url: new URL('http://localhost/browse') }));

vi.mock('$app/navigation', () => ({ goto: vi.fn(), afterNavigate: vi.fn() }));
vi.mock('$app/state', () => ({
	navigating: { to: null, from: null, type: null, complete: null, delta: null, willUnload: false },
	page: {
		get url() {
			return at.url;
		}
	}
}));
vi.mock('$lib/search/semantic.svelte', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/search/semantic.svelte')>()),
	semanticAvailable: async () => ({ available: false, why: 'off' })
}));

let host: HTMLElement;
let box: Record<string, unknown> | null = null;

/** The server: suggestions empty, and a parse that reads `tags:beach` as one tag. */
function answering() {
	vi.mocked(api.get).mockImplementation(async (path: string, options?: unknown) => {
		if (path === '/search/suggest') {
			return {
				token: null,
				filters: [],
				matches: [],
				recent: [],
				replace_from: 0,
				for_query: ''
			} as never;
		}
		const q = (options as { query?: { q?: string } } | undefined)?.query?.q ?? '';
		if (q.startsWith('tags:beach')) {
			return {
				text: q.slice('tags:beach'.length).trim(),
				clauses: [
					{
						field: 'tags',
						values: ['beach'],
						negated: false,
						present: null,
						match: 'all',
						query: 'tags:beach'
					}
				],
				terms: {},
				problems: []
			} as never;
		}
		return NOTHING as never;
	});
}

afterEach(async () => {
	if (box) void unmount(box);
	box = null;
	host?.remove();
	at.url = new URL('http://localhost/browse');
	vi.mocked(goto).mockClear();
	vi.mocked(api.del).mockReset();
	vi.mocked(api.del).mockResolvedValue(undefined);
	searchBox.dismiss();
	await availability.refresh();
});

async function ready(props: Record<string, unknown> = {}) {
	answering();
	host = document.createElement('div');
	document.body.append(host);
	box = mount(SearchBox, { target: host, props });
	flushSync();
	await Promise.resolve();
	flushSync();
	return host;
}

const field = () => host.querySelector('input[type="search"]') as HTMLInputElement;
const options = () => [...host.querySelectorAll<HTMLElement>('[role="option"]')];
const expanded = () => field().getAttribute('aria-expanded') === 'true';
const lastGoto = () => String(vi.mocked(goto).mock.calls.at(-1)?.[0] ?? '');

function pick(row: HTMLElement) {
	row.dispatchEvent(new MouseEvent('mousedown', { bubbles: true, cancelable: true }));
	flushSync();
}

function key(name: string, init: KeyboardEventInit = {}): KeyboardEvent {
	const event = new KeyboardEvent('keydown', {
		key: name,
		bubbles: true,
		cancelable: true,
		...init
	});
	field().dispatchEvent(event);
	flushSync();
	return event;
}

function type(text: string) {
	field().value = text;
	field().dispatchEvent(new Event('input', { bubbles: true }));
	flushSync();
}

function offering(suggestions: Record<string, unknown>) {
	searchBox.suggestions = {
		token: null,
		filters: [],
		matches: [],
		recent: [],
		replace_from: 0,
		for_query: '',
		...suggestions
	} as never;
	searchBox.open = true;
	flushSync();
}

function submit() {
	field()
		.closest('form')
		?.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }));
	flushSync();
}

async function settle() {
	for (let round = 0; round < 6; round += 1) {
		await Promise.resolve();
		flushSync();
	}
}

/** A finished `tags:beach` chip, typed by hand and read by the parser on the space after it. */
async function chipped() {
	type('tags:beach');
	key(' ');
	await settle();
	await new Promise((done) => setTimeout(done, 0));
	flushSync();
	expect(host.querySelector('.chip')?.textContent ?? '').toContain('beach');
}

const PEOPLE_FILTER = {
	field: 'people',
	label: 'Person',
	hint: 'who is in it',
	example: 'people:jane'
};

describe('running a search', () => {
	it('takes the words to Browse on Enter, keeping the filters already on screen there', async () => {
		at.url = new URL('http://localhost/browse?sort=newest&offset=60');
		await ready();
		type('harbour');

		submit();

		const sent = new URL(lastGoto());
		expect(sent.pathname).toBe('/browse');
		expect(sent.searchParams.get('q')).toBe('harbour');
		expect(sent.searchParams.get('sort')).toBe('newest');
		expect(sent.searchParams.has('offset')).toBe(false);
	});

	it('runs the words row as Enter does', async () => {
		await ready();
		type('beach');
		offering({
			for_query: 'beach',
			matches: [{ field: 'tags', value: 'beach day', detail: null, count: 2 }]
		});

		pick(options()[0]);

		expect(new URL(lastGoto()).searchParams.get('q')).toBe('beach');
	});

	it('goes straight to the page of a person matched, and empties the box', async () => {
		await ready();
		type('fenn');
		offering({
			for_query: 'fenn',
			matches: [{ field: 'people', id: 'p7', value: 'Fenn Marchetti', detail: null, count: 3 }]
		});

		const row = options().find((one) => one.textContent?.includes('Fenn Marchetti'))!;
		pick(row);

		expect(lastGoto()).toBe('/people/p7');
		expect(field().value).toBe('');
	});
});

describe('the keyboard on the list', () => {
	it('chooses the row arrowed down to with Enter', async () => {
		await ready();
		offering({ filters: [PEOPLE_FILTER], replace_from: 0 });

		const down = key('ArrowDown');
		expect(down.defaultPrevented).toBe(true);
		submit();

		expect(host.querySelector('.chip.pending')?.textContent).toContain('people:');
		expect(vi.mocked(goto)).not.toHaveBeenCalled();
	});

	it('chooses the row arrowed down to with Tab', async () => {
		await ready();
		offering({ filters: [PEOPLE_FILTER], replace_from: 0 });

		key('ArrowDown');
		const tab = key('Tab');

		expect(tab.defaultPrevented).toBe(true);
		expect(host.querySelector('.chip.pending')?.textContent).toContain('people:');
	});

	it('leaves the arrows to the field when no list is up', async () => {
		await ready();

		expect(key('ArrowDown').defaultPrevented).toBe(false);
	});

	it('puts the list away on Escape, and keeps the Escape from what encloses it', async () => {
		await ready();
		offering({ filters: [PEOPLE_FILTER], replace_from: 0 });
		expect(expanded()).toBe(true);
		const heard = vi.fn();
		document.addEventListener('keydown', heard);

		key('Escape');

		expect(expanded()).toBe(false);
		document.removeEventListener('keydown', heard);
		expect(heard).not.toHaveBeenCalled();
	});
});

describe('a long band of matches', () => {
	it('shows a first few and a row that shows more of them', async () => {
		await ready();
		type('a');
		const matches = Array.from({ length: 12 }, (_, at) => ({
			field: 'tags',
			value: `tag ${at + 1}`,
			detail: null,
			count: 1
		}));
		offering({ for_query: 'a', token: 'tags', matches });
		const before = options().length;
		const more = options().find((one) => /Show \d+ more/.test(one.textContent ?? ''))!;
		expect(more).toBeDefined();

		pick(more);

		expect(options().length).toBeGreaterThan(before);
		expect(vi.mocked(goto)).not.toHaveBeenCalled();
	});
});

describe('a recent row', () => {
	it('runs a remembered search again', async () => {
		await ready();
		offering({ recent: [{ kind: 'query', subject: 'harbour', label: 'harbour' }] });

		pick(options().find((one) => one.textContent?.includes('harbour'))!);

		expect(new URL(lastGoto()).searchParams.get('q')).toBe('harbour');
	});

	it('takes you back to a remembered page', async () => {
		await ready();
		offering({ recent: [{ kind: 'people', subject: 'p7', label: 'Fenn Marchetti' }] });

		pick(options().find((one) => one.textContent?.includes('Fenn Marchetti'))!);

		expect(lastGoto()).toBe('/people/p7');
	});

	it('stays on the list when taking it off is refused', async () => {
		vi.mocked(api.del).mockRejectedValue(new Error('down'));
		await ready();
		offering({ recent: [{ kind: 'query', subject: 'beach', label: 'beach' }] });

		pick(host.querySelector('[aria-label="Remove beach from recent searches"]') as HTMLElement);
		await settle();

		expect(options().some((one) => one.textContent?.includes('beach'))).toBe(true);
	});

	it('are all cleared by Clear, and stay when the clearing is refused', async () => {
		await ready();
		offering({
			recent: [
				{ kind: 'query', subject: 'beach', label: 'beach' },
				{ kind: 'query', subject: 'harbour', label: 'harbour' }
			]
		});
		const clear = () =>
			[...host.querySelectorAll<HTMLButtonElement>('.head button')].find(
				(one) => one.textContent?.trim() === 'Clear'
			)!;

		vi.mocked(api.del).mockRejectedValueOnce(new Error('down'));
		pick(clear());
		await settle();
		expect(options().length).toBe(2);

		pick(clear());
		await settle();
		expect(vi.mocked(api.del)).toHaveBeenLastCalledWith('/search/history');
		expect(options().length).toBe(0);
	});
});

describe('chips', () => {
	it('turns a filter typed by hand into a chip on the space after it', async () => {
		await ready();

		await chipped();

		expect(field().value).toBe('');
	});

	it('takes a chip off with its own press', async () => {
		await ready();
		await chipped();

		const remove = host.querySelector<HTMLButtonElement>(
			'[aria-label="Remove the filter tags: beach"]'
		);
		expect(remove).not.toBeNull();
		remove?.click();
		flushSync();

		expect(host.querySelector('.chip')).toBeNull();
	});

	it('selects the whole query as text on Ctrl+A while a chip is held', async () => {
		await ready();
		await chipped();

		const all = key('a', { ctrlKey: true });

		expect(all.defaultPrevented).toBe(true);
		expect(host.querySelector('.chip')).toBeNull();
		expect(field().value.trim()).toBe('tags:beach');
	});

	it('leaves Ctrl+A to the browser over plain words', async () => {
		await ready();
		type('harbour');

		expect(key('a', { ctrlKey: true }).defaultPrevented).toBe(false);
	});

	it('empties the chips and the words with the clear press', async () => {
		await ready();
		await chipped();
		type('harbour');

		host.querySelector<HTMLButtonElement>('[aria-label="Clear the search"]')?.click();
		flushSync();

		expect(host.querySelector('.chip')).toBeNull();
		expect(field().value).toBe('');
	});
});

describe('the clear press on a wall already searched', () => {
	const clear = () =>
		host.querySelector<HTMLButtonElement>('[aria-label="Clear the search"]')?.click();

	it('takes the query off the wall with the rest left on it, and keeps the caret', async () => {
		at.url = new URL('http://localhost/collections/c1?q=tags%3Abeach%20pier&media=gif&offset=60');
		await ready();
		await settle();
		expect(field().value).toBe('pier');

		clear();
		expect(searchBox.switching, 'the sheet the box may be in would shut').toBe(true);
		await settle();

		expect(lastGoto()).toBe('/collections/c1?media=gif');
		expect(field().value).toBe('');
		expect(document.activeElement).toBe(field());
		expect(searchBox.switching).toBe(false);
	});

	it('only empties the box where the wall was not searched', async () => {
		at.url = new URL('http://localhost/browse?media=gif');
		await ready();
		type('harbour');

		clear();
		await settle();

		expect(goto).not.toHaveBeenCalled();
	});

	it("leaves a wall's own words alone, which its own box keeps", async () => {
		at.url = new URL('http://localhost/people?q=fenn');
		onTestFinished(screenBar.claimOwnBox(Symbol('screen')));
		await ready();
		type('harbour');

		clear();
		await settle();

		expect(goto).not.toHaveBeenCalled();
	});
});

it('keeps what was typed while the server was still reading the words before it', async () => {
	await ready();
	type('tags:beach');
	let land!: () => void;
	const read = vi.mocked(api.get).getMockImplementation()!;
	vi.mocked(api.get).mockImplementation(async (path: string, options?: unknown) => {
		if (path === '/search/parse') await new Promise<void>((yes) => (land = yes));
		return read(path as never, options as never);
	});
	key(' ');
	type('tags:beach pier');
	land();
	for (let turn = 0; turn < 8; turn += 1) await Promise.resolve();
	flushSync();
	expect(field().value).toBe('tags:beach pier');
});
