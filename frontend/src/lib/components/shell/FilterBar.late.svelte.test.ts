// SPDX-License-Identifier: AGPL-3.0-or-later
/* What was typed is read by the server; a slower answer for words since replaced draws no chip. */
import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

const held = vi.hoisted(() => ({
	url: null as URL | null,
	landing: {} as Record<string, (answer: unknown) => void>
}));

vi.mock('$app/state', async () => {
	const { SvelteURL } = await import('svelte/reactivity');
	const url = new SvelteURL('http://x/browse?q=tag:pier');
	held.url = url;
	return { page: { url } };
});
vi.mock('$app/navigation', () => ({ goto: vi.fn(async () => {}) }));
vi.mock('$lib/search/search.svelte', async (real) => ({
	...(await real<typeof import('$lib/search/search.svelte')>()),
	parseQuery: (asked: string) =>
		new Promise((land: (answer: unknown) => void) => (held.landing[asked] = land))
}));
vi.mock('$lib/shell/session.svelte', () => ({ session: { isAdmin: true } }));

import { api } from '$lib/api/client';
import { words } from '$lib/design/testing.svelte';
import FilterBar from './FilterBar.svelte';
import { screenBar } from './screen-bar.svelte';

let drawn: Record<string, unknown> | undefined;

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = undefined;
	document.body.innerHTML = '';
	vi.restoreAllMocks();
});

async function settle(): Promise<void> {
	for (let turn = 0; turn < 6; turn += 1) {
		await Promise.resolve();
		flushSync();
	}
}

const parsed = (value: string) => ({
	text: '',
	clauses: [
		{
			field: 'tag',
			match: 'any',
			negated: false,
			present: null,
			query: `tag:${value}`,
			values: [value]
		}
	],
	terms: {},
	problems: []
});

it('draws the chips of the words in the address, whichever answer comes last', async () => {
	localStorage.setItem('sift.filters.bar.pinned', 'yes');
	vi.spyOn(api, 'get').mockResolvedValue({ items: [] } as never);
	screenBar.publish(Symbol('a screen'), { filterable: true });
	drawn = mount(FilterBar, { target: document.body }) as Record<string, unknown>;
	await settle();
	held.url!.search = '?q=tag:dusk';
	await settle();
	held.landing['tag:dusk'](parsed('dusk'));
	await settle();
	held.landing['tag:pier'](parsed('pier'));
	await settle();
	expect(words(document.body)).toContain('dusk');
	expect(words(document.body)).not.toContain('pier');
});
