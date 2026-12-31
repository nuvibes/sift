/* The record of folders added without asking when there is none, when it cannot be read, and an
 * Undo that had nothing to do or did not land. */
import { afterEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import { words } from '$lib/design/testing.svelte';
import FiledPanel from './FiledPanel.svelte';

const mocks = vi.hoisted(() => ({
	filed: vi.fn(),
	takeBack: vi.fn(),
	decided: vi.fn(),
	show: vi.fn()
}));

vi.mock('$lib/search/suggestions.svelte', () => ({
	filedWithoutAsking: mocks.filed,
	takeBackFolder: mocks.takeBack
}));
vi.mock('$lib/organize/organize.svelte', () => ({ decided: mocks.decided }));
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: mocks.show } }));

const ROW = {
	person_id: 'p1',
	person: 'Bryn Calloway',
	folder_id: 'f1',
	folder: 'beach',
	path: 'pictures/beach',
	files: 3,
	person_files: 3,
	art: null,
	cover_asset_id: null,
	cover_upload_id: null
};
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

async function draw() {
	drawn = mount(FiledPanel, { target: document.body }) as Record<string, unknown>;
	await settle();
}

const undo = () =>
	[...document.querySelectorAll<HTMLButtonElement>('button')].find((one) => words(one) === 'Undo')!;

describe('with no rows', () => {
	it('says what would be listed, and is not a fault', async () => {
		mocks.filed.mockResolvedValue([]);
		await draw();

		expect(document.body.textContent).toContain('No folders added automatically');
		expect(document.querySelector('[role="alert"]')).toBeNull();
	});

	it('says the record could not be read rather than that there is none', async () => {
		mocks.filed.mockRejectedValue(new Error('no'));
		await draw();

		expect(document.querySelector('[role="alert"]')?.textContent).toContain(
			"Sift couldn't load folders added without asking. Reload the page to try again."
		);
		expect(document.body.textContent).not.toContain('No folders added automatically');
	});
});

describe('Undo on a folder', () => {
	it('says when nothing was left to undo, and the row goes with the next read', async () => {
		mocks.filed.mockResolvedValueOnce([ROW]).mockResolvedValue([]);
		mocks.takeBack.mockResolvedValue({ files: 0, decision_id: null });
		await draw();

		undo().click();
		await settle();

		expect(mocks.takeBack.mock.calls).toEqual([['f1', 'p1']]);
		expect(mocks.show.mock.calls).toEqual([['There was nothing left to undo']]);
		expect(mocks.decided).not.toHaveBeenCalled();
		expect(document.querySelector('.path')).toBeNull();
	});

	it('that did not land says so, and the row can be pressed again', async () => {
		mocks.filed.mockResolvedValue([ROW]);
		mocks.takeBack.mockRejectedValue(new Error('no'));
		await draw();

		undo().click();
		await settle();

		expect(mocks.show.mock.calls).toEqual([
			["Sift couldn't undo adding that folder", { tone: 'error', failure: expect.anything() }]
		]);
		expect(mocks.decided).not.toHaveBeenCalled();
		undo().click();
		expect(mocks.takeBack).toHaveBeenCalledTimes(2);
	});
});
