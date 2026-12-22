// SPDX-License-Identifier: AGPL-3.0-or-later
/* Naming and forgetting a device a swap met, and what is said when that does not work. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

const show = vi.hoisted(() => vi.fn());
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show } }));

import { api, ApiError } from '$lib/api/client';
import { words } from '$lib/design/testing.svelte';
import { deviceWords } from './manifest';
import SwapPartners from './SwapPartners.svelte';
import { COPY as PANE } from '$lib/settings-ui/Swaps.search';

const COPY = PANE.partners;
const DEVICE = { device: 'abcd1234', name: 'Hollis', first_at: 1, last_at: 2, swaps: 3 };
/* The device as its row names it. */
const NAMED = deviceWords(DEVICE.name, DEVICE.device) ?? '';

let host: HTMLElement;
let drawn: Record<string, unknown> | undefined;

beforeEach(() => {
	show.mockReset();
	vi.spyOn(api, 'get').mockResolvedValue([DEVICE] as never);
	vi.spyOn(api, 'put').mockResolvedValue(undefined as never);
	vi.spyOn(api, 'del').mockResolvedValue(undefined as never);
});

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = undefined;
	document.body.innerHTML = '';
	vi.restoreAllMocks();
});

async function settle(): Promise<void> {
	for (let turn = 0; turn < 8; turn += 1) {
		flushSync();
		await Promise.resolve();
	}
	flushSync();
}

async function draw(): Promise<void> {
	host = document.body.appendChild(document.createElement('div'));
	drawn = mount(SwapPartners, { target: host });
	await settle();
}

async function press(label: string, within: string): Promise<void> {
	const found = [...document.querySelectorAll<HTMLElement>(within)].find(
		(one) => words(one) === label
	);
	if (!found) throw new Error(`nothing reading ${label}`);
	found.click();
	await settle();
}

async function fromMenu(label: string): Promise<void> {
	host
		.querySelector(`button[aria-label="${COPY.more(NAMED)}"]`)
		?.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, button: 0 }));
	flushSync();
	await press(label, '.ui-menu [role="menuitem"]');
}

async function rename(to: string): Promise<void> {
	await fromMenu(COPY.rename);
	const box = host.querySelector<HTMLInputElement>('input[type="text"]')!;
	expect(box.value).toBe('Hollis');
	box.value = to;
	box.dispatchEvent(new Event('input', { bubbles: true }));
	await press(COPY.save, 'button');
}

describe('renaming', () => {
	it('starts from the name it has, saves the new one trimmed, and reads the list again', async () => {
		await draw();
		await rename('  Odo Venne ');
		expect(api.put).toHaveBeenCalledWith('/swap/partners/abcd1234', {
			body: { name: 'Odo Venne' }
		});
		expect(show).toHaveBeenCalledWith(COPY.renamed);
		expect(api.get).toHaveBeenCalledTimes(2);
		expect(host.querySelector('input')).toBeNull();
	});

	it('takes the name off when it is emptied', async () => {
		await draw();
		await rename('  ');
		expect(api.put).toHaveBeenCalledWith('/swap/partners/abcd1234', { body: { name: null } });
	});

	it('writes nothing when it is canceled', async () => {
		await draw();
		await fromMenu(COPY.rename);
		await press(COPY.cancel, 'button');
		expect(host.querySelector('input')).toBeNull();
		expect(api.put).not.toHaveBeenCalled();
	});

	it("says why it was refused in the server's words, and a dropped one in its own", async () => {
		await draw();
		vi.mocked(api.put).mockRejectedValue(new ApiError(422, 'long', 'That name is too long'));
		await rename('x');
		expect(words(host)).toContain('That name is too long');
		vi.mocked(api.put).mockRejectedValue(new TypeError('dropped'));
		await rename('x');
		expect(words(host)).toContain(COPY.cannotSave);
		expect(show).not.toHaveBeenCalled();
	});
});

describe('forgetting', () => {
	it('is asked first, and done on the answer', async () => {
		await draw();
		await fromMenu(COPY.forget.press);
		expect(words(document.body)).toContain(COPY.forget.title(NAMED));
		expect(words(document.body)).toContain(COPY.forget.consequence);
		expect(api.del).not.toHaveBeenCalled();

		await press(COPY.forget.press, '[role="alertdialog"] button, [role="dialog"] button');
		expect(api.del).toHaveBeenCalledWith('/swap/partners/abcd1234');
		expect(show).toHaveBeenCalledWith(COPY.forgotten);
	});
});

describe('the list', () => {
	it('says when it could not be read', async () => {
		vi.mocked(api.get).mockRejectedValue(new Error('no'));
		await draw();
		expect(words(host)).toContain(COPY.cannotLoad);
		expect(words(host)).not.toContain(COPY.none);
	});
});
