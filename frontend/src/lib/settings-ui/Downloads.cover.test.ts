/* The Downloads pane: what a change saves, what a refusal puts back, and the figure and the link
 * only this pane can give. */

import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import Downloads from './Downloads.svelte';
import { COPY } from './Downloads.search';
import { drilldown } from './drilldown.svelte';
import DrilldownPage from './DrilldownPage.svelte';
import { drawnOn, revealSetting } from './settings-anchor.svelte';
import type { SettingEntry } from './settings';

const mocks = vi.hoisted(() => ({
	get: vi.fn(),
	fetchSettings: vi.fn(),
	saveSettings: vi.fn(),
	show: vi.fn()
}));

vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: mocks.show } }));
vi.mock('$lib/api/client', async (original) => ({
	...(await original<typeof import('$lib/api/client')>()),
	api: { get: mocks.get }
}));
vi.mock('$lib/settings-ui/settings', async (original) => ({
	...(await original<typeof import('$lib/settings-ui/settings')>()),
	fetchSettings: mocks.fetchSettings,
	saveSettings: mocks.saveSettings
}));
/* Folders and file names have their own test file. */
vi.mock('./NamingTemplate.svelte', async () => ({
	default: (await import('$lib/components/AssetModalStub.test.svelte')).default
}));

const REMEMBER = 'download.remember';
const RETRIES = 'download.retries';
const AT_ONCE = 'download.at_once';
const SETTINGS: SettingEntry[] = [
	{ key: REMEMBER, value: true, default: true, label: 'Skip links you already downloaded' },
	{ key: RETRIES, value: 3, default: 3, label: 'Retries per download' },
	{ key: AT_ONCE, value: 0, default: 0, label: 'Downloads at once', automatic_label: 'Default' },
	{ key: 'download.paused', value: false, default: false, label: 'Pause downloads' }
];

let host: HTMLElement;
let drawn: Record<string, unknown>[] = [];

async function settle() {
	for (let round = 0; round < 8; round += 1) await tick();
	flushSync();
}

async function draw() {
	host = document.createElement('div');
	host.className = 'section-body';
	document.body.append(host);
	drawn = [
		mount(Downloads, { target: host }),
		mount(DrilldownPage, { target: host, props: { behind: 'Downloads' } })
	];
	await settle();
}

async function openMore() {
	document.getElementById('downloads.more')?.querySelector('button')?.click();
	await settle();
}

const control = (key: string) => document.getElementById(`${key}-control`) as HTMLInputElement;

async function type(key: string, text: string) {
	control(key).value = text;
	control(key).dispatchEvent(new Event('input', { bubbles: true }));
	control(key).dispatchEvent(new FocusEvent('blur'));
	await settle();
}

beforeEach(() => {
	mocks.fetchSettings.mockResolvedValue([{ name: 'Downloads', settings: SETTINGS }]);
	mocks.saveSettings.mockResolvedValue(undefined);
	mocks.get.mockResolvedValue({ worker_concurrency: 6 });
});

afterEach(() => {
	for (const one of drawn) unmount(one);
	drawn = [];
	drilldown.close();
	vi.resetAllMocks();
	document.body.innerHTML = '';
});

it('saves a change on the pane as that one setting', async () => {
	await draw();

	control(REMEMBER).click();
	await settle();

	expect(mocks.saveSettings).toHaveBeenCalledExactlyOnceWith({ [REMEMBER]: false });
	expect(control(REMEMBER).getAttribute('aria-checked')).toBe('false');
	expect(mocks.show).not.toHaveBeenCalled();
});

it('saves a change on the More settings page as that one setting', async () => {
	await draw();
	await openMore();

	await type(RETRIES, '5');

	expect(mocks.saveSettings).toHaveBeenCalledExactlyOnceWith({ [RETRIES]: 5 });
	expect(control(RETRIES).value).toBe('5');
});

it('puts a refused change back and says so', async () => {
	mocks.saveSettings.mockRejectedValue(new Error('down'));
	await draw();

	control(REMEMBER).click();
	await settle();

	expect(control(REMEMBER).getAttribute('aria-checked')).toBe('true');
	expect(mocks.show).toHaveBeenCalledExactlyOnceWith(COPY.notSaved, {
		tone: 'error',
		failure: expect.anything()
	});
});

it.each([
	['how many the default means here', { worker_concurrency: 6 }, 'Default (6)'],
	['the word alone where that is not known', null, 'Default']
])('says %s', async (_what, hardware, reading) => {
	if (hardware === null) mocks.get.mockRejectedValue(new Error('down'));
	await draw();
	await openMore();

	expect(control(AT_ONCE).value).toBe(reading);
});

it('says when the settings could not be read, with the folders still drawn', async () => {
	mocks.fetchSettings.mockRejectedValue(new Error('down'));

	await draw();

	expect(host.textContent).toContain(COPY.cannotLoad);
	expect(host.querySelector('.stub-view')).not.toBeNull();
});

it('sends a link to the pause on to the screen that draws it', async () => {
	await draw();

	await expect(revealSetting('download.paused')).resolves.toBe(false);

	expect(mocks.show).toHaveBeenCalledExactlyOnceWith(
		drawnOn('Pause downloads', { href: '/downloads', label: COPY.downloadsScreen }).because
	);
});
