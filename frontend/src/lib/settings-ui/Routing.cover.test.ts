import { afterEach, beforeAll, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { pressWithMouse } from '../../test-setup';
import { api, ApiError } from '$lib/api/client';
import { toasts } from '$lib/shell/toasts.svelte';
import Routing from './Routing.svelte';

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

it('sends every Site through the tunnel picked as the default, and says a refusal', async () => {
	const show = vi.spyOn(toasts, 'show').mockReturnValue(1);
	let chosen = 'direct';
	vi.spyOn(api, 'get').mockImplementation(async (path: string) => {
		if (path === '/tunnels') return [{ id: 't1', name: 'harbor tunnel', up: true }] as never;
		return { default: chosen, sites: {}, available: [] } as never;
	});
	const put = vi.spyOn(api, 'put').mockImplementation(async () => {
		chosen = 't1';
		return undefined as never;
	});
	drawn = mount(Routing, { target: document.body }) as Record<string, unknown>;
	await vi.waitFor(() => expect(api.get).toHaveBeenCalledTimes(2));
	const reads = (words: string) =>
		until(() => document.querySelector('.ui-select')?.textContent?.includes(words));
	await reads('Direct');

	await pick('harbor tunnel');
	expect(put).toHaveBeenLastCalledWith('/download-routes/*', { body: { route: 't1' } });
	await reads('harbor tunnel');
	expect(show).not.toHaveBeenCalled();

	put.mockRejectedValue(new ApiError(409, 'That tunnel is being deleted'));
	await pick('Direct');
	await vi.waitFor(() =>
		expect(show).toHaveBeenCalledExactlyOnceWith('That tunnel is being deleted', { tone: 'error' })
	);
});
