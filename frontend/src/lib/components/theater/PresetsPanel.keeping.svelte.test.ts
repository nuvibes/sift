// SPDX-License-Identifier: AGPL-3.0-or-later
/* The Saved Layouts panel: putting one up, renaming it, deleting it, and what is said when a
 * press does not work. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

const show = vi.hoisted(() => vi.fn());
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show } }));

import { api, ApiError } from '$lib/api/client';
import { words } from '$lib/design/testing.svelte';
import { presets } from '$lib/theater/presets.svelte';
import { showing } from '$lib/theater/wall.svelte';
import PresetsPanel from './PresetsPanel.svelte';

const KEPT = { id: 'w1', name: 'runway wall', layout: 'side_by_side', shape: null, cells: [] };

let host: HTMLElement;
let drawn: Record<string, unknown> | undefined;
const onopened = vi.fn();

beforeEach(() => {
	show.mockReset();
	onopened.mockReset();
	presets.items = [];
	presets.loaded = false;
	presets.asking = null;
	vi.spyOn(api, 'get').mockResolvedValue({ items: [KEPT] } as never);
	vi.spyOn(api, 'patch').mockResolvedValue(KEPT as never);
	vi.spyOn(api, 'del').mockResolvedValue(undefined as never);
	/* A wall says it is being watched; this file is not about that. */
	vi.spyOn(api, 'post').mockResolvedValue({} as never);
});

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = undefined;
	document.body.innerHTML = '';
	showing.wall = null;
	vi.restoreAllMocks();
});

async function settle(): Promise<void> {
	for (let turn = 0; turn < 10; turn += 1) {
		flushSync();
		await Promise.resolve();
	}
	flushSync();
}

async function draw(): Promise<void> {
	host = document.body.appendChild(document.createElement('div'));
	drawn = mount(PresetsPanel, { target: host, props: { onopened } });
	await settle();
}

const button = (label: string) =>
	[...host.querySelectorAll<HTMLButtonElement>('button')].find((one) => words(one) === label);

async function fromMenu(label: string): Promise<void> {
	host
		.querySelector('li .menu-dots')
		?.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, button: 0 }));
	flushSync();
	const row = [...document.querySelectorAll<HTMLElement>('.ui-menu [role="menuitem"]')].find(
		(one) => words(one) === label
	);
	if (!row) throw new Error(`no row reading ${label}`);
	row.click();
	await settle();
}

const nameBox = () =>
	host.querySelector<HTMLInputElement>('input[aria-label="Rename runway wall"]');

async function renameTo(name: string, key: string | null = null): Promise<void> {
	await fromMenu('Rename');
	const box = nameBox()!;
	expect(box.value).toBe('runway wall');
	box.value = name;
	box.dispatchEvent(new Event('input', { bubbles: true }));
	flushSync();
	if (key) box.dispatchEvent(new KeyboardEvent('keydown', { key, bubbles: true }));
	else button('Save')?.click();
	await settle();
}

describe('putting one up', () => {
	it('gives the wall what was kept, and lets a sheet close', async () => {
		const wall = showing.ensure();
		const adopt = vi.spyOn(wall, 'adopt').mockImplementation(() => undefined);
		await draw();
		button('runway wall')?.click();
		expect(adopt).toHaveBeenCalledWith(expect.objectContaining({ id: 'w1' }));
		expect(onopened).toHaveBeenCalledTimes(1);
	});

	it('does nothing with no wall on screen', async () => {
		await draw();
		button('runway wall')?.click();
		expect(onopened).not.toHaveBeenCalled();
	});
});

describe('renaming', () => {
	it('sends the kept wall back whole under its new name, by Save or Enter', async () => {
		await draw();
		await renameTo(' Harbor wall ');
		expect(api.patch).toHaveBeenCalledWith('/theater/arrangements/w1', {
			body: { name: 'Harbor wall', layout: 'side_by_side', shape: null, cells: [] }
		});
		expect(nameBox()).toBeNull();
		await renameTo('Pier wall', 'Enter');
		expect(api.patch).toHaveBeenCalledTimes(2);
	});

	it('writes nothing for the same name, an empty one, Cancel or Escape', async () => {
		await draw();
		await renameTo('runway wall ');
		await renameTo('   ');
		await renameTo('Other', 'Escape');
		await fromMenu('Rename');
		button('Cancel')?.click();
		await settle();
		expect(nameBox()).toBeNull();
		expect(api.patch).not.toHaveBeenCalled();
	});

	it('keeps the box open, saying why, when the name is taken or the write fails', async () => {
		await draw();
		vi.mocked(api.patch).mockRejectedValue(
			new ApiError(409, 'taken', 'You already have a Saved Layout called Pier wall')
		);
		await renameTo('Pier wall');
		expect(show).toHaveBeenLastCalledWith('You already have a Saved Layout called Pier wall', {
			tone: 'error',
			failure: expect.anything()
		});
		vi.mocked(api.patch).mockRejectedValue(new Error('no'));
		button('Save')?.click();
		await settle();
		expect(show).toHaveBeenLastCalledWith("Sift couldn't rename that Saved Layout", {
			tone: 'error',
			failure: expect.anything()
		});
		expect(nameBox()).not.toBeNull();
	});
});

describe('the rest', () => {
	it('deletes one, and puts it back when that failed', async () => {
		await draw();
		vi.mocked(api.del).mockRejectedValueOnce(new Error('no'));
		await fromMenu('Delete');
		expect(show).toHaveBeenCalledWith("Sift couldn't delete that Saved Layout", {
			tone: 'error',
			failure: expect.anything()
		});
		expect(button('runway wall')).toBeDefined();

		await fromMenu('Delete');
		expect(api.del).toHaveBeenLastCalledWith('/theater/arrangements/w1');
		expect(words(host)).toContain('No Saved Layouts yet');
	});

	it('asks to update one from the wall on screen', async () => {
		await draw();
		await fromMenu('Update from the wall on screen');
		expect(presets.asking).toEqual({ over: expect.objectContaining({ id: 'w1' }) });
	});

	it('says when they could not be read', async () => {
		vi.mocked(api.get).mockRejectedValue(new Error('no'));
		await draw();
		expect(show).toHaveBeenCalledWith("Sift couldn't load your Saved Layouts", {
			tone: 'error',
			failure: expect.anything()
		});
	});
});

it('puts a Saved Layout back when neither its delete nor the next read lands', async () => {
	await draw();
	vi.mocked(api.del).mockRejectedValue(new Error('no'));
	vi.mocked(api.get).mockRejectedValue(new Error('no'));
	await fromMenu('Delete');
	expect(show).toHaveBeenCalledWith("Sift couldn't delete that Saved Layout", {
		tone: 'error',
		failure: expect.anything()
	});
	expect(button('runway wall')).toBeDefined();
});
