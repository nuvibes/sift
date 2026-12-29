/* The General pane: the two confirmations, a change that did not take, and where a link to a row
 * this window does not draw is sent instead. */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import { deleteConfirmationSkipped, forgetDeleteConfirmation } from '$lib/shell/remembered.svelte';
import General from './General.svelte';
import { COPY } from './General.search';
import { revealSetting, ROW_NOT_FOUND } from './settings-anchor.svelte';

const mocks = vi.hoisted(() => ({
	session: { isAdmin: false },
	/* What this window's shell can do: nothing, as in a browser, until a test says otherwise. */
	shell: { device: false, setup: false, restart: false },
	chipSkipped: false,
	restartApp: vi.fn(),
	askBeforeChipRemove: vi.fn(),
	skipChipRemoveConfirm: vi.fn(),
	readServerDesktop: vi.fn(),
	setServerStarts: vi.fn(),
	show: vi.fn()
}));

vi.mock('$lib/shell/session.svelte', () => ({ session: mocks.session }));
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: mocks.show } }));
vi.mock('$lib/bridge', async (original) => {
	const real = await original<typeof import('$lib/bridge')>();
	return {
		...real,
		bridge: {
			...real.bridge,
			canChooseBrowser: () => mocks.shell.device,
			canKeepRunningWhenClosed: () => mocks.shell.device,
			canStartWithWindows: () => mocks.shell.device,
			startsWithWindows: async () => true,
			canForgetMode: () => mocks.shell.setup,
			canRestartApp: () => mocks.shell.restart,
			restartApp: mocks.restartApp
		}
	};
});
vi.mock('$lib/shell/interface-state.svelte', async (original) => ({
	...(await original<typeof import('$lib/shell/interface-state.svelte')>()),
	askBeforeChipRemove: mocks.askBeforeChipRemove,
	chipRemoveSkipped: () => mocks.chipSkipped,
	recallInterfaceState: async () => undefined,
	skipChipRemoveConfirm: mocks.skipChipRemoveConfirm
}));
vi.mock('$lib/desktop/server-shell', async (original) => ({
	...(await original<typeof import('$lib/desktop/server-shell')>()),
	readServerDesktop: mocks.readServerDesktop,
	setServerStartsWithWindows: mocks.setServerStarts,
	thisDevice: async () => null
}));
/* The rows with their own test files, a name each. */
vi.mock('./DatabaseSwitcher.svelte', async () => ({
	default: (await import('$lib/components/AssetModalStub.test.svelte')).default
}));

const SERVER = { has_app: true, machine: 'DESK-ONE', starts_with_windows: false };

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

async function settle() {
	for (let round = 0; round < 8; round += 1) await tick();
	flushSync();
}

async function draw() {
	host = document.createElement('div');
	host.className = 'section-body';
	document.body.append(host);
	drawn = mount(General, { target: host });
	await settle();
}

const switchIn = (row: string) =>
	document.getElementById(row)?.querySelector<HTMLElement>('[role="switch"]');
const groupOf = (id: string) =>
	document.getElementById(id)?.closest<HTMLElement>('.group') ?? document.getElementById(id);
const ringed = () => document.querySelector<HTMLElement>('[data-sift-found]')?.id;

async function press(control: HTMLElement | null | undefined) {
	if (!control) throw new Error('nothing to press');
	control.click();
	await settle();
}

beforeEach(() => {
	mocks.session.isAdmin = false;
	mocks.shell = { device: false, setup: false, restart: false };
	mocks.chipSkipped = false;
	mocks.readServerDesktop.mockResolvedValue(null);
	Element.prototype.scrollIntoView = vi.fn();
});

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	forgetDeleteConfirmation();
	vi.useRealTimers();
	vi.resetAllMocks();
	document.body.innerHTML = '';
});

describe('the confirmations', () => {
	beforeEach(() => {
		mocks.session.isAdmin = true;
	});

	it('asks before deleting from disk until it is turned off here, and again once back on', async () => {
		await draw();
		const asks = switchIn('editing.delete.ask');
		expect(asks?.getAttribute('aria-checked')).toBe('true');

		await press(asks);
		expect(deleteConfirmationSkipped()).toBe(true);
		expect(asks?.getAttribute('aria-checked')).toBe('false');

		await press(asks);
		expect(deleteConfirmationSkipped()).toBe(false);
		expect(asks?.getAttribute('aria-checked')).toBe('true');
	});

	it("shows the account's own answer about removing from a file, and changes it", async () => {
		mocks.chipSkipped = true;
		await draw();
		const asks = switchIn('editing.remove.ask');
		expect(asks?.getAttribute('aria-checked')).toBe('false');

		await press(asks);
		expect(mocks.askBeforeChipRemove).toHaveBeenCalledOnce();
		expect(mocks.skipChipRemoveConfirm).not.toHaveBeenCalled();
		expect(asks?.getAttribute('aria-checked')).toBe('true');

		await press(asks);
		expect(mocks.skipChipRemoveConfirm).toHaveBeenCalledOnce();
		expect(asks?.getAttribute('aria-checked')).toBe('false');
	});
});

it("says when Sift couldn't restart, and offers the restart again", async () => {
	mocks.shell = { device: true, setup: true, restart: true };
	mocks.restartApp.mockResolvedValue(false);
	await draw();
	const restart = document.getElementById('general.restart')?.querySelector('button');

	await press(restart);

	expect(mocks.show).toHaveBeenCalledExactlyOnceWith(COPY.restart.failed, { tone: 'error' });
	expect(restart?.disabled).toBe(false);
});

it('puts the switch of the computer running Sift back when the change does not reach it', async () => {
	mocks.readServerDesktop.mockResolvedValue(SERVER);
	mocks.setServerStarts.mockRejectedValue(new Error('down'));
	await draw();
	const server = groupOf('general.server');
	const starts = server?.querySelector<HTMLElement>('[role="switch"]');

	await press(starts);

	expect(mocks.setServerStarts).toHaveBeenCalledExactlyOnceWith(true);
	expect(starts?.getAttribute('aria-checked')).toBe('false');
	expect(server?.querySelector('[role="alert"]')).not.toBeNull();
});

it.each([
	['an admin', true],
	['a guest', false]
])('offers the choice of library to an admin only: %s', async (_who, isAdmin) => {
	mocks.session.isAdmin = isAdmin;

	await draw();

	expect(host.querySelector('.stub-view') !== null).toBe(isAdmin);
});

describe('a link to a row this window does not draw', () => {
	it.each(['general.restart', 'general.start_with_windows'])(
		'to %s lands on the computer running Sift where that can be changed from here',
		async (key) => {
			mocks.readServerDesktop.mockResolvedValue(SERVER);
			await draw();

			await expect(revealSetting(key)).resolves.toBe(true);

			expect(mocks.show).toHaveBeenCalledExactlyOnceWith(COPY.server.help('DESK-ONE'));
			expect(ringed()).toBe('general.server');
		}
	);

	it('to a row about the window lands on the line saying where it is, in a browser', async () => {
		await draw();

		await expect(revealSetting('general.links_open_in')).resolves.toBe(true);

		expect(mocks.show).toHaveBeenCalledExactlyOnceWith(COPY.inABrowser);
		expect(ringed()).toBe('general.in_a_browser');
	});

	it('to setup says which app has it', async () => {
		await draw();

		await expect(revealSetting('general.run_setup')).resolves.toBe(false);

		expect(mocks.show).toHaveBeenCalledExactlyOnceWith(COPY.setupInTheApp);
	});

	it('to the restart says how to do it by hand where the app cannot', async () => {
		mocks.shell = { device: true, setup: true, restart: false };
		await draw();

		await expect(revealSetting('general.restart')).resolves.toBe(true);

		expect(mocks.show).toHaveBeenCalledExactlyOnceWith(COPY.restart.byHand);
		expect(ringed()).toBe('general.library_location');
	});

	it('to a setting that is nowhere has nothing of its own to say', async () => {
		await draw();
		vi.useFakeTimers();

		const found = revealSetting('general.nothing');
		await vi.advanceTimersByTimeAsync(10_000);

		await expect(found).resolves.toBe(false);
		expect(mocks.show).toHaveBeenCalledExactlyOnceWith(ROW_NOT_FOUND);
	});
});
