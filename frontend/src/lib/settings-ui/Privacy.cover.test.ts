/* The Privacy pane's rows, each turned on the page: what it saves, what an unreadable answer leaves
 * alone, and what it draws about a computer running Sift somewhere else. */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import type { ServerDesktop } from '$lib/desktop/server-shell';
import { settingChanges } from '$lib/library/changes.svelte';
import { noServerAt, pressWithMouse } from '../../test-setup';
import { COPY as GENERAL } from './General.search';
import { NETWORK_SHARING } from './NetworkSharing.search';
import Privacy from './Privacy.svelte';
import { revealSetting } from './settings-anchor.svelte';
import type { SettingEntry } from './settings';

const mocks = vi.hoisted(() => ({
	session: { isAdmin: true },
	fetchSettings: vi.fn(),
	saveSettings: vi.fn(),
	readVaultPreferences: vi.fn(),
	readServerDesktop: vi.fn(),
	readServerFirewall: vi.fn(),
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
vi.mock('$lib/desktop/server-shell', async (original) => ({
	...(await original<typeof import('$lib/desktop/server-shell')>()),
	readServerDesktop: mocks.readServerDesktop,
	readServerFirewall: mocks.readServerFirewall
}));
/* The rows with their own reads and their own test files, stood in for here. */
vi.mock('./FailedSignIns.svelte', async () => ({
	default: (await import('$lib/components/AssetModalStub.test.svelte')).default
}));
vi.mock('./MasterKey.svelte', async () => ({
	default: (await import('$lib/components/AssetModalStub.test.svelte')).default
}));

/* A changed setting is also read again by the stores that live as long as the tab. */
noServerAt('/api/settings');

const IDLE = 'vault.lock_after_idle_minutes';
const CONCEALMENT = 'vault.concealment';
const APP_LOCK = 'vault.app_lock_enabled';
const APP_IDLE = 'vault.app_lock_after_idle_minutes';
const DAYS = 'sessions.stay_signed_in_days';
const ADDRESS = 'network.public_address';
const KEEP = 'history.keep';
const SEARCHES = 'search.keep_records_days';

const ENTRIES: SettingEntry[] = [
	{
		key: CONCEALMENT,
		value: 'fully_gone',
		default: 'fully_gone',
		choices: ['fully_gone', 'placeholder'],
		choice_labels: ['Leave no trace', 'Show a locked tile']
	},
	{ key: IDLE, value: 10, default: 15 },
	{ key: APP_LOCK, value: false, default: false },
	{ key: APP_IDLE, value: 0, default: 0 },
	{ key: DAYS, value: 30, default: 30 },
	{ key: ADDRESS, value: '', default: '' },
	{ key: KEEP, value: true, default: true },
	{ key: SEARCHES, value: 90, default: 90 }
];

const PREFS = {
	[CONCEALMENT]: 'fully_gone',
	[IDLE]: 10,
	'vault.lock_on_blur': false,
	'vault.lock_on_launch': true,
	'vault.lock_on_close': true,
	[APP_LOCK]: false,
	[APP_IDLE]: 0
};

const AFAR: ServerDesktop = {
	has_app: true,
	machine: 'ATTIC',
	starts_with_windows: null,
	sharing: { address: 'http://attic.example.com:5171', enabled: true, live: true, port: 5171 }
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
	host.className = 'section-body';
	document.body.append(host);
	drawn = mount(Privacy, { target: host });
	await settle();
}

function control(key: string): HTMLElement {
	const found = document.getElementById(`${key}-control`);
	if (!found) throw new Error(`no control for ${key}`);
	return found;
}

/** Type into a row's box and leave it. */
async function enter(key: string, text: string) {
	const box = control(key) as HTMLInputElement;
	box.value = text;
	box.dispatchEvent(new Event('input', { bubbles: true }));
	box.dispatchEvent(new Event('change', { bubbles: true }));
	box.dispatchEvent(new FocusEvent('blur'));
	await settle();
}

const reading = (key: string) => (control(key) as HTMLInputElement).value;

beforeEach(() => {
	vi.clearAllMocks();
	mocks.session.isAdmin = true;
	mocks.fetchSettings.mockResolvedValue([{ name: 'privacy', settings: ENTRIES }]);
	mocks.readVaultPreferences.mockResolvedValue({ ...PREFS });
	mocks.saveSettings.mockResolvedValue(undefined);
	mocks.readServerDesktop.mockResolvedValue(null);
	mocks.readServerFirewall.mockResolvedValue({ state: 'open' });
	Element.prototype.scrollIntoView = vi.fn();
	for (const name of ['setPointerCapture', 'releasePointerCapture', 'hasPointerCapture'] as const) {
		if (!(name in Element.prototype)) {
			Object.defineProperty(Element.prototype, name, { value: () => false, writable: true });
		}
	}
});

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	host.remove();
	document.body.innerHTML = '';
});

describe("the vault's rows", () => {
	it('saves how Hidden hides, as the choice that was picked', async () => {
		await show();

		pressWithMouse(control(CONCEALMENT));
		await settle();
		pressWithMouse(
			[...document.querySelectorAll('.ui-select-item')].find((one) =>
				one.textContent?.includes('Show a locked tile')
			)
		);
		await settle();

		expect(mocks.saveSettings).toHaveBeenCalledExactlyOnceWith({ [CONCEALMENT]: 'placeholder' });
		expect(control(CONCEALMENT).textContent).toContain('Show a locked tile');
	});

	it.each([IDLE, APP_IDLE])('saves the minutes typed for %s, a day at the most', async (key) => {
		await show();

		await enter(key, '5000');

		expect(mocks.saveSettings).toHaveBeenCalledExactlyOnceWith({ [key]: 1440 });
		expect(reading(key)).toBe('1440');
	});

	it('turns the lock on Sift itself on', async () => {
		await show();

		control(APP_LOCK).click();
		await settle();

		expect(mocks.saveSettings).toHaveBeenCalledExactlyOnceWith({ [APP_LOCK]: true });
		expect(control(APP_LOCK).getAttribute('aria-checked')).toBe('true');
	});

	it('draws the new timer when it was changed somewhere else', async () => {
		await show();
		mocks.readVaultPreferences.mockResolvedValue({ ...PREFS, [IDLE]: 25 });

		settingChanges.changed();
		await settle();

		expect(reading(IDLE)).toBe('25');
	});
});

describe("the installation's rows", () => {
	it.each([
		['how long a sign-in lasts', DAYS, '7', 7],
		['the public address', ADDRESS, 'sift.example.com', 'sift.example.com'],
		['how long searches are kept', SEARCHES, '14', 14]
	])('saves %s', async (_what, key, typed, saved) => {
		await show();

		await enter(key, typed);

		expect(mocks.saveSettings).toHaveBeenCalledExactlyOnceWith({ [key]: saved });
		expect(reading(key)).toBe(typed);
	});

	it('lets a guest stop their own history, and offers none of the rows for everybody', async () => {
		mocks.session.isAdmin = false;
		await show();

		control(KEEP).click();
		await settle();

		expect(mocks.saveSettings).toHaveBeenCalledExactlyOnceWith({ [KEEP]: false });
		for (const key of [DAYS, ADDRESS, SEARCHES]) expect(document.getElementById(key)).toBeNull();
		expect(mocks.readServerDesktop).not.toHaveBeenCalled();
	});
});

describe('sharing from another computer', () => {
	const sharingSwitch = () =>
		host.querySelector(`[role="switch"][aria-label="${NETWORK_SHARING.name}"]`);

	it('draws the switch and the firewall of the computer running Sift', async () => {
		mocks.readServerDesktop.mockResolvedValue(AFAR);
		await show();

		expect(sharingSwitch()?.getAttribute('aria-checked')).toBe('true');
		expect(host.textContent).toContain(GENERAL.server.firewall.open(5171));
	});

	it('leaves the firewall out while nothing is shared', async () => {
		mocks.readServerDesktop.mockResolvedValue({
			...AFAR,
			sharing: { address: null, enabled: false, live: false, port: 5171 }
		} satisfies ServerDesktop);
		await show();

		expect(sharingSwitch()?.getAttribute('aria-checked')).toBe('false');
		expect(host.textContent).not.toContain(GENERAL.server.firewall.label);
	});

	it.each([
		['names that computer where it can be reached', AFAR, GENERAL.server.help('ATTIC')],
		['says to use the app where it cannot', null, GENERAL.sharingInTheApp]
	])('answers a link to the switch: %s', async (_what, desk, sentence) => {
		mocks.readServerDesktop.mockResolvedValue(desk);
		await show();

		await expect(revealSetting('privacy.network_sharing')).resolves.toBe(true);

		expect(mocks.show).toHaveBeenCalledExactlyOnceWith(sentence);
		const rung = document.getElementById('privacy.reaching');
		expect(rung?.dataset.siftFound).toBe('');
	});

	it('says nothing about any other setting that is not on the pane', async () => {
		vi.useFakeTimers();
		try {
			await show();
			const found = revealSetting('playback.volume');
			await vi.advanceTimersByTimeAsync(5000);

			await expect(found).resolves.toBe(false);
			expect(mocks.show).not.toHaveBeenCalledWith(GENERAL.sharingInTheApp);
		} finally {
			vi.useRealTimers();
		}
	});
});
