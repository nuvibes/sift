/* The Privacy pane mounted: the vault's switches saving and snapping back, clearing your history,
 * signing everyone out, and what an admin sees that a guest does not. */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import { COPY } from './Privacy.search';
import Privacy from './Privacy.svelte';

const mocks = vi.hoisted(() => ({
	session: { isAdmin: true },
	fetchSettings: vi.fn(),
	saveSettings: vi.fn(),
	readVaultPreferences: vi.fn(),
	del: vi.fn(),
	post: vi.fn(),
	show: vi.fn()
}));

vi.mock('$lib/shell/session.svelte', () => ({ session: mocks.session }));
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: mocks.show } }));
vi.mock('$lib/settings-ui/settings', async (original) => ({
	...(await original<typeof import('$lib/settings-ui/settings')>()),
	fetchSettings: mocks.fetchSettings,
	saveSettings: mocks.saveSettings
}));
vi.mock('$lib/shell/vault-preferences', async (original) => ({
	...(await original<typeof import('$lib/shell/vault-preferences')>()),
	readVaultPreferences: mocks.readVaultPreferences
}));
vi.mock('$lib/desktop/server-shell', () => ({
	readServerDesktop: async () => null,
	reachesServer: () => false
}));
vi.mock('$lib/api/client', async (original) => ({
	...(await original<typeof import('$lib/api/client')>()),
	api: { get: vi.fn(), put: vi.fn(), post: mocks.post, del: mocks.del }
}));
/* The rows with their own reads and their own test files, stood in for here. */
vi.mock('./FailedSignIns.svelte', async () => ({
	default: (await import('$lib/components/AssetModalStub.test.svelte')).default
}));
vi.mock('./MasterKey.svelte', async () => ({
	default: (await import('$lib/components/AssetModalStub.test.svelte')).default
}));
vi.mock('./NetworkSharing.svelte', async () => ({
	default: (await import('$lib/components/AssetModalStub.test.svelte')).default
}));
vi.mock('./ServerFirewall.svelte', async () => ({
	default: (await import('$lib/components/AssetModalStub.test.svelte')).default
}));
vi.mock('./ServerSharing.svelte', async () => ({
	default: (await import('$lib/components/AssetModalStub.test.svelte')).default
}));

const BLUR = 'vault.lock_on_blur';
const HIDE_PROFILE = 'Hide your profile folder in paths';

const SECTIONS = [
	{
		name: 'privacy',
		settings: [
			{ key: BLUR, value: false, label: 'Lock when Sift is in the background' },
			{ key: 'sessions.stay_signed_in_days', value: 30, label: 'Stay signed in for' },
			{ key: 'paths.hide_account_name', value: false, label: HIDE_PROFILE }
		]
	}
];

const PREFS = {
	'vault.concealment': 'fully_gone',
	'vault.lock_after_idle_minutes': 10,
	[BLUR]: false,
	'vault.lock_on_launch': true,
	'vault.lock_on_close': true,
	'vault.app_lock_enabled': false,
	'vault.app_lock_after_idle_minutes': 0
};

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

async function settle() {
	for (let round = 0; round < 8; round += 1) {
		flushSync();
		await tick();
	}
	flushSync();
}

async function show() {
	host = document.createElement('div');
	document.body.append(host);
	drawn = mount(Privacy, { target: host });
	await settle();
}

const words = (one: Element) => (one.textContent ?? '').replace(/[\uE000-\uF8FF]/g, '').trim();
const said = () => mocks.show.mock.calls.map(([message]) => message);

function buttonNamed(name: string): HTMLButtonElement | undefined {
	return [...document.querySelectorAll<HTMLButtonElement>('button')].find(
		(one) => words(one) === name || one.getAttribute('aria-label') === name
	);
}

async function pressThenConfirm(press: string, confirm: string) {
	buttonNamed(press)?.click();
	await settle();
	const dialog = document.querySelector('[role="alertdialog"], [role="dialog"]') as HTMLElement;
	[...dialog.querySelectorAll<HTMLButtonElement>('button')]
		.find((one) => words(one) === confirm)
		?.click();
	await settle();
}

beforeEach(() => {
	vi.clearAllMocks();
	mocks.session.isAdmin = true;
	mocks.fetchSettings.mockResolvedValue(SECTIONS);
	mocks.readVaultPreferences.mockResolvedValue({ ...PREFS });
	mocks.saveSettings.mockResolvedValue(undefined);
	for (const name of ['setPointerCapture', 'releasePointerCapture', 'hasPointerCapture'] as const) {
		if (!(name in Element.prototype)) {
			Object.defineProperty(Element.prototype, name, { value: () => false, writable: true });
		}
	}
});

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	host?.remove();
	document.body.innerHTML = '';
});

describe("the vault's switches", () => {
	const blurSwitch = () => {
		const tag = [...host.querySelectorAll('label')].find((one) =>
			words(one).startsWith('Lock when Sift is in the background')
		);
		return tag?.htmlFor ? document.getElementById(tag.htmlFor) : null;
	};

	it('saves the one that was turned', async () => {
		await show();

		blurSwitch()?.click();
		await settle();

		expect(mocks.saveSettings).toHaveBeenCalledWith({ [BLUR]: true });
		expect(blurSwitch()?.getAttribute('aria-checked')).toBe('true');
	});

	it('snaps back and says so when the save is refused', async () => {
		mocks.saveSettings.mockImplementation(
			() => new Promise((_, refuse) => setTimeout(() => refuse(new Error('down')), 0))
		);
		await show();

		blurSwitch()?.click();
		await settle();
		await new Promise((done) => setTimeout(done, 5));
		await settle();

		expect(blurSwitch()?.getAttribute('aria-checked')).toBe('false');
		expect(said()).toContain("Sift couldn't save that setting");
	});

	it('says the settings could not be loaded rather than drawing them empty', async () => {
		mocks.readVaultPreferences.mockRejectedValue(new Error('down'));
		await show();

		expect(host.textContent).toContain(
			"Sift couldn't load these settings. Reload the page to try again."
		);
	});
});

describe('clearing your history', () => {
	it('deletes it after the question and says so', async () => {
		mocks.del.mockResolvedValue(undefined);
		await show();

		await pressThenConfirm(COPY.yourHistory.clear.link, COPY.yourHistory.clear.confirm);

		expect(mocks.del).toHaveBeenCalledWith('/insights/history');
		expect(said()).toContain(COPY.yourHistory.clear.done);
	});

	it('says when it could not be cleared', async () => {
		mocks.del.mockRejectedValue(new Error('down'));
		await show();

		await pressThenConfirm(COPY.yourHistory.clear.link, COPY.yourHistory.clear.confirm);

		expect(said()).toContain(COPY.yourHistory.clear.failed);
	});
});

describe('signing everyone out', () => {
	it('ends every other sign-in after the question and says so', async () => {
		mocks.post.mockResolvedValue(undefined);
		await show();

		await pressThenConfirm(COPY.everyone.label, COPY.everyone.confirm);

		expect(mocks.post).toHaveBeenCalledWith('/auth/sign-out-everyone');
		expect(said()).toContain(COPY.everyone.done);
	});

	it('says when it could not', async () => {
		mocks.post.mockRejectedValue(new Error('down'));
		await show();

		await pressThenConfirm(COPY.everyone.label, COPY.everyone.confirm);

		expect(said()).toContain(COPY.everyone.failed);
	});

	it('is not offered to a guest', async () => {
		mocks.session.isAdmin = false;
		await show();

		expect(buttonNamed(COPY.everyone.label)).toBeUndefined();
		expect(buttonNamed(COPY.yourHistory.clear.link)).toBeDefined();
	});
});

/* The server blurs the name for an admin alone: a guest is never sent a full path. */
describe('File locations', () => {
	it('is drawn for an admin, and saves', async () => {
		await show();

		const tag = [...host.querySelectorAll('label')].find((one) =>
			words(one).startsWith(HIDE_PROFILE)
		);
		document.getElementById(tag?.htmlFor ?? '')?.click();
		await settle();

		expect(host.textContent).toContain(COPY.locations.heading);
		expect(mocks.saveSettings).toHaveBeenCalledWith({ 'paths.hide_account_name': true });
	});

	it('is not offered to a guest, for whom it would change nothing', async () => {
		mocks.session.isAdmin = false;
		await show();

		expect(host.textContent).not.toContain(COPY.locations.heading);
		expect(host.textContent).not.toContain(HIDE_PROFILE);
		expect(host.textContent).toContain(COPY.yourHistory.heading);
	});
});
