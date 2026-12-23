import { afterEach, expect, it, vi } from 'vitest';
import { createRawSnippet, flushSync, mount, unmount } from 'svelte';

/* Opening a file reads which page it is opened from. */
vi.mock('$app/state', () => ({
	page: {
		url: new URL('http://localhost/settings'),
		route: { id: '/settings' },
		state: {},
		params: {}
	},
	navigating: { to: null }
}));

import { pushState } from '$app/navigation';
import { api } from '$lib/api/client';
import { drilldown } from './drilldown.svelte';
import DrilldownPage from './DrilldownPage.svelte';
import TasksLeftOut from './TasksLeftOut.svelte';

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
	vi.mocked(pushState).mockClear();
});

it('opens the file whose name is pressed, over the page', async () => {
	vi.spyOn(api, 'get').mockResolvedValue({
		items: ['a1', 'a2'].map((id) => ({ id, original_filename: `${id}.mp4`, left_out: null })),
		total: 2
	} as never);
	page = mount(DrilldownPage, {
		target: document.body,
		props: { behind: 'Tasks' }
	}) as Record<string, unknown>;
	drawn = mount(TasksLeftOut, {
		target: document.body,
		props: {
			products: [{ key: 'faces', label: 'faces' }],
			title: 'faces',
			children: createRawSnippet(() => ({ render: () => '<span>2 files failed</span>' }))
		}
	}) as Record<string, unknown>;
	flushSync();
	[...document.querySelectorAll('button')]
		.find((one) => one.textContent?.includes('2 files failed'))!
		.click();
	const file = await until(() => document.querySelector<HTMLAnchorElement>('a[href="/asset/a2"]'));
	expect(file.textContent?.trim()).toBe('a2.mp4');

	const press = new MouseEvent('click', { bubbles: true, cancelable: true });
	file.dispatchEvent(press);

	expect(pushState).toHaveBeenCalledExactlyOnceWith(
		'/asset/a2',
		expect.objectContaining({ asset: 'a2' })
	);
	expect(press.defaultPrevented).toBe(true);
});
