/* The device id another Sift is shown: copying it, resetting it after a question, and what stands in
 * its place while there is none. */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import { ApiError } from '$lib/api/client';
import { GREYED } from '$lib/tips/greyed';
import { pressWithMouse } from '../../test-setup';
import DeviceId from './DeviceId.svelte';
import { COPY as PANE } from './Swaps.search';

const COPY = PANE.deviceId;

const mocks = vi.hoisted(() => ({
	get: vi.fn(),
	post: vi.fn(),
	copyText: vi.fn(),
	show: vi.fn()
}));

vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: mocks.show } }));
vi.mock('$lib/shell/clipboard', () => ({ copyText: mocks.copyText }));
vi.mock('$lib/api/client', async (original) => ({
	...(await original<typeof import('$lib/api/client')>()),
	api: { get: mocks.get, post: mocks.post }
}));

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

async function settle() {
	for (let round = 0; round < 8; round += 1) await tick();
	flushSync();
}

async function draw(device: { device_id: string | null; locked: boolean }) {
	mocks.get.mockResolvedValue(device);
	drawn = mount(DeviceId, { target: host });
	await settle();
}

const more = () => host.querySelector<HTMLButtonElement>(`[aria-label="${COPY.more}"]`)!;
const id = () => host.querySelector('.id')?.textContent;

/** Choose the reset in the menu, as far as the question. */
async function askToReset() {
	pressWithMouse(more());
	const item = await vi.waitFor(() => {
		flushSync();
		const found = document.querySelector<HTMLElement>('[role="menuitem"]');
		if (!found) throw new Error('no menu yet');
		return found;
	});
	expect(item.textContent).toContain(COPY.reset.press);
	item.click();
	await settle();
}

async function confirm() {
	document.querySelector<HTMLElement>('[role="alertdialog"] .confirm')?.click();
	await settle();
}

beforeEach(() => {
	host = document.createElement('div');
	document.body.append(host);
});

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	vi.resetAllMocks();
	document.body.innerHTML = '';
});

it.each([
	[true, [[COPY.copied]]],
	[false, [["Sift couldn't copy the device ID", { tone: 'error' }]]]
])('copies the id as it is read out, and says so only if it went: %s', async (copied, said) => {
	mocks.copyText.mockResolvedValue(copied);
	await draw({ device_id: 'abcd1234ef', locked: false });
	expect(id()).toBe('ABCD-1234-EF');

	[...host.querySelectorAll('button')].find((one) => one.textContent?.includes(COPY.copy))?.click();
	await settle();

	expect(mocks.copyText).toHaveBeenCalledExactlyOnceWith('ABCD-1234-EF');
	expect(mocks.show.mock.calls).toEqual(said);
});

describe('a reset', () => {
	it('asks first, then shows the new id', async () => {
		mocks.post.mockResolvedValue({ device_id: '9999aaaa', locked: false });
		await draw({ device_id: 'abcd1234', locked: false });

		await askToReset();
		expect(document.querySelector('[role="alertdialog"]')?.textContent).toContain(
			COPY.reset.consequence
		);
		expect(mocks.post).not.toHaveBeenCalled();
		await confirm();

		expect(mocks.post).toHaveBeenCalledExactlyOnceWith('/swap/device/reset');
		expect(id()).toBe('9999-AAAA');
		expect(mocks.show).toHaveBeenCalledExactlyOnceWith(COPY.wasReset);
	});

	it.each([
		['the reason the server gave', new ApiError(409, 'Conflict', 'A swap is under way.')],
		['a sentence of its own where none came back', new Error('down')]
	])('that is refused keeps the id and says %s', async (_what, error) => {
		mocks.post.mockRejectedValue(error);
		await draw({ device_id: 'abcd1234', locked: false });

		await askToReset();
		await confirm();

		expect(host.querySelector('[role="alert"]')?.textContent).toContain(
			error instanceof ApiError ? 'A swap is under way.' : COPY.cannotReset
		);
		expect(id()).toBe('ABCD-1234');
		expect(more().disabled).toBe(false);
		expect(mocks.show).not.toHaveBeenCalled();
	});
});

it.each([
	['before the first swap', false, COPY.notYet, COPY.notYet],
	['while the saved keys are locked', true, COPY.locked, GREYED.secretsLocked]
])('says why there is no id %s, and offers no reset', async (_when, locked, help, why) => {
	await draw({ device_id: null, locked });

	expect(host.textContent).toContain(help);
	expect(host.textContent).not.toContain(COPY.copied);
	expect([...host.querySelectorAll('button')].map((one) => one.textContent)).not.toContain(
		COPY.copy
	);
	expect(more().disabled).toBe(true);

	more().dispatchEvent(new PointerEvent('pointermove', { bubbles: true }));
	await vi.waitFor(() => {
		flushSync();
		const hints = [...document.querySelectorAll('[role="tooltip"]')];
		expect(hints.map((one) => one.textContent).join('\n')).toContain(why);
	});
});

it('says when the id could not be loaded', async () => {
	mocks.get.mockRejectedValue(new Error('down'));

	drawn = mount(DeviceId, { target: host });
	await settle();

	expect(host.querySelector('[role="alert"]')?.textContent).toContain(COPY.cannotLoad);
	expect(more().disabled).toBe(true);
});
