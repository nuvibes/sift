import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { pressWithMouse } from '../../test-setup';
import { api } from '$lib/api/client';
import StashBoxes from './StashBoxes.svelte';

let drawn: Record<string, unknown> | undefined;

afterEach(async () => {
	if (drawn) await unmount(drawn, { outro: false });
	drawn = undefined;
	document.body.innerHTML = '';
	vi.restoreAllMocks();
});

/* jsdom has no pointer capture, and the menu releases it on the way down. */
beforeAll(() => {
	for (const name of ['setPointerCapture', 'releasePointerCapture', 'hasPointerCapture']) {
		if (!(name in Element.prototype)) {
			Object.defineProperty(Element.prototype, name, { value: () => false, configurable: true });
		}
	}
});

const until = <T>(find: () => T | null | undefined | false): Promise<T> =>
	vi.waitFor(() => {
		flushSync();
		const found = find();
		if (!found) throw new Error('not shown yet');
		return found;
	});

async function pick(label: string): Promise<void> {
	pressWithMouse(await until(() => document.querySelector<HTMLElement>('.ui-select')));
	const row = await until(() =>
		[...document.querySelectorAll<HTMLElement>('.ui-select-item')].find((one) =>
			one.textContent?.includes(label)
		)
	);
	pressWithMouse(row);
	flushSync();
}

const box = {
	id: 'b1',
	name: 'harbor box',
	endpoint: 'https://box.example.test/graphql',
	enabled: true,
	has_key: true,
	key_ready: true,
	route: null as string | null,
	sites_are: 'site',
	requests_per_minute: 240
};
let served: typeof box;

beforeEach(() => {
	served = { ...box };
	vi.spyOn(api, 'get').mockImplementation(async (path: string) => {
		if (path === '/tunnels') return [{ id: 't1', name: 'harbor tunnel' }] as never;
		if (path === '/download-routes') {
			return { default: 'direct', sites: {}, available: [] } as never;
		}
		return { boxes: [served] } as never;
	});
	vi.spyOn(api, 'put').mockImplementation(async (_path, options) => {
		served = { ...served, ...(options?.body as object) };
		return undefined as never;
	});
	drawn = mount(StashBoxes, { target: document.body }) as Record<string, unknown>;
});

const use = () =>
	document.querySelector<HTMLButtonElement>('[role="switch"][aria-label="Use harbor box"]');

describe('a stash-box', () => {
	it('is turned off by its switch', async () => {
		(await until(use)).click();

		await vi.waitFor(() =>
			expect(api.put).toHaveBeenCalledExactlyOnceWith('/stash-boxes/b1', {
				body: { enabled: false }
			})
		);
		await until(() => use()?.getAttribute('aria-checked') === 'false');
	});

	it('is reached through a tunnel picked by its name, and directly again', async () => {
		await until(use);
		await pick('harbor tunnel');
		await vi.waitFor(() =>
			expect(api.put).toHaveBeenLastCalledWith('/stash-boxes/b1', { body: { route: 't1' } })
		);
		await until(() => document.querySelector('.ui-select')?.textContent?.includes('harbor tunnel'));

		await pick('Direct');
		await vi.waitFor(() =>
			expect(api.put).toHaveBeenLastCalledWith('/stash-boxes/b1', { body: { route: null } })
		);
	});
});
