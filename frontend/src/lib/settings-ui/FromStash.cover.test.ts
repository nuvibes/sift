/* Migrate from Stash: what is said when an ask is refused or a run ends without a record, and the
 * folder of pictures chosen both ways. */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import { ApiError } from '$lib/api/client';
import { GREYED } from '$lib/tips/greyed';
import { COPY as PANE } from './Backup.search';
import FromStash from './FromStash.svelte';

const COPY = PANE.switcher.stash;

const calls = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), follow: vi.fn() }));
/* The desktop application's folder dialog: what it answers, or absent in a browser. */
const shell = vi.hoisted(() => ({ present: false, folder: null as string | null }));

vi.mock('$lib/api/client', async (original) => ({
	...(await original<typeof import('$lib/api/client')>()),
	api: { get: calls.get, post: calls.post, put: vi.fn(), del: vi.fn() }
}));
vi.mock('./follow-switch', () => ({ followSwitch: calls.follow }));
vi.mock('$lib/bridge', async (original) => {
	const real = await original<typeof import('$lib/bridge')>();
	return {
		...real,
		bridge: {
			...real.bridge,
			canChooseFile: () => false,
			canChooseFolder: () => shell.present,
			chooseFolder: async () => shell.folder
		}
	};
});
vi.mock('$lib/shell/health', async (original) => ({
	...(await original<typeof import('$lib/shell/health')>()),
	serverBootId: async () => 'before'
}));

const SOURCE = 'D:\\Stash\\stash-go.sqlite';
const READ = {
	summary: { version: 85, people: 3, people_with_a_picture: 2 } as Record<string, unknown>,
	mapping: {},
	source: SOURCE,
	blobs: 'D:\\Stash\\blobs',
	ran: null,
	unattached: { people: 0, sites: 0, tags: 0 },
	waiting: 0
};
const ROOT = { name: 'Pictures', path: 'E:\\Pictures' };
const INSIDE = { name: 'blobs', path: 'E:\\Pictures\\blobs' };

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

/** Answer each read by its address: a value to hand back, or an error to refuse with. */
function answering(answers: Record<string, unknown> = {}) {
	const all: Record<string, unknown> = {
		'/stash-migration': READ,
		'/jobs': { jobs: [], total: 0 },
		'/library/grants': { grants: [] },
		...answers
	};
	calls.get.mockImplementation(
		async (path: string, options?: { query?: Record<string, unknown> }) => {
			if (path === '/library/browse') {
				const at = options?.query?.path;
				return {
					path: at ?? '',
					entries: at ? [INSIDE] : [ROOT],
					breadcrumb: at ? [ROOT] : [],
					file_count: 0,
					nothing_granted: false,
					writable: true,
					read_only_mount: false,
					files: []
				};
			}
			if (all[path] instanceof Error) throw all[path];
			return all[path] ?? null;
		}
	);
}

async function settle() {
	for (let turn = 0; turn < 8; turn += 1) await tick();
	flushSync();
}

async function draw() {
	host = document.createElement('div');
	document.body.append(host);
	drawn = mount(FromStash, { target: host });
	await settle();
}

/** A control's words, without the icon drawn inside it. */
function words(one: Element): string {
	const copy = one.cloneNode(true) as Element;
	for (const icon of copy.querySelectorAll('[aria-hidden="true"]')) icon.remove();
	return (copy.textContent ?? '').replace(/\s+/g, ' ').trim();
}

function button(named: string, index = 0): HTMLButtonElement {
	const found = [...document.querySelectorAll<HTMLButtonElement>('button')].filter(
		(one) => words(one) === named || one.getAttribute('aria-label') === named
	)[index];
	if (!found) throw new Error(`no button ${named} in: ${document.body.textContent}`);
	return found;
}

async function press(named: string, index = 0) {
	button(named, index).click();
	await settle();
}

const alerts = () =>
	[...document.querySelectorAll('[role="alert"]')].map((one) => one.textContent?.trim());
const status = () => [...host.querySelectorAll('[role="status"]')].map((one) => words(one));
const blobs = () => host.querySelector('#stash-blobs')?.textContent?.trim();

/** What a greyed press says when the pointer rests on it. */
async function reasonFor(greyed: HTMLElement): Promise<string> {
	greyed.dispatchEvent(new PointerEvent('pointermove', { bubbles: true }));
	await vi.advanceTimersByTimeAsync(500);
	flushSync();
	return document.querySelector('[role="tooltip"]')?.textContent ?? '';
}

beforeEach(() => {
	vi.useFakeTimers();
	answering();
	calls.post.mockResolvedValue(READ);
	calls.follow.mockResolvedValue(true);
	shell.present = false;
	shell.folder = null;
});

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	vi.clearAllTimers();
	vi.useRealTimers();
	vi.resetAllMocks();
	document.body.innerHTML = '';
});

describe('what the read holds', () => {
	it.each([
		[1, 1, '1 group, which becomes a Collection', '1 file that remembers where you left off'],
		[
			1_200,
			30,
			'1,200 groups, which become Collections of their files',
			'30 files that remember where you left off'
		]
	])('counts %i groups and %i places left off', async (groups, resume, first, second) => {
		answering({
			'/stash-migration': {
				...READ,
				summary: { ...READ.summary, groups, scenes_with_a_resume_point: resume }
			}
		});
		await draw();

		const counts = [...host.querySelectorAll('.counts li')].map((one) => one.textContent ?? '');
		expect(counts.some((one) => one.startsWith(first))).toBe(true);
		expect(counts).toContain(second);
	});

	it('says when the list of what waits could not be loaded', async () => {
		answering({
			'/stash-migration': { ...READ, waiting: 2 },
			'/stash-migration/waiting': new Error('down')
		});
		await draw();

		expect(alerts()).toEqual([COPY.cannotListWaiting]);
		expect(host.querySelector('.waiting-rows')).toBeNull();
	});
});

describe('reading the database', () => {
	it.each([
		['its own sentence', new ApiError(422, 'That is not a Stash database.'), undefined],
		['a sentence of the pane', new Error('down'), COPY.cannotRead]
	])('answers a refusal with %s, and offers no import', async (_what, refusal, sentence) => {
		calls.post.mockRejectedValue(refusal);
		await draw();

		await press(COPY.read);

		expect(alerts()).toEqual([sentence ?? 'That is not a Stash database.']);
		expect(host.textContent).not.toContain(COPY.bringIn);
		expect(button(COPY.read).disabled).toBe(false);
	});

	it('waits for a file, and says so on the greyed press', async () => {
		answering({ '/stash-migration': null });
		await draw();

		expect(button(COPY.read).disabled).toBe(true);
		expect(await reasonFor(button(COPY.read))).toBe(`${COPY.read}${GREYED.noFile}`);
	});

	it('leaves the chooser with nothing read when it is closed', async () => {
		await draw();
		await press(COPY.choose);
		expect(document.body.textContent).toContain(COPY.pickerTitle);

		document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
		await settle();

		expect(document.querySelector('.stash-folder')).toBeNull();
		await press(COPY.choose);
		expect(document.querySelector('.stash-folder')).not.toBeNull();
		expect(calls.post).not.toHaveBeenCalled();
	});
});

describe('importing into this library', () => {
	async function startImport() {
		await draw();
		await press(COPY.bringIn);
		await press(COPY.confirm);
	}

	it('says when it could not start, and leaves the press to try again', async () => {
		calls.post.mockRejectedValue(new Error('down'));
		await startImport();

		expect(alerts()).toEqual([COPY.cannotRun]);
		expect(button(COPY.confirm)).toBeDefined();
	});

	it('points at Activity when the run ended and left no record', async () => {
		calls.post.mockResolvedValue({ job_id: 'job-1' });
		await startImport();
		expect(status()).toEqual(['Waiting to start']);

		await vi.advanceTimersByTimeAsync(2_000);
		await settle();

		expect(status()).toEqual([COPY.finished]);
	});

	it('says the run could not be followed when the queue stops answering', async () => {
		calls.post.mockResolvedValue({ job_id: 'job-1' });
		await startImport();
		answering({ '/jobs': new Error('down') });

		await vi.advanceTimersByTimeAsync(2_000);
		await settle();

		expect(status()).toEqual([COPY.lost]);
	});
});

describe('importing into a new library', () => {
	async function createNew() {
		await draw();
		await press(COPY.intoNew);
		await press(COPY.create);
	}

	it('says when it could not be created, and keeps the name to try again', async () => {
		calls.post.mockRejectedValue(new Error('down'));
		await createNew();

		expect(alerts()).toEqual([COPY.cannotCreate]);
		expect(calls.follow).not.toHaveBeenCalled();
		expect(button(COPY.create).disabled).toBe(false);
		expect(host.querySelector<HTMLInputElement>('#stash-new-name')?.value).toBe(COPY.defaultName);
	});

	it('says it is still opening when no new run of Sift answers', async () => {
		calls.follow.mockResolvedValue(false);
		await createNew();

		expect(alerts()).toEqual([COPY.stillOpening]);
		expect(host.textContent).not.toContain(COPY.opening(COPY.defaultName));
	});
});

describe("the folder of Stash's pictures", () => {
	/* The second Choose: the first is the database's. */
	const chooseBlobs = () => press(COPY.choose, 1);

	it("is the one chosen in the application's folder dialog, given to Sift first", async () => {
		shell.present = true;
		shell.folder = 'E:\\Moved\\blobs';
		await draw();

		await chooseBlobs();

		expect(calls.post).toHaveBeenCalledExactlyOnceWith('/library/grants', {
			body: { path: 'E:\\Moved\\blobs' }
		});
		expect(blobs()).toBe('E:\\Moved\\blobs');
	});

	it('stays as it was when that dialog is closed', async () => {
		shell.present = true;
		await draw();

		await chooseBlobs();

		expect(calls.post).not.toHaveBeenCalled();
		expect(blobs()).toBe(READ.blobs);
	});

	it('is a folder opened in the chooser, never the list of folders itself', async () => {
		await draw();
		await chooseBlobs();
		expect(document.body.textContent).toContain("Choose Stash's blobs folder");

		await press(COPY.useFolder);
		expect(alerts()).toEqual([COPY.pickerAtTop]);
		expect(blobs()).toBe(READ.blobs);

		await press(`Open ${ROOT.name}`);
		await press(COPY.useFolder);
		expect(blobs()).toBe(ROOT.path);
		// One Sift already has needs no giving.
		expect(calls.post).not.toHaveBeenCalled();
	});

	it('is the folder clicked in the list, not the one that list is of', async () => {
		await draw();
		await chooseBlobs();
		await press(`Open ${ROOT.name}`);

		await press(INSIDE.name);
		await press(COPY.useFolder);

		expect(blobs()).toBe(INSIDE.path);
		expect(document.querySelector('.stash-folder')).toBeNull();
	});

	it('is a folder clicked at the top of the list, with nothing refused', async () => {
		await draw();
		await chooseBlobs();

		await press(ROOT.name);
		await press(COPY.useFolder);

		expect(blobs()).toBe(ROOT.path);
		expect(alerts()).toEqual([]);
		expect(document.querySelector('.stash-folder')).toBeNull();
	});

	it('is given to Sift when it was found on the rest of the computer', async () => {
		await draw();
		await chooseBlobs();
		await press('Browse the computer running Sift');
		await press(`Open ${ROOT.name}`);
		await press(COPY.useFolder);

		expect(calls.post).toHaveBeenCalledExactlyOnceWith('/library/grants', {
			body: { path: ROOT.path }
		});
		expect(blobs()).toBe(ROOT.path);
	});
});
