/*
 * Removing extra copies by themselves: every change into a mode asks first, with the count, since
 * each starts a pass, and turning it off asks nothing.
 */

import { pressWithMouse } from '../../../test-setup';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';

for (const name of ['setPointerCapture', 'releasePointerCapture', 'hasPointerCapture'] as const) {
	if (!(name in Element.prototype)) {
		Object.defineProperty(Element.prototype, name, { value: () => false, writable: true });
	}
}

const shared = vi.hoisted(() => ({
	mode: 'off' as string,
	get: vi.fn(),
	post: vi.fn()
}));

vi.mock('$lib/api/client', async (importOriginal) => {
	const real = await importOriginal<typeof import('$lib/api/client')>();
	return { ...real, api: { get: shared.get, post: shared.post } };
});

import ExtraCopiesBar from './ExtraCopiesBar.svelte';

function viewOf(mode: string) {
	return {
		mode,
		choices: [
			{ key: 'off', label: 'Off' },
			{ key: 'sift', label: 'Remove from Sift' },
			{ key: 'disk', label: 'Delete from disk' }
		],
		last: null,
		left: [],
		left_total: 0
	};
}

let host: HTMLElement;
let mounted: Record<string, unknown> | null = null;

beforeEach(() => {
	shared.get.mockImplementation(async (path: string) =>
		path.endsWith('/count') ? { copies: 3, files: 2, size_bytes: 3_000_000 } : viewOf(shared.mode)
	);
	shared.post.mockImplementation(async (_path: string, ask: { body: { mode: string } }) => {
		shared.mode = ask.body.mode;
		return { mode: ask.body.mode, job_id: null };
	});
});

afterEach(() => {
	if (mounted) unmount(mounted);
	mounted = null;
	host?.remove();
	document.body.innerHTML = '';
	vi.clearAllMocks();
});

async function show(mode: string): Promise<void> {
	shared.mode = mode;
	host = document.createElement('div');
	document.body.append(host);
	mounted = mount(ExtraCopiesBar, { target: host });
	await settle();
}

async function settle(): Promise<void> {
	for (let i = 0; i < 5; i++) {
		await tick();
		await Promise.resolve();
	}
	flushSync();
}

async function pick(label: string): Promise<void> {
	pressWithMouse(host.querySelector<HTMLElement>('.ui-select'));
	flushSync();
	const item = [...document.querySelectorAll<HTMLElement>('.ui-select-item')].find(
		(one) => one.textContent?.trim() === label
	);
	expect(item, `no row labelled ${label}`).toBeTruthy();
	pressWithMouse(item);
	await settle();
}

function dialog(): HTMLElement | null {
	return document.querySelector<HTMLElement>('[role="alertdialog"], [role="dialog"]');
}

function press(label: string): void {
	const button = [...document.querySelectorAll<HTMLButtonElement>('button')].find(
		(one) => one.textContent?.trim() === label
	);
	expect(button, `no button ${label}`).toBeTruthy();
	button?.click();
	flushSync();
}

it('asks with the count before turning it on, and saves only once confirmed', async () => {
	await show('off');
	await pick('Remove from Sift');

	expect(dialog()?.textContent).toContain('3 copies of 2 files are removed from Sift now');
	expect(shared.post).not.toHaveBeenCalled();
	press('Remove from Sift');
	await settle();
	expect(shared.post).toHaveBeenCalledWith('/reclaim/automatic', { body: { mode: 'sift' } });
});

it('asks again before moving from Remove from Sift to Delete from disk', async () => {
	await show('sift');
	await pick('Delete from disk');

	const said = dialog()?.textContent ?? '';
	expect(said).toContain('3 copies of 2 files are deleted from your disk now');
	expect(said).toContain("Deleted copies don't go to the Recycle Bin, so you can't restore them.");
	expect(shared.post).not.toHaveBeenCalled();
});

it('turns it off without asking', async () => {
	await show('disk');
	await pick('Off');

	expect(dialog()).toBeNull();
	expect(shared.post).toHaveBeenCalledWith('/reclaim/automatic', { body: { mode: 'off' } });
});
