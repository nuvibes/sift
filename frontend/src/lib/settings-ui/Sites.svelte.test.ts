// SPDX-License-Identifier: AGPL-3.0-or-later
/* The saved cookies' line: one Site by its name, several counted. */
import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import { api } from '$lib/api/client';
import { words } from '$lib/design/testing.svelte';
import Sites from './Sites.svelte';

let drawn: Record<string, unknown> | undefined;

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = undefined;
	document.body.innerHTML = '';
	vi.restoreAllMocks();
});

const site = (key: string, name: string) => ({
	key,
	name,
	hosts: [`${key}.example`],
	media: ['video'],
	walls: [],
	cookies: 'not_needed',
	cookies_why: '',
	cookies_with_a_tool: null
});
const SITES = [site('sunhollow', 'Sunhollow'), site('tidewater', 'Tidewater')];

async function lineFor(saved: string[]): Promise<string> {
	vi.spyOn(api, 'get').mockImplementation((async (path: string) => {
		if (path === '/site-connections')
			return saved.map((site) => ({ id: site, site, state: 'saved' }));
		if (path === '/supported-sites') return SITES;
		throw new Error(`unexpected ${path}`);
	}) as never);
	const host = document.body.appendChild(document.createElement('div'));
	drawn = mount(Sites, { target: host });
	flushSync();
	await vi.waitFor(() => {
		flushSync();
		expect(words(host)).toContain('You have cookies saved for');
	});
	return words(host);
}

it('names the one Site with cookies', async () => {
	expect(await lineFor(['sunhollow'])).toContain('You have cookies saved for Sunhollow.');
});

it('counts the Sites when several have cookies', async () => {
	expect(await lineFor(['sunhollow', 'tidewater'])).toContain(
		'You have cookies saved for 2 Sites.'
	);
});
