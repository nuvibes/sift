import { afterEach, expect, it, vi } from 'vitest';
import { createRawSnippet, flushSync, mount, unmount } from 'svelte';

import { words } from '$lib/design/testing.svelte';
import { drilldown } from './drilldown.svelte';
import DrilldownPage from './DrilldownPage.svelte';
import ListedOnes from './ListedOnes.svelte';

let drawn: Record<string, unknown> | undefined;

afterEach(async () => {
	if (drawn) await unmount(drawn, { outro: false });
	drawn = undefined;
	document.body.innerHTML = '';
	vi.restoreAllMocks();
});

const until = <T>(find: () => T | null | undefined | false): Promise<T> =>
	vi.waitFor(() => {
		flushSync();
		const found = find();
		if (!found) throw new Error('not shown yet');
		return found;
	});

let page: Record<string, unknown> | undefined;

afterEach(async () => {
	if (page) await unmount(page, { outro: false });
	page = undefined;
	drilldown.close();
});

it('names a thing with nowhere to go without a link, beside one that opens', async () => {
	page = mount(DrilldownPage, {
		target: document.body,
		props: { behind: 'Tasks' }
	}) as Record<string, unknown>;
	drawn = mount(ListedOnes, {
		target: document.body,
		props: {
			title: 'folders',
			door: 'Show which',
			kind: 'folder',
			load: async () => ({
				total: 2,
				items: [
					{ key: 'k1', id: null, name: 'marram', why: 'The folder is gone.' },
					{ key: 'k2', id: 'f2', name: 'thrift' }
				]
			}),
			children: createRawSnippet(() => ({ render: () => '<span>Show which</span>' }))
		}
	}) as Record<string, unknown>;
	[...document.querySelectorAll('button')].find((one) => words(one) === 'Show which')!.click();

	const rows = await until(() => {
		const found = [...document.querySelectorAll('span.subject')];
		return found.length === 2 && found;
	});
	expect(rows[0].textContent).toContain('marram');
	expect(rows[0].querySelector('.why')?.textContent).toBe('The folder is gone.');
	expect(rows[0].querySelector('a')).toBeNull();
	expect(rows[1].querySelector('a')?.getAttribute('href')).toBe('/browse?in=f2');
});
