import { afterEach, beforeAll, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { pressWithMouse } from '../../test-setup';
import LinksOpenIn from './LinksOpenIn.svelte';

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

afterEach(() => {
	delete window.sift;
});

it('opens links in the browser picked by its name, and in the default one again', async () => {
	const browsers = [{ id: 'b1', name: 'harbor browser' }];
	const setBrowser = vi.fn(async (id: string | null) => ({ chosen: id, browsers }));
	window.sift = {
		listBrowsers: async () => ({ chosen: null, browsers }),
		setBrowser
	} as unknown as typeof window.sift;
	drawn = mount(LinksOpenIn, { target: document.body }) as Record<string, unknown>;
	const reads = (text: string) =>
		until(() => document.querySelector('.ui-select')?.textContent?.includes(text));
	await reads('Default browser');

	await pick('harbor browser');
	expect(setBrowser).toHaveBeenLastCalledWith('b1');
	await reads('harbor browser');

	await pick('Default browser');
	expect(setBrowser).toHaveBeenLastCalledWith(null);
	await reads('Default browser');
});
