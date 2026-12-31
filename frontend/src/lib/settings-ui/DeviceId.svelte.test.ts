/* Settings > Swaps > Your device id: what a refused press says, and one tooltip on its dots. */

import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

const mocks = vi.hoisted(() => ({
	swapDevice: vi.fn(),
	resetDevice: vi.fn(),
	copyText: vi.fn(),
	show: vi.fn()
}));

vi.mock('$lib/components/swap/swap', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/components/swap/swap')>()),
	swapDevice: mocks.swapDevice,
	resetDevice: mocks.resetDevice
}));
vi.mock('$lib/shell/clipboard', () => ({ copyText: mocks.copyText }));
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: mocks.show } }));

import DeviceId from './DeviceId.svelte';
import { COPY as PANE } from './Swaps.search';

const COPY = PANE.deviceId;
const HELD = { device_id: 'ab12cd34ef56ab12', locked: false };

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

beforeEach(() => {
	for (const mock of Object.values(mocks)) mock.mockReset();
	mocks.swapDevice.mockResolvedValue(HELD);
	host = document.createElement('div');
	document.body.append(host);
});

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	document.body.innerHTML = '';
});

async function settle(): Promise<void> {
	for (let turn = 0; turn < 8; turn += 1) await Promise.resolve();
	flushSync();
}

async function draw(): Promise<void> {
	drawn = mount(DeviceId, { target: host }) as Record<string, unknown>;
	await settle();
}

const dots = () => host.querySelector<HTMLButtonElement>(`[aria-label="${COPY.more}"]`)!;

async function reset(): Promise<void> {
	dots().click();
	await vi.waitFor(() => expect(document.querySelector('[role="menuitem"]')).not.toBeNull());
	document.querySelector<HTMLElement>('[role="menuitem"]')?.click();
	await vi.waitFor(() =>
		expect(document.querySelector('[role="alertdialog"] .confirm')).not.toBeNull()
	);
	document.querySelector<HTMLElement>('[role="alertdialog"] .confirm')?.click();
	await settle();
}

it('says so when the device id could not be copied', async () => {
	mocks.copyText.mockResolvedValue(false);
	await draw();
	[...host.querySelectorAll('button')].find((one) => one.textContent?.includes(COPY.copy))?.click();
	await settle();
	expect(mocks.show).toHaveBeenCalledWith("Sift couldn't copy the device ID", { tone: 'error' });
});

it('takes a refused reset back once a reset goes through', async () => {
	mocks.resetDevice.mockRejectedValueOnce(new Error('down')).mockResolvedValue(HELD);
	await draw();
	await reset();
	expect(host.textContent).toContain(COPY.cannotReset);
	await vi.waitFor(() => {
		flushSync();
		expect(document.querySelector('[role="alertdialog"]')).toBeNull();
	});
	await reset();
	expect(mocks.resetDevice).toHaveBeenCalledTimes(2);
	expect(host.textContent).not.toContain(COPY.cannotReset);
});

it('wears one tooltip on the dots while they are greyed, saying why', async () => {
	mocks.swapDevice.mockResolvedValue({ device_id: null, locked: false });
	await draw();
	expect(dots().disabled).toBe(true);
	dots().dispatchEvent(new MouseEvent('pointermove', { bubbles: true }));
	await new Promise((shown) => setTimeout(shown, 300));
	flushSync();
	const tips = [...document.querySelectorAll('[role="tooltip"]')];
	expect(tips).toHaveLength(1);
	expect(tips[0].textContent).toContain(COPY.notYet);
});
