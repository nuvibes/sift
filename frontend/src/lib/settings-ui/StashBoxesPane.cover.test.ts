import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

vi.mock('$lib/settings-ui/settings', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/settings-ui/settings')>()),
	fetchSettings: vi.fn(async () => [
		{
			name: 'Stash-boxes',
			settings: [{ key: 'stash_boxes.scan', label: 'Match files', value: true, default: false }]
		}
	])
}));

import { api } from '$lib/api/client';
import { session } from '$lib/shell/session.svelte';
import { unlock } from '$lib/shell/unlock.svelte';
import StashBoxesPane from './StashBoxesPane.svelte';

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

it('lists the stash-boxes, and reads them again once the saved keys are unlocked', async () => {
	let ready = false;
	vi.spyOn(session, 'secretsLocked', 'get').mockReturnValue(true);
	vi.spyOn(unlock, 'unlock').mockImplementation(async () => (ready = true));
	vi.spyOn(api, 'get').mockImplementation(async (path: string) => {
		if (path === '/stash-boxes') {
			const box = {
				id: 'b1',
				name: 'harbor box',
				endpoint: 'https://box.example.test/graphql',
				enabled: true,
				has_key: true,
				key_ready: ready,
				route: null,
				sites_are: 'site',
				requests_per_minute: 240
			};
			return { boxes: [box] } as never;
		}
		if (path === '/download-routes') {
			return { default: 'direct', sites: {}, available: [] } as never;
		}
		return [] as never;
	});
	drawn = mount(StashBoxesPane, { target: document.body }) as Record<string, unknown>;
	const says = (sentence: string) => until(() => document.body.textContent?.includes(sentence));
	await until(() => document.querySelector('[role="switch"][aria-label="Use harbor box"]'));
	await says('Key locked');

	const box = document.querySelector<HTMLInputElement>(
		'[id="sites.unlock"] input[type="password"], form input[type="password"]'
	)!;
	box.value = 'pebble-7';
	box.dispatchEvent(new Event('input', { bubbles: true }));
	flushSync();
	box.closest('form')!.requestSubmit();

	await says('Key saved');
	expect(document.body.textContent).not.toContain('Key locked');
	expect(unlock.unlock).toHaveBeenCalledExactlyOnceWith('pebble-7');
});
