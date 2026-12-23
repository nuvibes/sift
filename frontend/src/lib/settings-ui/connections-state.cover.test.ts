import { afterEach, expect, it, vi } from 'vitest';
import { createRawSnippet, flushSync, mount, unmount } from 'svelte';

import { api, ApiError } from '$lib/api/client';
import Fold from '$lib/components/common/Fold.svelte';
import { settingChanges } from '$lib/library/changes.svelte';
import { Connections } from './connections-state.svelte';

let drawn: Record<string, unknown> | undefined;

afterEach(async () => {
	if (drawn) await unmount(drawn, { outro: false });
	drawn = undefined;
	document.body.innerHTML = '';
	vi.restoreAllMocks();
});

/** The reader of a pane being drawn, following the settings as every pane's does. */
function following(): Connections {
	let made: Connections | undefined;
	drawn = mount(Fold, {
		target: document.body,
		props: {
			summary: 'a pane',
			children: createRawSnippet(() => ({
				render: () => '<p>rows</p>',
				setup: () => {
					made = new Connections();
					made.follow();
				}
			}))
		}
	}) as Record<string, unknown>;
	flushSync();
	if (!made) throw new Error('the pane was not drawn');
	return made;
}

it('reads the saved cookies again when a setting moves, but not before it has read them once', async () => {
	let saved: object[] = [];
	const cookies = () => get.mock.calls.filter(([path]) => path === '/site-connections');
	const get = vi
		.spyOn(api, 'get')
		.mockImplementation(
			async (path: string) => (path === '/site-connections' ? saved : []) as never
		);
	const connections = following();
	settingChanges.changed();
	flushSync();
	expect(cookies()).toEqual([]);

	await connections.load();
	expect(connections.items).toEqual([]);

	saved = [{ id: 'c1', site: 'marchfield', state: 'saved' }];
	settingChanges.changed();
	flushSync();
	await vi.waitFor(() => expect(connections.items).toEqual(saved));
});

it('reads text that is no cookies file as no cookies, and says nothing of a read that failed', async () => {
	const post = vi
		.spyOn(api, 'post')
		.mockRejectedValueOnce(new ApiError(400, 'Not a cookies file'))
		.mockRejectedValueOnce(new ApiError(500, 'Try again'));
	const connections = new Connections();

	await expect(connections.preview('marchfield', 'hello')).resolves.toEqual({
		cookies: 0,
		domains: [],
		expires_at: null,
		expired: false
	});
	await expect(connections.preview('marchfield', 'hello')).resolves.toBeNull();
	expect(post).toHaveBeenCalledWith('/site-connections/preview', {
		body: { site: 'marchfield', cookie: 'hello' }
	});
});
