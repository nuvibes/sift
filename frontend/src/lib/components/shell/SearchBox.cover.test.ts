// SPDX-License-Identifier: AGPL-3.0-or-later
/* The box's words and chips through the less usual turns: an exclusion, a joining word, an answer
   out of date, and where the caret is left after each. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import type { ParsedClause, Suggestion, Suggestions } from '$lib/search/search.svelte';

const held = vi.hoisted(() => ({
	url: null as URL | null,
	landed: [] as (() => void)[],
	parse: (q: string): unknown => ({ text: q, clauses: [], terms: {}, problems: [] })
}));

vi.mock('$app/state', async () => {
	const { SvelteURL } = await import('svelte/reactivity');
	const url = new SvelteURL('http://localhost/browse');
	held.url = url;
	return { page: { url }, navigating: { to: null } };
});
vi.mock('$app/navigation', () => ({
	goto: vi.fn(async () => {}),
	afterNavigate: (then: () => void) => held.landed.push(then),
	pushState: vi.fn(),
	replaceState: vi.fn()
}));
vi.mock('$lib/api/client', () => ({
	api: {
		get: vi.fn(async (path: string, options?: { query?: { q?: string } }) => {
			const q = options?.query?.q ?? '';
			if (path === '/search/parse') return held.parse(q);
			return { token: null, filters: [], matches: [], recent: [], replace_from: 0, for_query: q };
		}),
		del: vi.fn(async () => undefined),
		post: vi.fn(async () => undefined)
	},
	ApiError: class extends Error {}
}));
vi.mock('$lib/search/semantic.svelte', async (real) => ({
	...(await real<typeof import('$lib/search/semantic.svelte')>()),
	semanticAvailable: async () => ({ available: true, why: null })
}));

import { goto } from '$app/navigation';
import { api } from '$lib/api/client';
import { words } from '$lib/design/testing.svelte';
import { availability } from '$lib/jobs/semantic-runs.svelte';
import { searchBox } from '$lib/search/search.svelte';
import SearchBox from './SearchBox.svelte';

const BEACH: ParsedClause = {
	field: 'tags',
	match: 'any',
	negated: false,
	present: null,
	query: 'tags:beach',
	values: ['beach']
};
const NO_BEACH: ParsedClause = { ...BEACH, negated: true, query: '-tags:beach' };

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

/** The server reads this one clause wherever the query holds it, and the rest as words. */
function reads(clause: ParsedClause): void {
	held.parse = (q) => {
		const found = q.includes(clause.query);
		return {
			text: (found ? q.replace(clause.query, '') : q).trim(),
			clauses: found ? [clause] : [],
			terms: {},
			problems: []
		};
	};
}

async function settle(): Promise<void> {
	for (let turn = 0; turn < 10; turn += 1) {
		await Promise.resolve();
		flushSync();
	}
}

async function draw(search = ''): Promise<void> {
	held.url!.search = search;
	drawn = mount(SearchBox, { target: host }) as Record<string, unknown>;
	await settle();
}

const field = () => host.querySelector<HTMLInputElement>('input[type="search"]')!;
const chips = () => [...host.querySelectorAll('.fields .token')].map(words);
const caret = () => [field().selectionStart, field().selectionEnd];

function type(text: string): void {
	field().value = text;
	field().dispatchEvent(new Event('input', { bubbles: true }));
	flushSync();
}

function offer(answer: Partial<Suggestions>): void {
	searchBox.suggestions = {
		token: null,
		filters: [],
		matches: [],
		recent: [],
		replace_from: 0,
		matched_from: null,
		for_query: '',
		...answer
	};
	searchBox.open = true;
	flushSync();
}

function match(value: string): Suggestion {
	return { value, field: 'tags', id: null, detail: null, count: null } as Suggestion;
}

const TAGS = { field: 'tags', label: 'Tags', detail: '' } as unknown as Suggestions['filters'][0];

/** Press the row of the list holding these words, on the way down as a pointer does. */
async function pick(said: string): Promise<void> {
	const row = [...document.querySelectorAll<HTMLElement>('[role="option"]')].find((one) =>
		words(one).toLowerCase().includes(said)
	);
	if (!row) throw new Error(`no ${said} on the list: ${words(host)}`);
	row.dispatchEvent(new MouseEvent('mousedown', { bubbles: true, cancelable: true }));
	await settle();
}

beforeEach(async () => {
	host = document.createElement('div');
	document.body.append(host);
	await availability.refresh();
});

afterEach(async () => {
	if (drawn) await unmount(drawn, { outro: false });
	drawn = null;
	document.body.innerHTML = '';
	searchBox.dismiss();
	held.landed.length = 0;
	held.parse = (q) => ({ text: q, clauses: [], terms: {}, problems: [] });
	vi.mocked(goto).mockReset();
	vi.mocked(goto).mockResolvedValue(undefined);
	vi.mocked(api.get).mockClear();
});

describe('leaving the box', () => {
	it('turns a filter typed by hand into a chip, the words after it left as words', async () => {
		reads(BEACH);
		await draw();
		field().focus();
		type('tags:beach dusk');
		expect(chips()).toEqual([]);
		field().blur();
		await settle();
		expect(chips()).toEqual(['tags: beach']);
		expect(field().value).toBe('dusk');
	});

	it('leaves the words and the caret alone when every filter is a chip already', async () => {
		reads(BEACH);
		await draw('?q=tags:beach');
		field().focus();
		type('two words');
		field().setSelectionRange(3, 3);
		field().blur();
		await settle();
		expect(chips()).toEqual(['tags: beach']);
		expect(field().value).toBe('two words');
		expect(caret()).toEqual([3, 3]);
	});
});

it('takes an exclusion apart whole, as the text it was written from', async () => {
	reads(NO_BEACH);
	await draw('?q=-tags:beach');
	expect(chips()).toHaveLength(1);
	field().focus();
	field().setSelectionRange(0, 0);
	field().dispatchEvent(new KeyboardEvent('keydown', { key: 'Backspace', bubbles: true }));
	await settle();
	expect(chips()).toEqual([]);
	expect(field().value).toBe('-tags:beach');
	expect(caret()).toEqual([11, 11]);
});

describe('choosing from the list', () => {
	it('keeps an exclusion when its value is picked', async () => {
		reads(NO_BEACH);
		await draw();
		type('-tags:be');
		offer({
			token: 'tags',
			matches: [match('beach')],
			replace_from: 1,
			matched_from: 6,
			for_query: '-tags:be'
		});
		await pick('beach');
		expect(chips()).toEqual(['tags: not beach']);
		expect(field().value).toBe('');
	});

	it('leaves a filter picked after a minus as text, with the minus on it', async () => {
		await draw();
		type('-ta');
		offer({ filters: [TAGS], replace_from: 1, for_query: '-ta' });
		await pick('tags');
		expect(field().value).toBe('-tags:');
		expect(chips()).toEqual([]);
	});

	it('writes a value where it was typed when a joining word waits in front of it', async () => {
		await draw();
		type('beach or ta');
		offer({ filters: [TAGS], replace_from: 9, for_query: 'beach or ta' });
		await pick('tags');
		expect(chips()).toEqual(['tags:']);
		expect(words(host.querySelector('.leading'))).toBe('beach or');
		offer({
			token: 'tags',
			matches: [match('low tide')],
			replace_from: 9,
			for_query: 'beach or tags:'
		});
		await pick('low tide');
		expect(chips()).toEqual([]);
		expect(field().value).toBe('beach or tags:"low tide"');
	});

	it('refuses a row offered for words since changed, and asks about the new ones', async () => {
		await draw();
		type('tags:bea');
		offer({ token: 'tags', matches: [match('beach')], for_query: 'tags:be' });
		vi.mocked(api.get).mockClear();
		await pick('beach');
		expect(field().value).toBe('tags:bea');
		expect(chips()).toEqual([]);
		await vi.waitFor(() =>
			expect(api.get).toHaveBeenCalledWith(
				'/search/suggest',
				expect.objectContaining({ query: { q: 'tags:bea' } })
			)
		);
	});
});

describe('the caret after switching how to search', () => {
	const mode = (label: string) => {
		const found = host.querySelector<HTMLElement>(`.modes [aria-label="${label}"][role="tab"]`);
		if (!found) throw new Error(`no ${label} in ${host.querySelector('.modes')?.innerHTML}`);
		return found;
	};

	async function switchWhileAway(): Promise<void> {
		await draw();
		type('dusk');
		vi.mocked(goto).mockReturnValue(new Promise(() => {}));
		mode('Smart Search').click();
		await settle();
		expect(document.activeElement).not.toBe(field());
	}

	it('comes back once the page has landed, and only the once', async () => {
		await switchWhileAway();
		for (const then of held.landed) then();
		expect(document.activeElement).toBe(field());
		expect(caret()).toEqual([4, 4]);
		field().blur();
		for (const then of held.landed) then();
		expect(document.activeElement, 'a later page took the caret').not.toBe(field());
	});

	it('comes back when the address says the new way is answering', async () => {
		await switchWhileAway();
		held.url!.search = '?meaning=1&q=dusk';
		await settle();
		expect(document.activeElement).toBe(field());
		expect(mode('Smart Search').getAttribute('aria-selected')).toBe('true');
	});

	it('goes to the end of the words when the key for the way already answering is pressed', async () => {
		await draw();
		type('dusk');
		field().focus();
		field().setSelectionRange(1, 1);
		const key = { key: 'ArrowRight', ctrlKey: true, bubbles: true, cancelable: true };
		field().dispatchEvent(new KeyboardEvent('keydown', key));
		await settle();
		expect(document.activeElement).toBe(field());
		expect(caret()).toEqual([4, 4]);
		expect(goto).not.toHaveBeenCalled();
	});
});

it('keeps the caret when the key hint is pressed', async () => {
	await draw();
	const press = new MouseEvent('mousedown', { bubbles: true, cancelable: true });
	host.querySelector('.shortcut')!.dispatchEvent(press);
	expect(press.defaultPrevented).toBe(true);
});
