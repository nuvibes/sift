/* Backup and restore over the pane's own state: what each row sends, what a refusal says, and a
 * restore that waits for its question. */

import { record } from '$lib/jobs/testing-records';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import { ApiError } from '$lib/api/client';
import { taskList, type TaskView } from '$lib/jobs/tasks.svelte';
import Backup from './Backup.svelte';
import { COPY } from './Backup.search';
import type {
	ContentsView,
	KeepingView,
	ScheduleView,
	UnmarkedBackup
} from './backup-state.svelte';
import type { SettingEntry } from './settings';

const mocks = vi.hoisted(() => ({
	get: vi.fn(),
	post: vi.fn(),
	put: vi.fn(),
	del: vi.fn(),
	fetchSettings: vi.fn(),
	saveSettings: vi.fn(),
	show: vi.fn()
}));

vi.mock('$lib/api/client', async (original) => ({
	...(await original<typeof import('$lib/api/client')>()),
	api: { get: mocks.get, post: mocks.post, put: mocks.put, del: mocks.del }
}));
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: mocks.show } }));
vi.mock('$lib/settings-ui/settings', async (original) => ({
	...(await original<typeof import('$lib/settings-ui/settings')>()),
	fetchSettings: mocks.fetchSettings,
	saveSettings: mocks.saveSettings
}));
/* The window's one view, made anew for each pane drawn here. */
vi.mock('./backup-state.svelte', async (original) => {
	const real = await original<typeof import('./backup-state.svelte')>();
	return {
		...real,
		get backup() {
			return new real.Backup();
		}
	};
});
/* Its own reads and its own test file; stood in for here. */
vi.mock('./DatabaseSwitcher.svelte', async () => ({
	default: (await import('$lib/components/AssetModalStub.test.svelte')).default
}));

const DETECTED = 'backup.include_detected_faces';
const EVERY = 'backup.every_days';

const ENTRIES: SettingEntry[] = [
	{ key: DETECTED, value: false, default: false, label: 'Include the faces Sift found' },
	{ key: EVERY, value: 1, default: 1, minimum: 1, maximum: 90, label: 'How often' },
	{ key: 'backup.folder', value: '', default: '', label: 'Backup folder' }
];

const SCHEDULE: ScheduleView = {
	at: '03:00',
	every_days: 1,
	daily: 7,
	weekly: 4,
	monthly: 6,
	keep: 1,
	folder: 'E:\\Backups',
	beside_sift_data: false,
	working: null
};
const KEEPING: KeepingView = {
	folder: 'E:\\Backups',
	readable: true,
	kept: [],
	going: [],
	going_bytes: 0
};
const OLD: UnmarkedBackup = {
	name: 'sift-backup-old.zip',
	path: 'E:\\Backups\\sift-backup-old.zip',
	saved: true,
	size_bytes: 1_000_000,
	taken_at: 1_760_000_000
};

const TASK: TaskView = {
	id: 'backup',
	title: 'Back up the library',
	unit: '',
	units: '',
	parts: [],
	locations: false,
	dry: false,
	dry_run: null,
	dry_running: false,
	explain: '',
	when_help: '',
	when: 'daily',
	when_key: 'tasks.backup.when',
	whens: [{ value: 'daily', label: 'Every day' }],
	on: true,
	cadence: 'Every day',
	setting_keys: [EVERY],
	drawn_keys: [EVERY],
	set_in: 'backup',
	last: null,
	next_run: null,
	rows: [],
	record: record(),
	press: 'Run now',
	types: [],
	reads: [],
	off: null
};

const contents = (included: boolean): ContentsView => ({
	measuring: false,
	parts: [{ name: 'faces', label: 'Faces', files: 12, bytes: 3_000_000, included }]
});

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

/** Answer each read by its address: a value to hand back, or an error to refuse with. */
function answering(answers: Record<string, unknown> = {}) {
	const all: Record<string, unknown> = {
		'/backup/schedule': SCHEDULE,
		'/backup/contents': contents(false),
		'/backup/unmarked': { backups: [], folder: 'E:\\Backups', recycle_bin: true },
		'/backup/kept': KEEPING,
		'/jobs': { jobs: [], total: 0 },
		'/tasks': {
			quiet_hours: { starts: '23:00', ends: '07:00', open: false, opens_at: 0, closes_at: null },
			keep_awake: true,
			awake_now: false,
			tasks: [TASK]
		},
		...answers
	};
	mocks.get.mockImplementation(async (path: string) => {
		if (!(path in all)) throw new Error(`nothing answers ${path}`);
		if (all[path] instanceof Error) throw all[path];
		return structuredClone(all[path]);
	});
}

async function settle() {
	for (let turn = 0; turn < 12; turn += 1) await tick();
	flushSync();
}

async function draw() {
	host = document.createElement('div');
	document.body.append(host);
	drawn = mount(Backup, { target: host });
	await settle();
}

/** A control's words, without the icon drawn inside it. */
function words(one: Element): string {
	const copy = one.cloneNode(true) as Element;
	for (const icon of copy.querySelectorAll('[aria-hidden="true"]')) icon.remove();
	return (copy.textContent ?? '').replace(/\s+/g, ' ').trim();
}

async function press(named: string, within: ParentNode = document) {
	const found = [...within.querySelectorAll('button')].find(
		(one) => words(one) === named || one.getAttribute('aria-label') === named
	);
	if (!found) throw new Error(`no button ${named} in: ${document.body.textContent}`);
	found.click();
	await settle();
}

const dialog = () => document.querySelector<HTMLElement>('[role="alertdialog"]');

function control(key: string): HTMLInputElement {
	const found = document.getElementById(`${key}-control`);
	if (!found) throw new Error(`no control for ${key}`);
	return found as HTMLInputElement;
}

const alerts = () =>
	[...host.querySelectorAll('[role="alert"]')].map((one) => one.textContent?.trim());

beforeEach(() => {
	answering();
	mocks.fetchSettings.mockResolvedValue([{ name: 'Backup', settings: ENTRIES }]);
	mocks.saveSettings.mockResolvedValue(undefined);
	mocks.put.mockImplementation(async (_path: string, sent: { body: object }) => ({
		...SCHEDULE,
		...sent.body
	}));
});

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	vi.resetAllMocks();
	document.body.innerHTML = '';
});

describe('restoring from a backup', () => {
	const FILE = new File(['PK'], 'sift-backup-evenings.zip');

	async function pick() {
		await draw();
		const input = host.querySelector<HTMLInputElement>('input[type="file"]')!;
		Object.defineProperty(input, 'files', { value: [FILE], configurable: true });
		input.dispatchEvent(new Event('change', { bubbles: true }));
		await settle();
	}

	it('asks first, naming the file, and sends nothing when it is closed', async () => {
		await pick();

		expect(dialog()?.textContent).toContain(COPY.confirm.title);
		expect(dialog()?.textContent).toContain(COPY.confirm.consequence(FILE.name));

		await press('Cancel', dialog()!);
		expect(dialog()).toBeNull();
		expect(mocks.post).not.toHaveBeenCalled();
	});

	it('sends the file once it is confirmed, and says it was restored', async () => {
		mocks.post.mockResolvedValue({ app_version: '1.2.3', carried: [], created_at: OLD.taken_at });
		await pick();

		await press(COPY.confirm.confirm, dialog()!);

		const [path, options] = mocks.post.mock.calls[0] as [string, { body: FormData }];
		expect(path).toBe('/backup/restore');
		expect(options.body.get('file')).toBe(FILE);
		expect(host.querySelector('.done')?.textContent).toContain('Restored from a backup taken');
		expect(alerts()).toEqual([]);
	});

	it('says why a file was refused, over the pane', async () => {
		mocks.post.mockRejectedValue(new ApiError(422, 'Refused', 'That file is not a backup.'));
		await pick();

		await press(COPY.confirm.confirm, dialog()!);

		expect(alerts()).toEqual(['That file is not a backup.']);
		expect(host.querySelector('.done')).toBeNull();
	});
});

describe('saving a backup now', () => {
	it('queues it, says it waits, then says which folder it went to', async () => {
		vi.useFakeTimers();
		try {
			mocks.post.mockResolvedValue({ job_id: 'job-1' });
			await draw();

			await press(COPY.now.button);
			expect(mocks.post).toHaveBeenCalledExactlyOnceWith('/backup/export');
			expect(host.querySelector('.saving')?.textContent?.trim()).toBe('Waiting to start');

			const job = { id: 'job-1', state: 'done', progress: 1, created_at: OLD.taken_at - 5 };
			answering({
				'/jobs': { jobs: [job], total: 1 },
				'/backup/unmarked': { backups: [OLD], folder: 'E:\\Backups', recycle_bin: true }
			});
			await vi.advanceTimersByTimeAsync(2_000);
			await settle();

			expect(host.querySelector('.saving')).toBeNull();
			expect(host.querySelector('.saved')?.textContent).toContain(COPY.now.savedIn('E:\\Backups'));
		} finally {
			vi.useRealTimers();
		}
	});
});

describe('what the file holds', () => {
	it('saves the switch, then says what the next file will hold', async () => {
		await draw();
		expect(host.textContent).not.toContain('faces (12 files');
		answering({ '/backup/contents': contents(true) });

		control(DETECTED).click();
		await settle();

		expect(mocks.saveSettings).toHaveBeenCalledExactlyOnceWith({ [DETECTED]: true });
		expect(control(DETECTED).getAttribute('aria-checked')).toBe('true');
		expect(host.textContent).toContain('plus faces (12 files, 3.0 MB)');
	});
});

describe('automatic backups', () => {
	it('draws a loading state until the schedule is in, then the rows', async () => {
		let answer: () => void = () => {};
		const read = mocks.get.getMockImplementation();
		mocks.get.mockImplementation(async (path: string) => {
			if (path === '/backup/schedule') await new Promise<void>((resolve) => (answer = resolve));
			return read?.(path);
		});
		await draw();
		expect(host.querySelectorAll('.bone').length).toBeGreaterThan(0);
		// As many rows as come: When, the four counts and the folder, and what the task draws.
		expect(host.querySelectorAll('.unread').length).toBeGreaterThanOrEqual(2);
		// A row's name is known before the read: it is in the page while the read is out.
		expect(words(host)).toContain('Backup folder');
		expect(words(host)).toContain(COPY.kept.name);
		expect(document.getElementById('backup.folder')).toBeNull();

		answer();
		await settle();
		expect(host.querySelectorAll('.bone')).toHaveLength(0);
		expect(document.getElementById('backup.folder')).not.toBeNull();
	});

	it('says the settings could not be loaded, and claims nothing about what is kept', async () => {
		answering({ '/backup/schedule': new Error('down') });
		await draw();

		expect(alerts()).toContain(COPY.notLoaded);
		expect(host.querySelector('[id="backup.kept"]')).toBeNull();
		expect(document.getElementById('backup.folder')).toBeNull();
	});

	it('saves how often', async () => {
		await draw();
		await vi.waitFor(() => {
			flushSync();
			expect(taskList.row('backup')).toBeDefined();
			control(EVERY);
		});

		control(EVERY).value = '3';
		control(EVERY).dispatchEvent(new Event('input', { bubbles: true }));
		control(EVERY).dispatchEvent(new FocusEvent('blur'));
		await settle();

		expect(mocks.saveSettings).toHaveBeenCalledExactlyOnceWith({ [EVERY]: 3 });
		expect(control(EVERY).value).toBe('3');
	});

	it("goes back to Sift's own folder, and warns that it shares the library's disk", async () => {
		await draw();
		const folder = () => document.getElementById('backup.folder');
		expect(folder()?.textContent).toContain('E:\\Backups');
		expect(host.textContent).not.toContain(COPY.besideData);
		mocks.put.mockResolvedValue({ ...SCHEDULE, folder: '', beside_sift_data: true });

		await press(COPY.folderReset);

		expect(mocks.put).toHaveBeenCalledExactlyOnceWith('/backup/schedule', {
			body: { daily: 7, weekly: 4, monthly: 6, keep: 1, folder: '' }
		});
		expect(folder()?.textContent).toContain(COPY.folderEmpty);
		expect(host.textContent).toContain(COPY.besideData);
	});
});

describe('deleting a backup no rule deletes', () => {
	it('says why it was not deleted, and keeps it listed', async () => {
		answering({
			'/backup/unmarked': { backups: [OLD], folder: 'E:\\Backups', recycle_bin: true }
		});
		mocks.del.mockRejectedValue(new ApiError(409, 'Conflict', 'That backup is open elsewhere.'));
		await draw();

		const remove = host.querySelector<HTMLElement>('[aria-label^="Delete the backup from "]');
		remove?.click();
		await settle();
		expect(dialog()?.textContent).toContain(COPY.unmarked.binned(OLD.name));
		await press(COPY.unmarked.confirm, dialog()!);

		expect(mocks.del).toHaveBeenCalledExactlyOnceWith(`/backup/unmarked/${OLD.name}`);
		expect(mocks.show).toHaveBeenCalledExactlyOnceWith('That backup is open elsewhere.', {
			tone: 'error'
		});
		expect(host.textContent).toContain(OLD.name);
	});
});
