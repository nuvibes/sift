/* The Playback pane's hand-drawn rows: where a screenshot is saved, what leaving the popout does,
 * and what a link to a row that is not drawn is told. */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import { GREYED } from '$lib/tips/greyed';
import { pressWithMouse } from '../../test-setup';
import Playback from './Playback.svelte';
import { COPY } from './Playback.search';
import { hiddenWhile, revealSetting, ROW_NOT_FOUND } from './settings-anchor.svelte';
import type { SettingEntry } from './settings';

const mocks = vi.hoisted(() => ({
	session: { isAdmin: true },
	inTheApp: false,
	get: vi.fn(),
	fetchSettings: vi.fn(),
	saveSettings: vi.fn(),
	remember: vi.fn(),
	show: vi.fn()
}));

vi.mock('$lib/shell/session.svelte', () => ({ session: mocks.session }));
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: mocks.show } }));
vi.mock('$lib/api/client', async (original) => ({
	...(await original<typeof import('$lib/api/client')>()),
	api: { get: mocks.get, post: vi.fn(), put: vi.fn() }
}));
vi.mock('$lib/bridge', async (original) => {
	const real = await original<typeof import('$lib/bridge')>();
	return { ...real, bridge: { ...real.bridge, isDesktop: () => mocks.inTheApp } };
});
vi.mock('$lib/remote/offer.svelte', () => ({
	screenOffer: { thisBrowser: false, setThisBrowser: vi.fn() }
}));
vi.mock('$lib/settings-ui/settings', async (original) => ({
	...(await original<typeof import('$lib/settings-ui/settings')>()),
	fetchSettings: mocks.fetchSettings,
	saveSettings: mocks.saveSettings
}));
vi.mock('$lib/shell/interface-state.svelte', async (original) => ({
	...(await original<typeof import('$lib/shell/interface-state.svelte')>()),
	recallInterfaceState: async () => undefined,
	popoutLeavesToMini: () => true,
	rememberPopoutLeavesToMini: mocks.remember
}));

const SCREENSHOT = 'playback.screenshot';
const FOLDER = 'playback.screenshot_folder';

/** The pane's settings, a screenshot being copied or saved. */
const entries = (screenshot: 'copy' | 'save'): SettingEntry[] => [
	{
		key: SCREENSHOT,
		value: screenshot,
		default: 'copy',
		label: 'What a screenshot does',
		choices: ['copy', 'save'],
		choice_labels: ['Copy it', 'Save it']
	},
	{ key: FOLDER, value: '', default: '', label: 'Save screenshots in' },
	{ key: 'playback.volume', value: 1, default: 1, label: 'Volume' }
];

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

async function settle() {
	for (let round = 0; round < 10; round += 1) await tick();
	flushSync();
}

async function draw(screenshot: 'copy' | 'save' = 'copy') {
	mocks.fetchSettings.mockResolvedValue([{ name: 'Playback', settings: entries(screenshot) }]);
	host = document.createElement('div');
	host.className = 'section-body';
	document.body.append(host);
	drawn = mount(Playback, { target: host });
	await settle();
}

const switchOn = (row: string) => host.querySelector<HTMLElement>(`[id="${row}"] [role="switch"]`)!;

beforeEach(() => {
	mocks.session.isAdmin = true;
	mocks.inTheApp = false;
	mocks.saveSettings.mockResolvedValue(undefined);
	mocks.get.mockImplementation(async (path: string) =>
		path === '/library/folders'
			? { folders: [{ id: 'f1', name: 'Stills', rel_path: 'Stills', writable: true }] }
			: { default: { dest_folder_id: null }, sites: [] }
	);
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
	vi.useRealTimers();
	vi.resetAllMocks();
	document.body.innerHTML = '';
});

describe('the folder a screenshot is saved in', () => {
	it("is chosen from the library's folders while a screenshot is saved", async () => {
		await draw('save');
		const row = document.getElementById(FOLDER);

		pressWithMouse(row?.querySelector('.ui-select'));
		await settle();
		pressWithMouse(
			[...document.querySelectorAll('.ui-select-item')].find((one) =>
				one.textContent?.includes('Stills')
			)
		);
		await settle();

		expect(mocks.saveSettings).toHaveBeenCalledExactlyOnceWith({ [FOLDER]: 'f1' });
		expect(row?.querySelector('.ui-select')?.textContent).toContain('Stills');
	});

	it.each([
		['while a screenshot is copied', 'copy', true],
		['to a guest', 'save', false]
	] as const)('is not offered %s', async (_when, screenshot, isAdmin) => {
		mocks.session.isAdmin = isAdmin;
		await draw(screenshot);

		expect(document.getElementById(SCREENSHOT)).not.toBeNull();
		expect(document.getElementById(FOLDER)).toBeNull();
	});
});

describe('a link to a row that is not drawn', () => {
	it.each([
		[
			'names the choice that hides the folder',
			true,
			hiddenWhile('Save screenshots in', 'What a screenshot does', 'Copy it')
		],
		['tells a guest the folder is for an admin to choose', false, COPY.folderIsAdmins]
	])('%s, and rings that choice', async (_what, isAdmin, sentence) => {
		mocks.session.isAdmin = isAdmin;
		await draw();

		await expect(revealSetting(FOLDER)).resolves.toBe(true);

		expect(mocks.show).toHaveBeenCalledExactlyOnceWith(sentence);
		expect(document.getElementById(SCREENSHOT)?.dataset.siftFound).toBe('');
	});

	it('says what is set on the player is set there', async () => {
		await draw();

		await expect(revealSetting('playback.volume')).resolves.toBe(false);

		expect(mocks.show).toHaveBeenCalledExactlyOnceWith(COPY.onThePlayer('Volume'));
	});

	it.each([
		['an unknown setting', 'copy', 'playback.nothing'],
		['a setting of the player this library does not have', 'copy', 'playback.muted']
	] as const)('has nothing of its own to say of %s', async (_what, screenshot, key) => {
		await draw(screenshot);
		vi.useFakeTimers();

		const found = revealSetting(key);
		await vi.advanceTimersByTimeAsync(5_000);

		await expect(found).resolves.toBe(false);
		expect(mocks.show).toHaveBeenCalledExactlyOnceWith(ROW_NOT_FOUND);
	});
});

describe('the switches of this account and this browser', () => {
	it('remembers that leaving the popout stops the video', async () => {
		await draw();
		const leaving = switchOn('playback.popout.leave_to_mini');
		expect(leaving.getAttribute('aria-checked')).toBe('true');

		leaving.click();
		await settle();

		expect(mocks.remember).toHaveBeenCalledExactlyOnceWith(false);
		expect(leaving.getAttribute('aria-checked')).toBe('false');
	});

	it("says on the remote switch why it cannot be turned off in Sift's app", async () => {
		mocks.inTheApp = true;
		await draw();

		switchOn('playback.remote.this_browser').dispatchEvent(
			new PointerEvent('pointermove', { bubbles: true })
		);

		await vi.waitFor(() => {
			flushSync();
			const hint = document.querySelector('[role="tooltip"]');
			expect(hint?.querySelector('.heading')?.textContent).toBe(COPY.thisBrowser.name);
			expect(hint?.textContent).toContain(GREYED.alwaysInTheApp);
		});
	});
});
