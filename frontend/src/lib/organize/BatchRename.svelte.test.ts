/* The batch rename sheet: it shows the server's plan before anything moves, asks again when the
 * words or the clash rule change, and renames only on the press, with one Undo for the batch. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { applyStyles, removeStyles } from '$lib/design/testing-styles';
import batchRenameSource from './BatchRename.svelte?raw';
import { flushSync, mount } from 'svelte';
import { reactiveProps } from '$lib/design/testing.svelte';
import BatchRename from './BatchRename.svelte';
import type { RenamePreview } from './batch-rename';
import { wordsOf } from '$lib/components/common/toast-pieces';
import { words } from '$lib/design/testing.svelte';

const calls = vi.hoisted(() => ({
	preview: vi.fn(),
	apply: vi.fn(),
	undo: vi.fn(),
	toast: vi.fn(),
	copies: vi.fn()
}));

vi.mock('$lib/organize/copies', async (importOriginal) => ({
	...(await importOriginal<Record<string, unknown>>()),
	copiesOf: calls.copies
}));

vi.mock('./batch-rename', async (importOriginal) => ({
	...(await importOriginal<Record<string, unknown>>()),
	previewRename: calls.preview,
	applyRename: calls.apply
}));

vi.mock('$lib/organize/organize.svelte', async (importOriginal) => ({
	...(await importOriginal<Record<string, unknown>>()),
	undo: calls.undo
}));

vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: calls.toast } }));

/* The clash chooser is a listbox that needs a layout jsdom does not have; replaced by something
   that hands a value back the way choosing one does. */
const picker = vi.hoisted(() => ({
	props: null as { value: string; onValueChange?: (value: string) => void } | null
}));

vi.mock('$lib/components/common', async (importOriginal) => ({
	...(await importOriginal<Record<string, unknown>>()),
	Select: (_anchor: unknown, props: { value: string }) => {
		picker.props = props as typeof picker.props;
	}
}));

function answer(over: Partial<RenamePreview> = {}): RenamePreview {
	return {
		rows: [
			{ asset_id: 'a1', before: 'one.mp4', after: 'Trip 1.mp4', state: 'renamed', reason: null },
			{ asset_id: 'a2', before: 'two.mp4', after: 'Trip-1.mp4', state: 'numbered', reason: null }
		],
		total: 2,
		renaming: 2,
		numbered: 1,
		same: 0,
		clashes: 1,
		refused: 0,
		as_task: false,
		words: { name: 'The name it has now.', n: 'Its place in this batch.' },
		...over
	};
}

let host: HTMLElement;

beforeEach(() => {
	vi.useFakeTimers();
	calls.preview.mockReset().mockResolvedValue(answer());
	calls.copies.mockReset().mockResolvedValue([]);
	calls.apply
		.mockReset()
		.mockResolvedValue({ renamed: 2, skipped: 0, receipt_id: 'r1', job_id: null, reason: null });
	calls.undo.mockReset().mockResolvedValue({ undone: true, put_back: 2, of: 2, said: null });
	calls.toast.mockReset();
});

afterEach(() => {
	vi.useRealTimers();
	host?.remove();
	document.body.innerHTML = '';
});

async function render(assetIds: string[] = ['a1', 'a2']) {
	host = document.createElement('div');
	document.body.append(host);
	const props = reactiveProps({ open: true, assetIds });
	mount(BatchRename, { target: host, props });
	flushSync();
	await vi.advanceTimersByTimeAsync(300);
	flushSync();
	return props;
}

describe('the plan, before anything moves', () => {
	it('asks the server for every name and draws its answer, clashes marked', async () => {
		await render();

		expect(calls.preview).toHaveBeenCalledWith(['a1', 'a2'], '{name} {n}', 'number', null);
		const rows = [...document.querySelectorAll('.plan .row')].map((row) => row.textContent);
		expect(rows[0]).toContain('Trip 1.mp4');
		expect(rows[1]).toContain('Name exists, number added');
		expect(document.querySelector('.summary')?.textContent).toContain(
			'One name already exists, so Sift adds the next number to it'
		);
		expect(calls.apply).not.toHaveBeenCalled();
	});

	it('asks again when the clash rule changes', async () => {
		await render();

		picker.props!.onValueChange?.('skip');
		flushSync();
		await vi.advanceTimersByTimeAsync(300);

		expect(calls.preview).toHaveBeenLastCalledWith(['a1', 'a2'], '{name} {n}', 'skip', null);
	});

	it('offers the words the server fills, as chips that put one in the box', async () => {
		await render();

		const chip = [...document.querySelectorAll('.words button')].find(
			(button) => button.textContent?.trim() === '{n}'
		) as HTMLButtonElement;
		chip.click();
		flushSync();

		expect((document.querySelector('.sheet input') as HTMLInputElement).value).toContain('{n}');
	});
});

describe('the words follow the count', () => {
	/* One file is named, never "Each file gets a name" and "New names". */
	it('speaks of one file and one name when it renames one', async () => {
		calls.preview.mockResolvedValue(answer({ rows: answer().rows.slice(0, 1), total: 1 }));
		await render(['a1']);
		const sheet = document.querySelector('.sheet') as HTMLElement;
		expect(sheet.querySelector('.title')?.textContent).toBe('Rename "one.mp4"');
		expect(sheet.textContent).toContain('gets a new name from the template below.');
		expect(sheet.textContent).not.toContain('Each file');
		expect(sheet.querySelector('label')?.textContent?.trim()).toBe('New name');
	});

	it('says one file until its name is read, and never "this file"', async () => {
		calls.preview.mockReturnValue(new Promise(() => {}));
		await render(['a1']);
		const sheet = document.querySelector('.sheet') as HTMLElement;
		expect(sheet.querySelector('.title')?.textContent).toBe('Rename 1 file');
		expect(sheet.textContent).toContain('gets a new name from the template below.');
		expect(sheet.textContent).not.toMatch(/this file/i);
	});

	/* One file starting from "{name} {n}" would be offered "clip 1.mp4" for a rename. */
	it('starts one file from its own name and offers no place in a batch', async () => {
		calls.preview.mockResolvedValue(answer({ rows: answer().rows.slice(0, 1), total: 1 }));
		await render(['a1']);
		expect(calls.preview).toHaveBeenCalledWith(['a1'], '{name}', 'number', null);
		expect((document.querySelector('.sheet input') as HTMLInputElement).value).toBe('{name}');
		const chips = [...document.querySelectorAll('.words button')].map((one) =>
			one.textContent?.trim()
		);
		expect(chips).toEqual(['{name}']);
	});

	it('speaks of each file and their names when it renames several', async () => {
		await render();
		const sheet = document.querySelector('.sheet') as HTMLElement;
		expect(sheet.textContent).toContain('Each file gets a new name from the template below.');
		expect(sheet.querySelector('label')?.textContent?.trim()).toBe('New names');
	});

	/* "Press a word..." must not sit against the first chip with no gap. */
	it('stands the words off the help above them by the field gap', async () => {
		await render();
		const words = document.querySelector('.words') as HTMLElement;
		applyStyles(batchRenameSource, words);
		expect(getComputedStyle(words).getPropertyValue('margin-block-start')).toBe('var(--space-2)');
		removeStyles();
	});
});

describe('the press', () => {
	it('renames the batch once, and its toast carries the one Undo for all of it', async () => {
		await render();

		(document.querySelector('button[type="submit"]') as HTMLButtonElement).click();
		await vi.advanceTimersByTimeAsync(0);

		expect(calls.apply).toHaveBeenCalledTimes(1);
		const [message, options] = calls.toast.mock.calls[0];
		expect(wordsOf(message)).toBe('Renamed 2 files');
		options.action.run();
		await vi.advanceTimersByTimeAsync(0);
		expect(calls.undo).toHaveBeenCalledWith('r1');
		expect(calls.toast.mock.calls.at(-1)?.[0]).toBe('Restored every name');
	});

	it('says how many names went back when some files had been renamed again since', async () => {
		const said = 'Put back 1 of 2 names. The others keep the names they have now.';
		calls.undo.mockResolvedValue({ undone: true, put_back: 1, of: 2, said });
		await render();

		(document.querySelector('button[type="submit"]') as HTMLButtonElement).click();
		await vi.advanceTimersByTimeAsync(0);
		calls.toast.mock.calls[0][1].action.run();
		await vi.advanceTimersByTimeAsync(0);

		expect(calls.toast.mock.calls.at(-1)?.[0]).toBe(said);
	});
});

/* One file stored in more than one folder: the question Move and Compress ask, before any plan. */
describe('which copy', () => {
	const COPIES = [
		{ location_id: 'l1', path: 'C:\\Media\\one.mp4', reason: null },
		{ location_id: 'l2', path: 'C:\\Media\\Kept\\one.mp4', reason: null }
	];
	const one = () => answer({ rows: answer().rows.slice(0, 1), total: 1, renaming: 1, numbered: 0 });
	const group = () => document.querySelector('[role="radiogroup"]');

	beforeEach(() => {
		calls.preview.mockResolvedValue(one());
		calls.copies.mockResolvedValue(COPIES);
	});

	it('asks which copy to rename, and plans and renames the one chosen', async () => {
		await render(['a1']);
		expect(calls.copies).toHaveBeenCalledWith('a1');
		expect(group()?.getAttribute('aria-label')).toBe('Which copy to rename');
		expect(calls.preview).toHaveBeenLastCalledWith(['a1'], '{name}', 'number', 'l1');

		(group()!.querySelectorAll('[role="radio"]')[1] as HTMLElement).click();
		flushSync();
		await vi.advanceTimersByTimeAsync(300);
		flushSync();
		expect(calls.preview).toHaveBeenLastCalledWith(['a1'], '{name}', 'number', 'l2');

		(document.querySelector('button[type="submit"]') as HTMLButtonElement).click();
		await vi.advanceTimersByTimeAsync(0);
		expect(calls.apply).toHaveBeenCalledWith(['a1'], '{name}', 'number', 'l2');
	});

	it('asks nothing for a file stored once, or for several files', async () => {
		calls.copies.mockResolvedValue(COPIES.slice(0, 1));
		await render(['a1']);
		expect(group()).toBeNull();
		expect(calls.preview).toHaveBeenLastCalledWith(['a1'], '{name}', 'number', null);
		document.body.innerHTML = '';
		calls.copies.mockClear();
		await render();
		expect(group()).toBeNull();
		expect(calls.copies).not.toHaveBeenCalled();
	});

	it('takes the only copy that can be renamed without asking', async () => {
		calls.copies.mockResolvedValue([{ ...COPIES[0], reason: 'Read-only.' }, COPIES[1]]);
		await render(['a1']);
		expect(group()).toBeNull();
		expect(calls.preview).toHaveBeenLastCalledWith(['a1'], '{name}', 'number', 'l2');
	});

	it('names a copy even when none can be renamed, so the plan says the real reason', async () => {
		calls.copies.mockResolvedValue(COPIES.map((copy) => ({ ...copy, reason: 'Read-only.' })));
		await render(['a1']);
		expect(group()).toBeNull();
		expect(calls.preview).toHaveBeenLastCalledWith(['a1'], '{name}', 'number', 'l1');
	});

	it('says so when the copies could not be read, and plans nothing', async () => {
		calls.copies.mockRejectedValue(new Error('gone'));
		await render(['a1']);
		expect(words(document.querySelector('.sheet'))).toContain(
			"Sift couldn't tell which folders the file is in."
		);
		expect(calls.preview).not.toHaveBeenCalled();
	});
});

describe('what is said after', () => {
	const WHY = 'This file is in more than one folder.';
	const done = (over: object) => ({
		renamed: 1,
		skipped: 0,
		receipt_id: 'r1',
		job_id: null,
		reason: null,
		first: { asset_id: 'a1', name: 'Trip 1.mp4' },
		kept: [],
		kept_because: null,
		...over
	});
	const kept = (...names: string[]) =>
		names.map((name) => ({ asset_id: name, name: `${name}.mp4`, reason: WHY }));

	async function said(over: object, ids?: string[]): Promise<string> {
		calls.apply.mockResolvedValue(done(over));
		await render(ids);
		(document.querySelector('button[type="submit"]') as HTMLButtonElement).click();
		await vi.advanceTimersByTimeAsync(0);
		return wordsOf(calls.toast.mock.calls[0][0]);
	}

	it('names the one file renamed, old name and new', async () => {
		expect(await said({})).toBe('Renamed one.mp4 to Trip 1.mp4');
		expect(calls.toast.mock.calls[0][0].at(-1)).toMatchObject({ kind: 'asset', id: 'a1' });
	});

	it('names the one file whose name its Undo put back', async () => {
		await said({});
		calls.toast.mock.calls[0][1].action.run();
		await vi.advanceTimersByTimeAsync(0);
		expect(calls.toast.mock.calls.at(-1)?.[0]).toBe('Restored the name one.mp4');
	});

	it('names the file a batch left alone, and why', async () => {
		expect(await said({ renamed: 2, kept: kept('x') })).toBe(
			`Renamed 2 files. x.mp4 kept its name. ${WHY}`
		);
	});

	it('names the first of several and opens the rest, with the one sentence for them all', async () => {
		expect(
			await said({ renamed: 2, kept: kept('x', 'y', 'z'), kept_because: 'Each one is twice.' })
		).toBe('Renamed 2 files. x.mp4 and 2 more kept their names. Each one is twice.');
		const fold = calls.toast.mock.calls[0][0].find((one: { rest?: unknown }) => one.rest);
		expect(wordsOf(fold.rest)).toBe(', y.mp4 and z.mp4');
	});

	it('sends somebody to each file where the reasons differ', async () => {
		expect(await said({ renamed: 2, kept: kept('x', 'y') })).toBe(
			'Renamed 2 files. x.mp4 and y.mp4 kept their names. Rename one of them separately to see why.'
		);
	});

	it('says which files a task will leave alone, before it runs', async () => {
		expect(await said({ renamed: 0, first: null, job_id: 'j1', kept: kept('x') })).toBe(
			`Renaming 2 files in the background. Follow it in Activity. x.mp4 kept its name. ${WHY}`
		);
	});

	it('names the one file a task renames', async () => {
		calls.preview.mockResolvedValue(answer({ rows: answer().rows.slice(0, 1), renaming: 1 }));
		expect(await said({ renamed: 0, first: null, job_id: 'j1' })).toBe(
			'Renaming one.mp4 in the background. Follow it in Activity'
		);
	});

	it('says which file kept its name when none could be renamed', async () => {
		expect(await said({ renamed: 0, first: null, kept: kept('x') })).toBe(
			`x.mp4 kept its name. ${WHY}`
		);
		expect(calls.toast.mock.calls[0][1]).toEqual({ tone: 'error' });
	});
});
