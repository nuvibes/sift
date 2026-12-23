import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { api } from '$lib/api/client';
import { words } from '$lib/design/testing.svelte';
import SupportedSites from './SupportedSites.svelte';
import { COPY } from './SupportedSites.search';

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

const site = (key: string, issues: string[]) => ({
	key,
	name: key,
	hosts: [`${key}.example`],
	media: ['video'],
	walls: issues,
	bulk: true,
	supported: true,
	cookies: 'not_needed',
	cookies_why: 'Everything downloads without cookies.'
});

it('lists every known issue of a Site, and says nothing is recorded for one with none', async () => {
	vi.spyOn(api, 'get').mockResolvedValue([
		site('marchfield', ['asks for an age', 'limits downloads', 'asks for an age']),
		site('tidewater', [])
	] as never);
	drawn = mount(SupportedSites, { target: document.body }) as Record<string, unknown>;
	const cells = await until(() => {
		const found = [...document.querySelectorAll('td.walls')];
		return found.length === 2 && found;
	});

	expect([...cells[0].querySelectorAll('li')].map(words)).toEqual([
		'asks for an age',
		'limits downloads',
		'asks for an age'
	]);
	expect(cells[1].querySelector('li')).toBeNull();
	expect(cells[1].querySelector(`[aria-label="${COPY.nothingRecorded}"]`)).not.toBeNull();
});
