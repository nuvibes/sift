/* A folder setting is chosen by pointing at it in the one folder sheet, never typed. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';

import { api } from '$lib/api/client';
import FolderChoice from './FolderChoice.svelte';
import type { SettingEntry } from '$lib/settings-ui/settings';

const entry = {
	key: 'backup.folder',
	label: 'Backup folder',
	help: 'Where backups go.',
	value: '',
	default: ''
} as unknown as SettingEntry;

let drawn: Record<string, unknown> | null = null;

beforeEach(() => {
	vi.spyOn(api, 'get').mockImplementation(async (_path: string, init?: unknown) => {
		const inside = (init as { query?: { path?: string } } | undefined)?.query?.path;
		return {
			entries: inside ? [] : [{ name: 'Backups', path: 'D:\\Backups' }],
			breadcrumb: inside ? [{ name: 'Backups', path: inside }] : [],
			path: inside ?? '',
			file_count: 0,
			nothing_granted: false,
			writable: true,
			read_only_mount: false,
			files: []
		};
	});
});

afterEach(() => {
	vi.restoreAllMocks();
	if (drawn) unmount(drawn);
	drawn = null;
	document.body.innerHTML = '';
	delete (window as { sift?: unknown }).sift;
});

function draw(value: string, onchange: (folder: string) => void): HTMLElement {
	const host = document.createElement('div');
	document.body.append(host);
	drawn = mount(FolderChoice, {
		target: host,
		props: { entry, value, empty: "Beside Sift's own data", reset: 'Use the default', onchange }
	}) as Record<string, unknown>;
	flushSync();
	return host;
}

function press(host: HTMLElement, words: string): HTMLButtonElement | undefined {
	return [...host.querySelectorAll('button')].find((one) => one.textContent?.includes(words));
}

it('draws no box to type into, and says what an empty folder means', () => {
	const host = draw('', vi.fn());
	expect(host.querySelector('input')).toBeNull();
	expect(host.textContent).toContain("Beside Sift's own data");
	expect(press(host, 'Use the default')).toBeUndefined();
});

it('keeps a folder reading left to right in a row that cuts its start', () => {
	const host = draw('D:\\Pictures\\Backups', vi.fn());
	const chosen = host.querySelector('.chosen')!;
	expect(chosen.querySelector('bdi')?.textContent).toBe('D:\\Pictures\\Backups');
});

it('chooses the folder one press in the sheet opened', async () => {
	const onchange = vi.fn();
	const host = draw('', onchange);

	press(host, 'Choose')?.click();
	await vi.waitFor(() => {
		flushSync();
		expect(document.querySelector('.entry')).not.toBeNull();
	});
	const use = press(document.body, 'Use this folder')!;
	expect(use.disabled).toBe(true);
	document.querySelector<HTMLButtonElement>('.entry')!.click();
	await vi.waitFor(() => {
		flushSync();
		expect(use.disabled).toBe(false);
	});
	use.click();

	await vi.waitFor(() => expect(onchange).toHaveBeenCalledWith('D:\\Backups'));
});

it('closes the sheet on a choice whose handler gives the folder back', async () => {
	let kept = '';
	const host = draw('', (folder) => (kept = folder));

	press(host, 'Choose')?.click();
	await vi.waitFor(() => {
		flushSync();
		expect(document.querySelector('.entry')).not.toBeNull();
	});
	document.querySelector<HTMLButtonElement>('.entry')!.click();
	await vi.waitFor(() => {
		flushSync();
		expect(press(document.body, 'Use this folder')!.disabled).toBe(false);
	});
	press(document.body, 'Use this folder')!.click();

	await vi.waitFor(() => {
		flushSync();
		expect(kept).toBe('D:\\Backups');
		expect(press(document.body, 'Use this folder')).toBeUndefined();
	});
	expect(document.body.textContent).not.toContain('D:\\Backups');
});

it("offers this computer's own folder dialog in the sheet where the app has one", async () => {
	(window as { sift?: unknown }).sift = {
		chooseFolder: vi.fn().mockResolvedValue('E:\\Elsewhere')
	};
	const onchange = vi.fn();
	const host = draw('', onchange);

	press(host, 'Choose')?.click();
	await vi.waitFor(() => {
		flushSync();
		expect(press(document.body, 'Choose in Explorer')).toBeDefined();
	});
	press(document.body, 'Choose in Explorer')!.click();
	await tick();

	await vi.waitFor(() => expect(onchange).toHaveBeenCalledWith('E:\\Elsewhere'));
});

it('offers the way back to the default place once a folder is chosen', () => {
	const onchange = vi.fn();
	const host = draw('D:\\Backups', onchange);
	press(host, 'Use the default')?.click();
	expect(onchange).toHaveBeenCalledWith('');
});
