// SPDX-License-Identifier: AGPL-3.0-or-later
/* The files a task gave up on, on the page the press on their count opens. */
import { afterEach, expect, it, vi } from 'vitest';
import { createRawSnippet, flushSync, mount, unmount } from 'svelte';

const mocks = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get: mocks.get }
}));

import DrilldownPage from './DrilldownPage.svelte';
import { drilldown } from './drilldown.svelte';
import TasksLeftOut from './TasksLeftOut.svelte';

const THUMBNAILS = { key: 'thumbnails', label: 'Thumbnails' };
let host: HTMLElement;
let drawn: Record<string, unknown>[] = [];

function open(products = [THUMBNAILS]): void {
	host = document.body.appendChild(document.createElement('div'));
	const children = createRawSnippet(() => ({ render: () => '<span>See each one and why</span>' }));
	drawn = [
		mount(TasksLeftOut, { target: host, props: { products, title: 'Generate', children } }),
		mount(DrilldownPage, { target: host, props: { behind: 'Tasks' } })
	];
	flushSync();
	host.querySelector('button')!.click();
	flushSync();
}

afterEach(async () => {
	for (const one of drawn) await unmount(one);
	drawn = [];
	drilldown.close();
	document.body.innerHTML = '';
	vi.clearAllMocks();
});

it('lists the files a product gave up on by name, each opening it and with why', async () => {
	mocks.get.mockResolvedValue({
		items: [
			{ id: 'A1', original_filename: 'clip.mp4', left_out: "The file wouldn't open." },
			{ id: 'A2', original_filename: null }
		],
		total: 124
	});
	open();
	await vi.waitFor(() => {
		flushSync();
		expect(host.querySelectorAll('.what')).toHaveLength(2);
	});
	expect(drilldown.title).toBe('Failed: Generate');
	expect(mocks.get).toHaveBeenCalledExactlyOnceWith('/assets', {
		query: { left_out: 'thumbnails', limit: 100 }
	});
	expect([...host.querySelectorAll('.what')].map((one) => one.textContent?.trim())).toEqual([
		'clip.mp4',
		'A file'
	]);
	expect(host.querySelector('.what')!.getAttribute('href')).toBe('/asset/A1');
	expect([...host.querySelectorAll('.why')].map((one) => one.textContent)).toEqual([
		"The file wouldn't open.",
		'Failed with no reason recorded.'
	]);
	const all = host.querySelector<HTMLAnchorElement>('.more a')!;
	expect([all.textContent, all.getAttribute('href')]).toEqual([
		'Show all 124 in Browse',
		'/browse?left_out=thumbnails'
	]);
});

it('names the product beside each reason where the task makes several', async () => {
	mocks.get.mockResolvedValue({ items: [{ id: 'A1', original_filename: 'a.jpg' }], total: 1 });
	open([THUMBNAILS, { key: 'previews', label: 'Hover previews' }]);
	await vi.waitFor(() => {
		flushSync();
		expect([...host.querySelectorAll('.why')].map((one) => one.textContent)).toEqual([
			'Thumbnails: Failed with no reason recorded.',
			'Hover previews: Failed with no reason recorded.'
		]);
	});
});

it('says so when they cannot be read', async () => {
	mocks.get.mockRejectedValue(new Error('gone'));
	open();
	await vi.waitFor(() => {
		flushSync();
		expect(host.textContent).toContain("Sift couldn't load the files that failed.");
	});
});
