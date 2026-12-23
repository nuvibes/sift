import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { pressWithMouse } from '../../test-setup';
import { api } from '$lib/api/client';
import { settingChanges } from '$lib/library/changes.svelte';
import { COPY, LOOKUP_KEY, LOOKUP_ROUTE_KEY, MusicLookup as Lookup } from './music-lookup.svelte';
import type { LookupWire } from './music-lookup.svelte';
import MusicLookup from './MusicLookup.svelte';

const STATE = { on: false, key_set: false, key_ready: false, route: null };
const read = vi.fn<LookupWire['read']>();
const save = vi.fn<LookupWire['save']>();

const wire = {
	read,
	save,
	declared: async () => [
		{ key: LOOKUP_KEY, value: false, default: false, label: 'Name songs' },
		{ key: LOOKUP_ROUTE_KEY, value: null, default: null, label: 'Connect through' }
	]
} as unknown as LookupWire;

let drawn: Record<string, unknown> | undefined;

beforeEach(() => {
	/* jsdom has no pointer capture, and the menu releases it on the way down. */
	for (const name of ['setPointerCapture', 'releasePointerCapture', 'hasPointerCapture']) {
		if (!(name in Element.prototype)) {
			Object.defineProperty(Element.prototype, name, { value: () => false, configurable: true });
		}
	}
	read.mockReset().mockResolvedValue(STATE as never);
	save.mockReset().mockResolvedValue();
	vi.spyOn(api, 'get').mockImplementation(async (path: string) =>
		path.startsWith('/tunnels')
			? ([{ id: 't1', name: 'harbor tunnel' }] as never)
			: ({ default: 'direct', sites: {}, available: [] } as never)
	);
});

afterEach(async () => {
	if (drawn) await unmount(drawn, { outro: false });
	drawn = undefined;
	document.body.innerHTML = '';
	vi.restoreAllMocks();
});

function draw(): void {
	drawn = mount(MusicLookup, {
		target: document.body,
		props: { lookup: new Lookup(wire) }
	}) as Record<string, unknown>;
}

const until = <T>(find: () => T | null | undefined): Promise<T> =>
	vi.waitFor(() => {
		flushSync();
		const found = find();
		if (!found) throw new Error('not shown yet');
		return found;
	});

const chooser = () => document.querySelector<HTMLElement>('[id="music.lookup_route"] .ui-select');

async function pick(label: string): Promise<void> {
	pressWithMouse(await until(chooser));
	const row = await until(() =>
		[...document.querySelectorAll<HTMLElement>('.ui-select-item')].find((one) =>
			one.textContent?.includes(label)
		)
	);
	pressWithMouse(row);
	flushSync();
}

it('sends the lookup through a tunnel picked by its name, and back to your own connection', async () => {
	draw();

	await pick('harbor tunnel');
	expect(save).toHaveBeenLastCalledWith({ [LOOKUP_ROUTE_KEY]: 't1' });
	expect(chooser()?.textContent).toContain('harbor tunnel');

	await pick('Direct');
	expect(save).toHaveBeenLastCalledWith({ [LOOKUP_ROUTE_KEY]: null });
});

it('says it could not be loaded, and draws the switch once a later read answers', async () => {
	read.mockRejectedValueOnce(new Error('no answer'));
	draw();
	await until(() => document.body.textContent?.includes(COPY.loadFailed));
	expect(document.querySelector('[role="switch"]')).toBeNull();

	settingChanges.changed();

	await until(() => document.querySelector('[role="switch"]'));
	expect(document.body.textContent).not.toContain(COPY.loadFailed);
});
