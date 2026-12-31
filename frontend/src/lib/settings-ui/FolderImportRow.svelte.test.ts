/* The folder of people is imported as a task: the press hands Sift the folder and answers
 * immediately, and the row follows the task to its report. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';

const calls = vi.hoisted(() => ({
	post: vi.fn(),
	get: vi.fn()
}));

vi.mock('$lib/api/client', async (actual) => ({
	...(await actual<typeof import('$lib/api/client')>()),
	api: { post: calls.post, get: calls.get }
}));

import FolderImportRow from './FolderImportRow.svelte';
import { ApiError } from '$lib/api/client';
import { endedWith, folderImport } from '$lib/people/folder-import.svelte';
import { NO_FOLDERS_YET, PICK_A_FOLDER } from '$lib/library/picker.svelte';

let drawn: Record<string, unknown> | null = null;
let rows: Record<string, unknown>[] = [];

beforeEach(() => {
	vi.useFakeTimers();
	rows = [];
	calls.post.mockImplementation(async (path: string) =>
		path.startsWith('/faces/references/folder') ? { job_id: 'j1' } : {}
	);
	calls.get.mockImplementation(async (path: string) => {
		if (path === '/jobs') return { jobs: rows, total: rows.length };
		if (path === '/library/browse') {
			return { path: null, entries: [], breadcrumb: [], file_count: 0, nothing_granted: true };
		}
		return { grants: [] };
	});
});

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	folderImport.couldNotStart('');
	folderImport.outcome = null;
	document.body.innerHTML = '';
	delete (window as { sift?: unknown }).sift;
	calls.post.mockReset();
	calls.get.mockReset();
	vi.useRealTimers();
});

function draw(): HTMLElement {
	const host = document.createElement('div');
	document.body.append(host);
	drawn = mount(FolderImportRow, {
		target: host,
		props: {
			id: 'faces.folder-import',
			label: 'Create facial fingerprints from a folder',
			help: 'Choose a folder that holds one subfolder of photos for each person.',
			action: 'Import folder',
			busy: 'Importing\u2026'
		}
	}) as Record<string, unknown>;
	flushSync();
	return host;
}

function pressOf(host: HTMLElement): HTMLButtonElement {
	const button = host.querySelector<HTMLButtonElement>(
		'[id="faces.folder-import"] .control button'
	);
	if (!button) throw new Error('no press on the row');
	return button;
}

/** In the app: the row's press opens the one folder sheet, and its Explorer press the dialog. */
async function chooseInTheApp(host: HTMLElement): Promise<void> {
	pressOf(host).click();
	await settle();
	const explorer = [...document.querySelectorAll('button')].find((one) =>
		one.textContent?.includes('Choose in Explorer')
	);
	if (!explorer) throw new Error('no Explorer press in the sheet');
	explorer.click();
	await settle();
}

/** Every status line in the open sheet, from the top. */
function sheetSays(): (string | undefined)[] {
	return [...document.body.querySelectorAll('form.folder-sheet [role="status"]')].map((one) =>
		one.textContent?.trim()
	);
}

async function settle(): Promise<void> {
	for (let turn = 0; turn < 6; turn += 1) await tick();
	flushSync();
}

function row(state: string, extra: Record<string, unknown> = {}): Record<string, unknown> {
	return {
		id: 'j1',
		type: 'face_folder_import',
		state,
		progress: 0,
		note: null,
		error: null,
		...extra
	};
}

it('sends only the path the desktop dialog chose and follows the task it answers with', async () => {
	(window as { sift?: unknown }).sift = { chooseFolder: vi.fn().mockResolvedValue('D:\\Gallery') };
	const host = draw();

	await chooseInTheApp(host);

	expect(calls.post).toHaveBeenCalledWith('/library/grants', { body: { path: 'D:\\Gallery' } });
	expect(calls.post).toHaveBeenCalledWith('/faces/references/folder/path', {
		body: { path: 'D:\\Gallery' }
	});
	expect(folderImport.jobId).toBe('j1');
	expect(pressOf(host).textContent).toContain('Cancel import');

	rows = [row('running', { progress: 0.25, note: 'Importing 3 of 12 people\u2026' })];
	await vi.advanceTimersByTimeAsync(2100);
	await settle();

	const status = host.querySelector('[id="faces.folder-import"] p.status')?.textContent;
	expect(status).toBe('Importing 3 of 12 people\u2026');
	expect(host.querySelector('[role="progressbar"]')).not.toBeNull();
});

it("says the task's report on the row when it ends", async () => {
	(window as { sift?: unknown }).sift = { chooseFolder: vi.fn().mockResolvedValue('D:\\Gallery') };
	const host = draw();
	await chooseInTheApp(host);

	rows = [row('done', { progress: 1, note: 'Kept 12 faces from 3 people.' })];
	await vi.advanceTimersByTimeAsync(2100);
	await settle();

	expect(folderImport.running).toBe(false);
	expect(host.textContent).toContain('Kept 12 faces from 3 people.');
	expect(pressOf(host).textContent).toContain('Import folder');
});

it('lists the files under each count of the report, a first five and more by a press', async () => {
	(window as { sift?: unknown }).sift = { chooseFolder: vi.fn().mockResolvedValue('D:\\Gallery') };
	const host = draw();
	await chooseInTheApp(host);
	const said = 'Kept 0 faces from 2 people. 9 photos left out: 2 with no face in it, 7 too small.';
	const left = {
		left_out: [
			{
				reason: 'no_face',
				words: 'with no face in it',
				files: ['Bryn Calloway/a.jpg', 'Elina Sorrel/b.jpg']
			},
			{
				reason: 'too_small',
				words: 'too small',
				files: Array.from({ length: 7 }, (_, at) => `Bryn Calloway/${at}.jpg`)
			}
		]
	};
	const reads = calls.get.getMockImplementation();
	calls.get.mockImplementation(async (path: string, ...rest: unknown[]) =>
		path === '/faces/references/folder/j1/left-out' ? left : reads?.(path, ...rest)
	);

	rows = [row('done', { progress: 1, note: said })];
	await vi.advanceTimersByTimeAsync(2100);
	await settle();

	const reasons = [...host.querySelectorAll('[id="faces.folder-import"] .files')];
	expect(reasons.map((one) => one.querySelector('.summary')?.textContent?.trim())).toEqual([
		'2 with no face in it',
		'7 too small'
	]);
	for (const reason of reasons) {
		const [count, ...words] = (reason.querySelector('.summary')?.textContent ?? '')
			.trim()
			.split(' ');
		expect(said).toContain(`${count} ${words.join(' ')}`);
		expect(reason.querySelectorAll('li')).toHaveLength(Math.min(5, Number(count)));
	}
	const more = reasons[1].querySelector('button') as HTMLButtonElement;
	expect(more.textContent?.trim()).toBe('Show 2 more');
	more.click();
	await settle();
	expect(reasons[1].querySelectorAll('li')).toHaveLength(7);
	expect(reasons[0].querySelectorAll('li')).toHaveLength(2);
});

it('opens a count of folders as it opens a count of files, and calls neither the other', async () => {
	(window as { sift?: unknown }).sift = { chooseFolder: vi.fn().mockResolvedValue('D:\\Gallery') };
	const host = draw();
	await chooseInTheApp(host);
	const words = 'folders with no usable photos';
	const files = Array.from({ length: 6 }, (_, at) => `Folder ${at}`);
	const reads = calls.get.getMockImplementation();
	calls.get.mockImplementation(async (path: string, ...rest: unknown[]) =>
		path.endsWith('/left-out')
			? { left_out: [{ reason: 'none_usable', words, files }] }
			: reads?.(path, ...rest)
	);

	rows = [row('done', { progress: 1, note: `No new faces were kept. 6 ${words}.` })];
	await vi.advanceTimersByTimeAsync(2100);
	await settle();

	const fold = host.querySelector('[id="faces.folder-import"] .files')!;
	expect(fold.querySelector('.summary')?.textContent).toBe(`6 ${words}`);
	expect(fold.querySelectorAll('li')).toHaveLength(5);
	expect(fold.querySelector('.show-more')?.textContent?.replace(/\s+/g, ' ').trim()).toBe(
		'Show 1 more 5 of 6'
	);
});

it('draws no fold when the files cannot be read', async () => {
	(window as { sift?: unknown }).sift = { chooseFolder: vi.fn().mockResolvedValue('D:\\Gallery') };
	const host = draw();
	await chooseInTheApp(host);
	const reads = calls.get.getMockImplementation();
	calls.get.mockImplementation(async (path: string, ...rest: unknown[]) => {
		if (path.endsWith('/left-out')) throw new Error('offline');
		return reads?.(path, ...rest);
	});

	rows = [
		row('done', { progress: 1, note: 'Kept 0 faces from 1 person. 1 photo left out: 1 too small.' })
	];
	await vi.advanceTimersByTimeAsync(2100);
	await settle();

	expect(host.textContent).toContain('1 photo left out');
	expect(host.querySelector('[id="faces.folder-import"] details')).toBeNull();
});

it("wears the import's upload glyph on the press that sends a folder from this device", async () => {
	const host = draw();
	pressOf(host).click();
	await settle();

	const buttons = [...document.querySelectorAll('button')];
	const glyphOf = (words: string) =>
		buttons.find((one) => one.textContent?.includes(words))?.querySelector('.icon')?.textContent;
	expect(glyphOf('Import from this device')).toBeTruthy();
	expect(glyphOf('Import from this device')).toBe(glyphOf('Import this folder'));
});

it('cancels the task from the row, and says what a cancel keeps', async () => {
	(window as { sift?: unknown }).sift = { chooseFolder: vi.fn().mockResolvedValue('D:\\Gallery') };
	const host = draw();
	await chooseInTheApp(host);
	expect(host.textContent).toContain('If you cancel it, Sift keeps the faces it already imported.');

	pressOf(host).click();
	await settle();
	expect(calls.post).toHaveBeenCalledWith('/jobs/j1/cancel');

	rows = [row('canceled')];
	await vi.advanceTimersByTimeAsync(2100);
	await settle();
	expect(host.textContent).toContain('Import canceled. Sift keeps the faces it already imported.');
});

it("shows a refused folder in the server's words and follows nothing", async () => {
	(window as { sift?: unknown }).sift = {
		chooseFolder: vi.fn().mockResolvedValue('D:\\Elsewhere')
	};
	calls.post.mockImplementation(async (path: string) => {
		if (path === '/faces/references/folder/path') {
			throw new ApiError(400, 'refused', "Sift doesn't have access to that folder.");
		}
		return {};
	});
	const host = draw();

	await chooseInTheApp(host);

	expect(folderImport.jobId).toBeNull();
	expect(host.textContent).toContain("Sift doesn't have access to that folder.");
});

it('opens the folders Sift has in a browser, with a way to send a folder from this device', async () => {
	const host = draw();

	pressOf(host).click();
	await settle();

	expect(calls.post).not.toHaveBeenCalled();
	expect(document.body.textContent).toContain('Folders already in Sift');
	expect(document.body.querySelector('input[webkitdirectory]')).not.toBeNull();
	expect(document.body.textContent).toContain(
		'This takes longer, because Sift uploads every photo first'
	);
});

it('sends a folder from this device as its files alone, each with its path under the folder', async () => {
	const host = draw();
	pressOf(host).click();
	await settle();
	const input = document.body.querySelector<HTMLInputElement>('input[webkitdirectory]')!;
	const file = new File(['x'], 'one.jpg', { type: 'image/jpeg' });
	Object.defineProperty(file, 'webkitRelativePath', { value: 'Gallery/Wren Halloway/one.jpg' });
	Object.defineProperty(input, 'files', { value: [file], configurable: true });

	input.dispatchEvent(new Event('change', { bubbles: true }));
	await settle();

	const [path, { body }] = calls.post.mock.calls.at(-1) as [string, { body: FormData }];
	expect(path).toBe('/faces/references/folder');
	expect([...body.keys()]).toEqual(['files']);
	expect((body.get('files') as File).name).toBe('Gallery/Wren Halloway/one.jpg');
	expect(folderImport.jobId).toBe('j1');
});

it('says a failed task in its own words and a cap in the words the server chose', () => {
	expect(endedWith({ state: 'failed', note: null, error: 'Import it in smaller parts.' })).toBe(
		'Import it in smaller parts.'
	);
	expect(endedWith({ state: 'done', note: 'Kept 1 face from 1 person.', error: null })).toBe(
		'Kept 1 face from 1 person.'
	);
});

/** The folder sheet's form, opened from the row in a browser. */
async function openTheSheet(host: HTMLElement): Promise<HTMLFormElement> {
	pressOf(host).click();
	await settle();
	const form = document.body.querySelector<HTMLFormElement>('form.folder-sheet');
	if (!form) throw new Error('the folder sheet did not open');
	return form;
}

it('keeps Import this folder grey on the list of folders Sift has, and says what it waits for', async () => {
	calls.get.mockImplementation(async (path: string, init?: { query?: { path?: string } }) => {
		if (path === '/jobs') return { jobs: rows, total: rows.length };
		if (path === '/library/browse') {
			const gallery = { name: 'Gallery', path: 'D:\\Gallery' };
			const at = init?.query?.path;
			return at
				? { path: at, entries: [], breadcrumb: [gallery], file_count: 3 }
				: { path: '', entries: [gallery], breadcrumb: [], file_count: 0 };
		}
		return { grants: [] };
	});
	const host = draw();
	const form = await openTheSheet(host);
	const use = form.querySelector<HTMLButtonElement>('button[type="submit"]')!;

	expect(use.disabled).toBe(true);
	expect(form.textContent).toContain(PICK_A_FOLDER);
	form.dispatchEvent(new SubmitEvent('submit', { bubbles: true, cancelable: true }));
	await settle();
	expect(calls.post).not.toHaveBeenCalled();

	form.querySelector<HTMLButtonElement>('.entry')!.click();
	await settle();
	expect(use.disabled).toBe(false);
	form.dispatchEvent(new SubmitEvent('submit', { bubbles: true, cancelable: true }));
	await settle();
	expect(calls.post).toHaveBeenCalledWith('/faces/references/folder/path', {
		body: { path: 'D:\\Gallery' }
	});
});

it('imports the folder the browser picker stands in, by its path on the machine Sift runs on', async () => {
	calls.get.mockImplementation(async (path: string) => {
		if (path === '/jobs') return { jobs: rows, total: rows.length };
		if (path === '/library/browse') {
			const gallery = { name: 'Gallery', path: 'D:\\Gallery' };
			return { path: 'D:\\Gallery', entries: [], breadcrumb: [gallery], file_count: 3 };
		}
		return { grants: [] };
	});
	const host = draw();
	const form = await openTheSheet(host);

	form.dispatchEvent(new SubmitEvent('submit', { bubbles: true, cancelable: true }));
	await settle();

	expect(calls.post).toHaveBeenCalledWith('/faces/references/folder/path', {
		body: { path: 'D:\\Gallery' }
	});
	expect(folderImport.jobId).toBe('j1');
});

it("says it is reading the folder once the device's dialog gives focus back, and stops on its cancel", async () => {
	const host = draw();
	await openTheSheet(host);
	const input = document.body.querySelector<HTMLInputElement>('input[webkitdirectory]')!;

	// The click that opens the device's dialog arms the listener; focus coming back is its close.
	input.click();
	window.dispatchEvent(new Event('focus'));
	await settle();
	expect(host.querySelector('p.status')?.textContent).toBe('Loading the folder\u2026');
	// The list's own line, that Sift has no folders, stays with the list; the reading is said by
	// the press that began it.
	expect(sheetSays()).toEqual([NO_FOLDERS_YET, 'Loading the folder\u2026']);

	// A dialog closed with Cancel says so with a cancel event: nothing is being read any more.
	input.click();
	window.dispatchEvent(new Event('cancel'));
	await settle();
	expect(host.querySelector('p.status')).toBeNull();
	expect(sheetSays()).toEqual([NO_FOLDERS_YET]);
});

it('says a refused cancel in words that point to Activity', async () => {
	(window as { sift?: unknown }).sift = { chooseFolder: vi.fn().mockResolvedValue('D:\\Gallery') };
	const host = draw();
	await chooseInTheApp(host);
	calls.post.mockRejectedValueOnce(new ApiError(500, 'boom', 'no'));

	pressOf(host).click();
	await settle();

	expect(host.textContent).toContain("Sift couldn't cancel the import. Cancel it in Activity.");
});
