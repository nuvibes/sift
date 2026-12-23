import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { api } from '$lib/api/client';
import { session } from '$lib/shell/session.svelte';
import Sites from './Sites.svelte';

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

const edit = () =>
	document.querySelector<HTMLButtonElement>(
		'[id="sites.cookies-saved"] button:not([tabindex="-1"])'
	)!;

function draw(locked: boolean): void {
	vi.spyOn(session, 'secretsLocked', 'get').mockReturnValue(locked);
	vi.spyOn(api, 'get').mockImplementation(async (path: string) => {
		if (path === '/download-routes')
			return { default: 'direct', sites: {}, available: [] } as never;
		return [] as never;
	});
	drawn = mount(Sites, { target: document.body }) as Record<string, unknown>;
	flushSync();
}

it('opens the cookies of every Site from Edit', async () => {
	draw(false);
	expect(document.querySelector('[role="dialog"]')).toBeNull();

	edit().click();

	const sheet = await until(() => document.querySelector('[role="dialog"]'));
	expect(sheet.textContent).toContain('Cookies');
});

it('cannot open them while the saved keys are locked', () => {
	draw(true);
	expect(edit().disabled).toBe(true);
	edit().click();
	flushSync();
	expect(document.querySelector('[role="dialog"]')).toBeNull();
});
