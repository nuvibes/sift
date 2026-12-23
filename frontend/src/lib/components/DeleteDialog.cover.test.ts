/* The question about files that change while it is on screen. */
import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import { libraryChanges } from '$lib/library/changes.svelte';
import DeleteDialog from './DeleteDialog.svelte';

const mocks = vi.hoisted(() => ({ post: vi.fn() }));

vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { post: mocks.post }
}));

const WHY = 'That picture is inside a ZIP file.';
const onconfirm = vi.fn();
let drawn: Record<string, unknown> | null = null;

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	document.body.innerHTML = '';
	vi.resetAllMocks();
});

async function settle() {
	for (let turn = 0; turn < 8; turn += 1) await tick();
	flushSync();
}

/** The dialog about one file outside a ZIP, with Delete from disk chosen. */
async function draw() {
	mocks.post.mockResolvedValueOnce({ inside_archives: 0, why: null });
	drawn = mount(DeleteDialog, {
		target: document.body,
		props: { open: true, count: 1, canDeleteFromDisk: true, ids: ['a1'], onconfirm }
	}) as Record<string, unknown>;
	await settle();
	disk()!.click();
	await settle();
	expect(disk()!.getAttribute('aria-checked')).toBe('true');
}

const disk = () =>
	[...document.querySelectorAll<HTMLElement>('[role="radio"]')].find((card) =>
		card.textContent?.includes('Delete from disk')
	);

async function ring() {
	libraryChanges.changed();
	await settle();
}

it('gives the disk choice up once the file is found to be inside a ZIP, and deletes nothing', async () => {
	await draw();
	mocks.post.mockResolvedValueOnce({ inside_archives: 1, why: WHY });

	await ring();

	expect(mocks.post).toHaveBeenCalledTimes(2);
	expect(mocks.post).toHaveBeenLastCalledWith('/assets/delete/check', {
		body: { asset_ids: ['a1'] }
	});
	expect(disk()).toBeUndefined();
	expect(document.body.textContent).toContain(WHY);
	document.querySelector<HTMLButtonElement>('[role="alertdialog"] .confirm')!.click();
	expect(onconfirm.mock.calls).toEqual([['sift']]);
});

it('keeps the choice made where nothing changed for the file, or the server could not say', async () => {
	await draw();

	mocks.post.mockResolvedValueOnce({ inside_archives: 0, why: null });
	await ring();
	expect(disk()!.getAttribute('aria-checked')).toBe('true');

	mocks.post.mockRejectedValueOnce(new Error('no'));
	await ring();
	expect(mocks.post).toHaveBeenCalledTimes(3);
	expect(disk()!.getAttribute('aria-checked')).toBe('true');
});
