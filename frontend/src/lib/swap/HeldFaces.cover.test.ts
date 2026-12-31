// SPDX-License-Identifier: AGPL-3.0-or-later
/* Facial fingerprints from a swap that could not be added. */
import { flushSync, mount, unmount } from 'svelte';
import { afterEach, expect, it, vi } from 'vitest';
import { session } from '$lib/shell/session.svelte';
import { toasts } from '$lib/shell/toasts.svelte';
import HeldFaces from './HeldFaces.svelte';

const swap = vi.hoisted(() => ({ heldFaces: vi.fn(), addHeldFaces: vi.fn() }));
vi.mock('$lib/components/swap/swap', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/components/swap/swap')>()),
	...swap
}));

let shown: ReturnType<typeof mount> | null = null;

afterEach(() => {
	if (shown) void unmount(shown);
	shown = null;
	session.viewer = undefined;
	swap.heldFaces.mockReset();
	swap.addHeldFaces.mockReset();
	vi.restoreAllMocks();
});

it('says so, and leaves them offered to be added again', async () => {
	session.viewer = { id: 'u1', role: 'admin' } as typeof session.viewer;
	const said = vi.spyOn(toasts, 'show').mockReturnValue(1);
	const onadded = vi.fn();
	swap.heldFaces.mockResolvedValue({ waiting: 3, added: 0, devices: [] });
	swap.addHeldFaces.mockRejectedValue(new Error('no answer'));
	shown = mount(HeldFaces, {
		target: document.body,
		props: { personId: 'p1', name: 'wren', onadded }
	});
	const add = () =>
		document.querySelector<HTMLButtonElement>(
			'[aria-label="Add 3 facial fingerprints from a Swap"]'
		);
	await vi.waitFor(() => {
		flushSync();
		expect(add()).not.toBeNull();
	});

	add()?.click();
	await vi.waitFor(() =>
		expect(said).toHaveBeenCalledExactlyOnceWith(
			"Sift couldn't add the facial fingerprints. Try again in a moment.",
			{ tone: 'error', failure: expect.anything() }
		)
	);
	flushSync();
	expect(onadded).not.toHaveBeenCalled();

	add()?.click();
	flushSync();
	expect(swap.addHeldFaces).toHaveBeenCalledTimes(2);
});
