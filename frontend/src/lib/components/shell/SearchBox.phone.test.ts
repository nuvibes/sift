// SPDX-License-Identifier: AGPL-3.0-or-later
/* The search on a phone: rows from the first letter, each filter said by its name, and a press that
   puts the thing a row names in the search in place of opening it. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import type { Suggestions } from '$lib/search/search.svelte';

vi.mock('$app/state', () => ({
	page: { url: new URL('http://localhost/browse'), state: {} },
	navigating: { to: null }
}));
vi.mock('$app/navigation', () => ({ goto: vi.fn(async () => {}), afterNavigate: vi.fn() }));
vi.mock('$lib/api/client', () => ({
	api: {
		get: vi.fn(async (_path: string, options?: { query?: { q?: string } }) => {
			const q = options?.query?.q ?? '';
			return {
				...{ token: null, filters: [], matches: [], recent: [], replace_from: 0 },
				...{ for_query: q, text: q, clauses: [], terms: {}, problems: [] }
			};
		}),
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
import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import { words } from '$lib/design/testing.svelte';
import { searchBox, worthAsking } from '$lib/search/search.svelte';
import SearchBox from './SearchBox.svelte';

const PEOPLE = {
	field: 'people',
	label: 'People',
	hint: 'Someone in the file',
	example: 'people:alex'
};
const LIKE = {
	...PEOPLE,
	field: 'like',
	label: 'Similar to this',
	example: 'like:',
	set_from: 'A file'
};
const MARRAM = { value: 'marram', field: 'people', id: 'p1', opens: 'person', count: 7 };

let host: HTMLElement;
let drawn: Record<string, unknown>;

const field = () => host.querySelector<HTMLInputElement>('input[type="search"]')!;
const rows = () => [...host.querySelectorAll<HTMLElement>('[role="option"]')];
const aside = () => host.querySelector<HTMLElement>('button[aria-label="Filter by marram"]');

function draw(phone: boolean): void {
	phoneWidth.yes = phone;
	host = document.body.appendChild(document.createElement('div'));
	drawn = mount(SearchBox, { target: host, props: { exclusive: true } }) as Record<string, unknown>;
	flushSync();
}

function type(text: string): void {
	field().value = text;
	field().dispatchEvent(new Event('input', { bubbles: true }));
	flushSync();
}

function offer(answer: Record<string, unknown>): void {
	searchBox.suggestions = {
		...{ token: null, filters: [], matches: [], recent: [], replace_from: 0, for_query: '' },
		...answer
	} as unknown as Suggestions;
	searchBox.open = true;
	flushSync();
}

function press(on: HTMLElement): void {
	on.dispatchEvent(new MouseEvent('mousedown', { bubbles: true, cancelable: true }));
	flushSync();
}

beforeEach(() => vi.clearAllMocks());

afterEach(() => {
	unmount(drawn, { outro: false });
	searchBox.suggestions = { ...searchBox.suggestions, matches: [], filters: [], for_query: '' };
	searchBox.dismiss();
	phoneWidth.yes = false;
	document.body.innerHTML = '';
});

describe('typing', () => {
	it('asks from the first letter on a phone, and from the third elsewhere', async () => {
		draw(false);
		expect(worthAsking('m')).toBe(false);
		phoneWidth.yes = true;
		expect(worthAsking('m')).toBe(true);
		type('m');
		await vi.waitFor(() =>
			expect(api.get).toHaveBeenCalledWith(
				'/search/suggest',
				expect.objectContaining({ query: { q: 'm' } })
			)
		);
	});

	it('answers with the words themselves where nothing matches', () => {
		draw(true);
		type('zostera');
		offer({ for_query: 'zostera' });
		expect(rows().map(words).join()).toContain('zostera');
		press(rows()[0]);
		expect(String(vi.mocked(goto).mock.calls[0][0])).toContain('q=zostera');
	});

	it('brings up the keyboard with a search key and no capitals, on a phone alone', () => {
		draw(true);
		expect(field().getAttribute('enterkeyhint')).toBe('search');
		expect(field().getAttribute('autocapitalize')).toBe('none');
		phoneWidth.yes = false;
		flushSync();
		expect(field().hasAttribute('enterkeyhint')).toBe(false);
		expect(field().hasAttribute('autocapitalize')).toBe(false);
	});
});

describe('a filter on the list', () => {
	it('is said by its name with no syntax, and goes into the search when pressed', () => {
		draw(true);
		offer({ filters: [PEOPLE, LIKE] });
		expect(host.querySelector('.popover')?.textContent).not.toContain('people:');
		expect(rows()[0].textContent).toContain('Someone in the file');
		expect(rows()[1].textContent).toContain('A file');

		press(rows()[0]);
		expect(host.querySelector('.token.pending')?.textContent).toContain('people:');
	});

	it('keeps its example on a wide window', () => {
		draw(false);
		offer({ filters: [PEOPLE] });
		expect(rows()[0].textContent).toContain('people:alex');
	});
});

describe('a thing on the list', () => {
	it('opens from its row, and filters by it from the press beside', () => {
		draw(true);
		type('marr');
		offer({ matches: [MARRAM], for_query: 'marr' });
		press(aside()!);
		expect(goto).not.toHaveBeenCalled();
		expect([...host.querySelectorAll('.fields .token')].map(words).join()).toContain('marram');
		expect(field().value).toBe('');

		type('marr');
		offer({ matches: [MARRAM], for_query: 'people:marram marr', replace_from: 14 });
		press(rows().find((one) => words(one).includes('7'))!);
		expect(goto).toHaveBeenCalledWith('/people/p1');
	});

	it('has no press beside it while it fills in a filter, nor on a wide window', () => {
		draw(true);
		offer({ matches: [MARRAM], token: 'people', for_query: 'people:marr' });
		expect(aside()).toBeNull();
		phoneWidth.yes = false;
		offer({ matches: [MARRAM], for_query: 'marr' });
		expect(aside()).toBeNull();
	});
});
