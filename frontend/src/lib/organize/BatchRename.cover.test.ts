/* The batch rename sheet over a folder, and what it says when an answer does not come. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { ApiError } from '$lib/api/client';
import { reactiveProps, words } from '$lib/design/testing.svelte';
import type { RenamePreview } from './batch-rename';

const calls = vi.hoisted(() => ({
	folder: vi.fn(),
	preview: vi.fn(),
	apply: vi.fn(),
	undo: vi.fn(),
	toast: vi.fn((..._said: unknown[]) => 0),
	copies: vi.fn()
}));

vi.mock('$lib/organize/copies', async (importOriginal) => ({
	...(await importOriginal<Record<string, unknown>>()),
	copiesOf: calls.copies
}));
vi.mock('./batch-rename', async (importOriginal) => ({
	...(await importOriginal<Record<string, unknown>>()),
	folderFiles: calls.folder,
	previewRename: calls.preview,
	applyRename: calls.apply
}));
vi.mock('$lib/organize/organize.svelte', async (importOriginal) => ({
	...(await importOriginal<Record<string, unknown>>()),
	undo: calls.undo
}));
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: calls.toast } }));

import BatchRename from './BatchRename.svelte';

const plan = (more: Partial<RenamePreview> = {}): RenamePreview => ({
	rows: ['a1', 'a2'].map((asset_id, at) => ({
		asset_id,
		before: `wrenfield_${at}.mp4`,
		after: `marram ${at}.mp4`,
		state: 'renamed' as const,
		reason: null
	})),
	total: 2,
	renaming: 2,
	numbered: 0,
	same: 0,
	clashes: 0,
	refused: 0,
	as_task: false,
	words: { name: 'The name it has now.', n: 'Its place in this batch.' },
	...more
});

const ondone = vi.fn();
let drawn: Record<string, unknown> | null = null;
let props: { open: boolean; assetIds: string[]; folderId: string | null; ondone: () => void };

beforeEach(() => {
	vi.useFakeTimers();
	ondone.mockReset();
	calls.folder.mockReset().mockResolvedValue(['a1', 'a2']);
	calls.preview.mockReset().mockResolvedValue(plan());
	calls.copies.mockReset().mockResolvedValue([]);
	calls.apply
		.mockReset()
		.mockResolvedValue({ renamed: 2, skipped: 0, receipt_id: 'r1', job_id: null, reason: null });
	calls.undo.mockReset().mockResolvedValue({ undone: true, put_back: 2, of: 2, said: null });
	calls.toast.mockClear();
});

afterEach(() => {
	if (drawn) unmount(drawn, { outro: false });
	drawn = null;
	vi.useRealTimers();
	document.body.innerHTML = '';
});

async function pass(ms: number): Promise<void> {
	await vi.advanceTimersByTimeAsync(ms);
	flushSync();
}

async function show(folderId: string | null = null): Promise<void> {
	props = reactiveProps({ open: true, assetIds: ['a1', 'a2'], folderId, ondone });
	drawn = mount(BatchRename, { target: document.body, props }) as Record<string, unknown>;
	flushSync();
	await pass(300);
}

const box = () => document.querySelector<HTMLInputElement>('#batch-rename input')!;
const act = () => document.querySelector<HTMLButtonElement>('button[type="submit"]')!;
const said = () => document.querySelector('[role="dialog"]')?.textContent ?? '';

async function type(template: string): Promise<void> {
	box().value = template;
	box().dispatchEvent(new Event('input', { bubbles: true }));
	flushSync();
	await pass(300);
}

async function submit(): Promise<void> {
	document
		.querySelector('#batch-rename')!
		.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }));
	await pass(0);
}

describe('over a folder', () => {
	it('plans the files the folder shows, in their order', async () => {
		calls.folder.mockResolvedValue(['b2', 'b1', 'b3']);
		await show('f1');
		expect(calls.folder).toHaveBeenCalledExactlyOnceWith('f1');
		expect(calls.preview).toHaveBeenCalledExactlyOnceWith(
			['b2', 'b1', 'b3'],
			'{name} {n}',
			'number',
			null
		);
		expect(document.querySelector('[role="dialog"] .title')?.textContent).toBe('Rename 3 files');
	});

	it.each([
		["in the server's words", new ApiError(403, 'refused', 'The drive is asleep.'), 'The drive is'],
		[
			'in its own where the server gave none',
			new Error('x'),
			"Sift couldn't load the folder's files."
		]
	])('says so when the files cannot be read, %s, and plans nothing', async (_, failure, words) => {
		calls.folder.mockRejectedValue(failure);
		await show('f1');
		expect(said()).toContain(words);
		expect(calls.preview).not.toHaveBeenCalled();
		expect(act().disabled).toBe(true);
	});

	it('says nothing of a folder that failed after the sheet was opened again', async () => {
		let fail: (failure: Error) => void = () => {};
		calls.folder.mockReturnValueOnce(new Promise((_, reject) => (fail = reject)));
		await show('f1');
		props.open = false;
		flushSync();
		props.open = true;
		flushSync();
		await pass(300);
		fail(new Error('late'));
		await pass(0);
		expect(said()).not.toContain("couldn't be read");
		expect(act().disabled).toBe(false);
	});
});

describe('the words in the box', () => {
	it('must be something: an empty box is said, asks nothing and renames nothing', async () => {
		await show();
		calls.preview.mockClear();
		await type('   ');
		expect(said()).toContain('Enter at least one word in the box.');
		expect(calls.preview).not.toHaveBeenCalled();
		expect(act().disabled).toBe(true);
		await submit();
		expect(calls.apply).not.toHaveBeenCalled();

		await type('marram {n}');
		expect(calls.preview).toHaveBeenCalledExactlyOnceWith(
			['a1', 'a2'],
			'marram {n}',
			'number',
			null
		);
		expect(said()).not.toContain('Enter at least one word');
		expect(act().disabled).toBe(false);
	});

	it('say why where the server cannot make names of them', async () => {
		await show();
		calls.preview.mockRejectedValueOnce(new ApiError(422, 'refused', 'There is no word {when}.'));
		await type('{when}');
		expect(said()).toContain('There is no word {when}.');
		expect(act().disabled).toBe(true);

		calls.preview.mockRejectedValueOnce(new Error('no answer'));
		await type('{n}');
		expect(said()).toContain("Sift couldn't create the new names.");
	});

	it('are answered by the last question asked, whichever answer lands last', async () => {
		await show();
		const answers: ((failure: Error) => void)[] = [];
		calls.preview.mockImplementationOnce(
			() => new Promise((_, reject) => void answers.push(reject))
		);
		await type('old');
		await type('new');
		answers[0](new Error('late'));
		await pass(0);
		expect(said()).not.toContain("couldn't work out");
		expect(act().disabled).toBe(false);
	});
});

describe('a long batch', () => {
	it('says how many are shown, and that it is done as a task', async () => {
		calls.preview.mockResolvedValue(plan({ total: 1200, renaming: 1200, as_task: true }));
		await show();
		const more = [...document.querySelectorAll('.more')].map((one) => words(one));
		expect(more).toEqual([
			`The first 2 of ${(1200).toLocaleString()} files are shown. The rest use the same template.`,
			'Sift renames these files in the background, so you can keep working. You can follow the task in Activity.'
		]);
	});
});

describe('a rename that does not land', () => {
	it('keeps the sheet up, says why, and tells nobody the names changed', async () => {
		calls.apply.mockRejectedValue(new Error('no answer'));
		await show();
		await submit();
		expect(props.open).toBe(true);
		expect(said()).toContain("Sift couldn't rename the files.");
		expect(box().disabled).toBe(false);
		expect(ondone).not.toHaveBeenCalled();
		expect(calls.toast).not.toHaveBeenCalled();
	});

	it('is said when its Undo is refused, and the names are left as they are', async () => {
		await show();
		await submit();
		expect(ondone).toHaveBeenCalledOnce();
		const { action } = calls.toast.mock.calls[0][1] as { action: { run: () => void } };
		calls.undo.mockRejectedValue(new Error('no answer'));
		action.run();
		await pass(0);
		expect(calls.undo).toHaveBeenCalledExactlyOnceWith('r1');
		expect(calls.toast).toHaveBeenLastCalledWith("Sift couldn't undo that change", {
			tone: 'error',
			failure: expect.anything()
		});
		expect(ondone).toHaveBeenCalledOnce();
	});
});
