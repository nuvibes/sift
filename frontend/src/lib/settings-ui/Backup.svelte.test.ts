/* Backup and restore: the backups, when they run, and importing a library. */

import { record } from '$lib/jobs/testing-records';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount } from 'svelte';
import { onRecord } from '$lib/shell/when';
import Backup from './Backup.svelte';

const canSwitchLibrary = vi.hoisted(() => vi.fn(() => false));
/* Whether this window is the Sift app on the computer running Sift, which can show a folder. */
const canShowInFolder = vi.hoisted(() => vi.fn(() => false));
const showInFolder = vi.hoisted(() => vi.fn(async () => true));

/* The backup the last Save a backup wrote, as the server answered. None unless a test fills it. */
const savedNow = vi.hoisted(() => ({
	backup: null as null | { name: string; folder: string; path: string },
	copied: [] as string[]
}));

/* What the next backup holds, as the disk reported it. Empty unless a test fills it. */
const parts = vi.hoisted(() => ({
	now: [] as { label: string; files: number | null; bytes: number | null; included: boolean }[],
	/* The server is still measuring the folders. */
	measuring: false
}));
const loadContents = vi.hoisted(() => vi.fn(async () => {}));

vi.mock('$lib/bridge', () => ({
	bridge: {
		canSwitchLibrary,
		canShowInFolder,
		showInFolder,
		libraries: vi.fn(async () => ({ current: null, libraries: [] })),
		openLibrary: vi.fn(),
		addLibrary: vi.fn(),
		forgetLibrary: vi.fn()
	}
}));

/* The backups no rule deletes, as the server listed them. Empty unless a test fills it. */
const unmarkedNow = vi.hoisted(() => ({
	list: [] as { name: string; taken_at: number; size_bytes: number }[],
	bin: false
}));
const deleteUnmarked = vi.hoisted(() => vi.fn(async () => {}));
const saveRules = vi.hoisted(() => vi.fn(async () => {}));
const changeFigure = vi.hoisted(() => vi.fn(async () => {}));
const deleteListed = vi.hoisted(() => vi.fn(async () => {}));
const dropPending = vi.hoisted(() => vi.fn());
/* What lowered figures would delete, and what the saved ones keep. None unless a test fills it. */
type Listed = import('$lib/api/schema').components['schemas']['KeptBackupView'];
const kept = vi.hoisted(() => ({
	pending: null as null | Record<string, number>,
	preview: null as null | {
		folder: string;
		readable: boolean;
		kept: Listed[];
		going: Listed[];
		going_bytes: number;
	},
	keeping: null as null | { kept: Listed[] }
}));
/* Each pane's view, newest last, so a test reads the one it drew. */
const made = vi.hoisted(() => [] as { load: () => Promise<void> }[]);

/* The two rows about the FILE, declared only when a test asks for them. */
const declared = vi.hoisted(() => ({ rows: false }));

/* The backup task the pane follows, as its watcher last read it. */
const savingTask = vi.hoisted(() => ({
	running: false,
	waiting: false,
	fraction: 0,
	position: null as number | null
}));

const get = vi.hoisted(() => vi.fn(async () => ({ folder: '', can_switch: true, libraries: [] })));

vi.mock('$lib/api/client', () => ({
	ApiError: class extends Error {},
	api: { get, post: vi.fn() },
	// Read by a link's hunt for its row, which waits while any request is out.
	requestsInFlight: () => 0
}));

vi.mock('./backup-state.svelte', () => ({
	// The database switcher's copy is watched by its job type, read from the same module.
	DUPLICATE_JOB: 'library_duplicate',
	SAVING: 'backup',
	get backup() {
		return new FakeBackup();
	}
}));

const FakeBackup = vi.hoisted(
	() =>
		class {
			keep = 3;
			daily = 7;
			weekly = 4;
			monthly = 6;
			pending = kept.pending;
			preview = kept.preview;
			keeping = kept.keeping;
			changeFigure = changeFigure;
			deleteListed = deleteListed;
			dropPending = dropPending;
			async loadKeeping() {}
			folder = '';
			parts = parts.now;
			measuring = parts.measuring;
			unmarked = unmarkedNow.list;
			recycleBin = unmarkedNow.bin;
			problem = null;
			done = null;
			busy = backupRow.saving;
			exporting = backupRow.saving;
			saving = { ...savingTask };
			working = backupRow.working;
			loading = false;
			loaded = true;
			besideSiftData = false;
			load = vi.fn(async () => {});
			constructor() {
				made.push(this);
			}
			loadContents = loadContents;
			async loadUnmarked() {}
			deleteUnmarked = deleteUnmarked;
			saved = savedNow.backup;
			copyOf(name: string) {
				savedNow.copied.push(name);
			}
			async exportNow() {}
			async saveSchedule() {}
			saveRules = saveRules;
			async restore() {}
			arrive() {}
		}
);

vi.mock('./panel.svelte', () => ({
	SettingsPanel: class {
		loading = false;
		async load() {}
		value() {
			return undefined;
		}
		entry(key: string) {
			if (!declared.rows) return undefined;
			if (key === 'backup.keep') {
				return {
					key,
					value: 3,
					default: 1,
					minimum: 1,
					maximum: 60,
					label: 'Newest backups always kept'
				};
			}
			if (key === 'backup.keep_daily') {
				return {
					key,
					value: 7,
					default: 7,
					minimum: 1,
					maximum: 3650,
					label: 'Daily backups kept'
				};
			}
			if (key === 'backup.keep_weekly') {
				return {
					key,
					value: 4,
					default: 4,
					minimum: 0,
					maximum: 520,
					label: 'Weekly backups kept'
				};
			}
			if (key === 'backup.keep_monthly') {
				return {
					key,
					value: 6,
					default: 6,
					minimum: 0,
					maximum: 120,
					label: 'Monthly backups kept'
				};
			}
			if (key === 'backup.folder') return { key, value: '', default: '', label: 'Backup folder' };
			if (key === 'backup.every_days') {
				return { key, value: 1, default: 1, minimum: 1, maximum: 90, label: 'How often' };
			}
			return undefined;
		}
		async save() {}
	}
}));

vi.mock('$lib/settings-ui/settings-view', () => ({ showSettingsSection: vi.fn() }));

/* The backup task's row reads the shared task list; nothing here fetches it. */
const backupRow = vi.hoisted(() => ({
	last: null as null | { ended_at: number; outcome: string; said: string | null },
	running: false,
	saving: false,
	/* What the server says runs. */
	working: null as string | null,
	/* The task's settings drawn under its When. */
	drawn: [] as string[],
	/* The row is there with nothing else set, for a test of its When alone. */
	shown: false,
	when: 'daily'
}));

vi.mock('$lib/jobs/tasks.svelte', () => ({
	taskList: {
		row: (id: string) =>
			id === 'backup' &&
			(backupRow.shown || backupRow.last || backupRow.running || backupRow.drawn.length > 0)
				? {
						id,
						last: backupRow.last,
						record: record({ state: backupRow.running ? 'working' : 'idle' }),
						drawn_keys: backupRow.drawn,
						setting_keys: ['backup.every_days', 'backup.at'],
						when_key: 'tasks.backup.when',
						cadence: 'Only when you click Run now',
						title: 'Back up the library',
						when: backupRow.when,
						whens: [
							{ value: 'daily', label: 'Every day' },
							{ value: 'manual', label: 'Only when you click Run now' }
						],
						off: null,
						next_run: null,
						waiting: 0,
						held: 0
					}
				: undefined,
		pressing: {},
		/* What the When row reads to size its press; nothing here is drawn from it. */
		tasks: [],
		view: null,
		whenLabel: (_value: string, label: string) => label,
		failed: false,
		ensure: async () => {},
		setWhen: async () => {}
	},
	pressTask: vi.fn(async () => true)
}));

let host: HTMLDivElement;

beforeEach(() => {
	host = document.createElement('div');
	document.body.append(host);
});

afterEach(() => {
	host.remove();
	parts.now = [];
	parts.measuring = false;
	vi.useRealTimers();
	unmarkedNow.list = [];
	unmarkedNow.bin = false;
	declared.rows = false;
	backupRow.last = null;
	backupRow.running = false;
	backupRow.saving = false;
	backupRow.working = null;
	backupRow.drawn = [];
	backupRow.shown = false;
	backupRow.when = 'daily';
	savedNow.backup = null;
	savedNow.copied = [];
	Object.assign(savingTask, { running: false, waiting: false, fraction: 0, position: null });
	canShowInFolder.mockReturnValue(false);
	Object.assign(kept, { pending: null, preview: null, keeping: null });
	vi.clearAllMocks();
});

async function draw() {
	mount(Backup, { target: host });
	for (let turn = 0; turn < 8; turn += 1) await Promise.resolve();
	flushSync();
}

it('draws importing a library as its own section, after restoring, and the libraries nowhere', async () => {
	await draw();

	const headings = [...host.querySelectorAll('h2')].map((one) => one.id || one.textContent);
	expect(headings).toContain('backup.import_library');
	expect(headings.indexOf('backup.import_library')).toBeGreaterThan(
		headings.indexOf('backup.restore')
	);
	// Opening and creating libraries is on General.
	expect(host.querySelector('[id="general.libraries"]')).toBeNull();
});

/* A browser is not told to go to the app: the switcher asks the SERVER, which is on the computer
   holding the libraries wherever the page is read from. */
it('draws importing a library in a browser too, reading the list from the server', async () => {
	await draw();

	expect(host.textContent).toContain('Import a library');
	expect(host.textContent).not.toContain('Sift opens one library at a time');
	expect(get).toHaveBeenCalledWith('/libraries');
});

it('draws saving and restoring as rows, with the button on the right, never under a paragraph', async () => {
	await draw();

	const save = [...host.querySelectorAll('button')].find((one) =>
		one.textContent?.includes('Save a backup')
	);
	expect(save?.closest('.ruled-row'), 'Save a backup sits in a row').toBeTruthy();
	expect(host.textContent).toContain('Your whole library, in one file');
	expect(host.textContent).toContain('A backup file');
});

it('says how far a running backup has got, from the share of its bytes written', async () => {
	Object.assign(savingTask, { running: true, fraction: 0.416 });
	await draw();

	expect(host.querySelector('.saving')?.textContent?.trim()).toBe('Backing up\u{2026} 42%');
});

it('gives no figure while the database is copied and checked, before a byte is packed', async () => {
	Object.assign(savingTask, { running: true, fraction: 0 });
	await draw();

	expect(host.querySelector('.saving')?.textContent?.trim()).toBe('Backing up\u{2026}');
});

it('says a backup asked for is waiting to start, never a share of nothing', async () => {
	Object.assign(savingTask, { running: true, waiting: true, position: 1 });
	await draw();

	expect(host.querySelector('.saving')?.textContent?.trim()).toBe('Next to start');
});

it('says nothing of a backup when none runs', async () => {
	await draw();

	expect(host.querySelector('.saving')).toBeNull();
});

it('groups the count of what a backup holds, as every other count is', async () => {
	parts.now = [
		{ label: 'Faces Sift learned from', files: 500, bytes: 511 * 1024, included: true },
		{ label: 'Detected face pictures', files: 24000, bytes: 21 * 1024 * 1024, included: true }
	];
	await draw();

	expect(host.textContent).toContain(
		'faces Sift learned from (500 files, 523 kB), detected face pictures (24,000 files, 22 MB)'
	);
	expect(host.textContent).not.toContain('measuring');
});

/* The server answers immediately with what it has measured; a folder it has not is the word Storage
   folders uses, never a nought, and the pane reads again until the figures are in. */
it('says a folder not measured yet is measuring, and reads again until it is', async () => {
	vi.useFakeTimers();
	parts.now = [
		{ label: 'Faces Sift learned from', files: 3, bytes: 2048, included: true },
		{ label: 'Detected face pictures', files: null, bytes: null, included: true }
	];
	parts.measuring = true;
	await draw();

	expect(host.textContent).toContain(
		'faces Sift learned from (3 files, 2.0 kB), detected face pictures (measuring)'
	);
	expect(host.textContent).not.toContain('pictures (0');
	loadContents.mockClear();
	await vi.advanceTimersByTimeAsync(1_000);
	expect(loadContents).toHaveBeenCalledTimes(1);
});

it('reads no more once every figure is in', async () => {
	vi.useFakeTimers();
	parts.now = [{ label: 'Faces Sift learned from', files: 3, bytes: 2048, included: true }];
	await draw();
	loadContents.mockClear();
	await vi.advanceTimersByTimeAsync(3_000);
	expect(loadContents).not.toHaveBeenCalled();
});

it('draws when it runs, then how many to keep and where, all editable here', async () => {
	/* The schedule is set where the backups are: the task's When and its How often, the same
	   controls Tasks draws under the task, then the two rows about the file, never greyed. */
	declared.rows = true;
	backupRow.drawn = ['backup.every_days'];
	await draw();

	const when = host.querySelector('[id="tasks.backup.when"]');
	const often = host.querySelector('[id="backup.every_days"]');
	expect(when).not.toBeNull();
	expect(often).not.toBeNull();
	expect(when!.compareDocumentPosition(often!) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
	const { resolveAddress } = await import('./sections');
	for (const key of ['tasks.backup.when', 'backup.every_days', 'backup.at']) {
		expect(resolveAddress('tasks', key)).toEqual({ section: 'backup', key });
	}

	const keep = host.querySelector('[id="backup.keep"]');
	const folder = host.querySelector('[id="backup.folder"]');
	expect(keep).not.toBeNull();
	expect(folder).not.toBeNull();
	for (const row of [keep, folder]) {
		expect(row?.classList.contains('inert')).toBe(false);
		expect(row?.querySelector('input:disabled, button:disabled')).toBeNull();
	}
	expect(host.textContent).not.toContain('Choose how often backups run under');
});

it('saves a rule the moment it changes, with no Save press after it', async () => {
	declared.rows = true;
	await draw();

	const box = host.querySelector<HTMLInputElement>('[id="backup.keep"] input')!;
	box.value = '5';
	box.dispatchEvent(new Event('input', { bubbles: true }));
	flushSync();
	box.dispatchEvent(new FocusEvent('blur'));
	flushSync();

	expect(changeFigure).toHaveBeenCalledWith('keep', 5);
	const presses = [...host.querySelectorAll('button')].map((one) => one.textContent?.trim());
	expect(presses).not.toContain('Save');
	expect(host.textContent).not.toContain('Save backup settings');
});

it('says when the last automatic backup ran, from the task on record', async () => {
	backupRow.last = {
		ended_at: Math.floor(Date.now() / 1000) - 3 * 3600,
		outcome: 'done',
		said: null
	};
	await draw();

	const said = host.textContent?.replace(/\s+/g, ' ') ?? '';
	expect(said).toContain('Last finished 3 hours ago');
	// Once: the task's own line, and no second sentence of the pane's saying it again.
	expect(said).not.toContain('The last backup ran');
});

it('says nothing under the rows that only repeats them', async () => {
	declared.rows = true;
	await draw();

	expect(host.textContent).not.toContain('Sift keeps the newest');
});

it('keeps one sentence above the pane, the media files named in it and the rest folded', async () => {
	await draw();

	const lede = host.querySelector('.lede > p');
	expect(lede?.textContent).toBe(
		'Backups include your Sift library, but not your media files. Back those up separately.'
	);
	const folded = host.querySelector('.lede details');
	expect(folded?.hasAttribute('open')).toBe(false);
	expect(folded?.textContent).toContain('admin password');
});

it('draws nothing about unmarked backups where the folder holds none', async () => {
	await draw();

	expect(host.querySelector('[id="backup.unmarked"]')).toBeNull();
});

it('answers a link to the unmarked backups where there are none by ringing Save a backup and saying why', async () => {
	host.className = 'section-body';
	await draw();
	const { toasts } = await import('$lib/shell/toasts.svelte');
	const { revealSetting } = await import('./settings-anchor.svelte');
	const said = vi.spyOn(toasts, 'show');
	const scrolled = Element.prototype.scrollIntoView;
	Element.prototype.scrollIntoView = vi.fn();
	try {
		await expect(revealSetting('backup.unmarked')).resolves.toBe(true);
		expect(said).toHaveBeenCalledWith(
			"The settings above keep every backup in the folder, so there's nothing to list here."
		);
		await vi.waitFor(() =>
			expect(host.querySelector<HTMLElement>('[id="backup.now"]')?.dataset.siftFound).toBe('')
		);
	} finally {
		Element.prototype.scrollIntoView = scrolled;
		said.mockRestore();
	}
});

it('answers a link to How often while the When leaves it out by ringing the When and naming its answer', async () => {
	host.className = 'section-body';
	declared.rows = true;
	backupRow.shown = true;
	backupRow.when = 'manual';
	await draw();
	expect(host.querySelector('[id="backup.every_days"]')).toBeNull();
	const { toasts } = await import('$lib/shell/toasts.svelte');
	const { revealSetting } = await import('./settings-anchor.svelte');
	const said = vi.spyOn(toasts, 'show');
	const scrolled = Element.prototype.scrollIntoView;
	Element.prototype.scrollIntoView = vi.fn();
	try {
		await expect(revealSetting('backup.every_days')).resolves.toBe(true);
		expect(said).toHaveBeenCalledWith(
			'\u201cHow often\u201d is hidden while \u201cBack up the library\u201d is set to \u201cOnly when you click Run now\u201d.'
		);
		await vi.waitFor(() =>
			expect(host.querySelector<HTMLElement>('[id="tasks.backup.when"]')?.dataset.siftFound).toBe(
				''
			)
		);
	} finally {
		Element.prototype.scrollIntoView = scrolled;
		said.mockRestore();
	}
});

it('lists the backups no rule deletes, each with its size and a Delete behind a confirm', async () => {
	unmarkedNow.list = [
		{
			name: 'sift-backup-20260918-030012-0.1.198.zip',
			taken_at: 1789714812,
			size_bytes: 412_381_118
		}
	];
	await draw();

	expect(host.querySelector('[id="backup.unmarked"]')?.textContent).toBe(
		'Backups Sift leaves alone'
	);
	expect(host.textContent).toContain(
		"Delete backups you don't need anymore. Sift never deletes backups you saved yourself or backups from an unknown library."
	);
	expect(host.textContent).toContain('sift-backup-20260918-030012-0.1.198.zip');
	expect(host.textContent).toContain('412 MB');
	const remove = [...host.querySelectorAll('button')].find((one) =>
		one.getAttribute('aria-label')?.startsWith('Delete the backup from ')
	);
	expect(remove?.textContent).toContain('Delete');

	remove?.click();
	flushSync();
	expect(deleteUnmarked).not.toHaveBeenCalled();
	expect(document.body.textContent).toContain(
		"This permanently deletes sift-backup-20260918-030012-0.1.198.zip, because the backup folder's drive doesn't have a Recycle Bin."
	);
});

it('says where a deleted backup went in a toast, beside the press, as well as atop the pane', async () => {
	const name = 'sift-backup-20260918-030012-0.1.198.zip';
	unmarkedNow.list = [{ name, taken_at: 1789714812, size_bytes: 412_381_118 }];
	deleteUnmarked.mockImplementationOnce(async function (this: { done: string | null }) {
		this.done = `${name} is in the Recycle Bin.`;
	});
	await draw();
	const { toasts } = await import('$lib/shell/toasts.svelte');
	const said = vi.spyOn(toasts, 'show');
	try {
		host.querySelector<HTMLButtonElement>('button[aria-label^="Delete the backup from "]')?.click();
		flushSync();
		[...document.querySelectorAll('button')]
			.find((one) => one.textContent?.trim() === 'Delete backup')
			?.click();
		await vi.waitFor(() => expect(said).toHaveBeenCalledWith(`${name} is in the Recycle Bin.`));
	} finally {
		said.mockRestore();
	}
});

/* SAVE A BACKUP SAYS WHERE IT WENT. The press writes into the backup folder on the computer
 * running Sift; the pane says that folder, and offers the one way this device has to reach it. */
const SAVED = {
	name: 'sift-backup-0123456789ab-20260720-141500-0400-1.2.3-saved.zip',
	folder: 'C:\\Sift\\data\\backups',
	path: 'C:\\Sift\\data\\backups\\sift-backup-0123456789ab-20260720-141500-0400-1.2.3-saved.zip'
};

it('says the folder a saved backup went to, and hands a browser a copy only when asked', async () => {
	savedNow.backup = SAVED;
	await draw();

	const said = host.querySelector('.saved');
	expect(said?.textContent).toContain('Saved in C:\\Sift\\data\\backups.');
	const copy = [...host.querySelectorAll('button')].find((one) =>
		one.textContent?.includes('Download a copy')
	);
	expect(copy, 'a browser is offered a copy').toBeTruthy();
	expect(savedNow.copied).toEqual([]);
	copy?.click();
	expect(savedNow.copied).toEqual([SAVED.name]);
	expect(host.textContent).not.toContain('Show in folder');
});

it('shows the folder itself in the Sift app on the computer running Sift', async () => {
	canShowInFolder.mockReturnValue(true);
	savedNow.backup = SAVED;
	await draw();

	const show = [...host.querySelectorAll('button')].find((one) =>
		one.textContent?.includes('Show in folder')
	);
	expect(show).toBeTruthy();
	show?.click();
	expect(showInFolder).toHaveBeenCalledWith(SAVED.path);
	expect(host.textContent).not.toContain('Download a copy');
});

it.each([
	['a save pressed on an earlier visit', 'saving'],
	["the backup task's own run", 'running']
] as const)('draws Save a backup busy from the first frame during %s', async (_name, what) => {
	backupRow[what] = true;
	await draw();

	const press = [...host.querySelectorAll('button')].find((one) =>
		one.textContent?.includes('Save a backup')
	);
	expect(press?.getAttribute('aria-busy')).toBe('true');
	expect(press?.disabled).toBe(true);
});

it("takes the window's one view, so a save outlives the pane that pressed it", async () => {
	const { readFileSync } = await import('node:fs');
	expect(readFileSync('src/lib/settings-ui/Backup.svelte', 'utf8')).toContain(
		'const view = backup;'
	);
});

it('draws a save pressed in another window busy, and refuses a restore during any such work', async () => {
	backupRow.working = 'backup';
	await draw();

	const press = [...host.querySelectorAll('button')].find((one) =>
		one.textContent?.includes('Save a backup')
	);
	expect(press?.getAttribute('aria-busy')).toBe('true');
	expect(press?.disabled).toBe(true);
	expect(host.querySelector<HTMLInputElement>('input[type="file"]')?.disabled).toBe(true);
});

it('reads the schedule again when the server says a save started or ended', async () => {
	const { settingChanges } = await import('$lib/library/changes.svelte');
	await draw();
	const view = made.at(-1);
	vi.mocked(view!.load).mockClear();

	settingChanges.changed();
	flushSync();

	expect(view?.load).toHaveBeenCalledOnce();
});

/* Twelve automatic backups a day apart, newest first, with a size each. */
const DAYS: Listed[] = Array.from({ length: 12 }, (_, back) => ({
	name: `sift-backup-${back}.zip`,
	taken_at: 1_700_000_000 - back * 86_400,
	size_bytes: 1_000_000_000,
	reason: null
}));

it('draws the four figures in the order they are read, days first and the floor last', async () => {
	declared.rows = true;
	await draw();

	const rows = ['backup.keep_daily', 'backup.keep_weekly', 'backup.keep_monthly', 'backup.keep'];
	const found = rows.map((key) => host.querySelector(`[id="${key}"]`));
	expect(found.every(Boolean)).toBe(true);
	for (let at = 1; at < found.length; at += 1) {
		expect(
			found[at - 1]!.compareDocumentPosition(found[at]!) & Node.DOCUMENT_POSITION_FOLLOWING
		).toBeTruthy();
	}
	// Lowering a figure hands it to the view, which lists before anything is saved.
	const box = host.querySelector<HTMLInputElement>('[id="backup.keep_weekly"] input')!;
	box.value = '1';
	box.dispatchEvent(new Event('input', { bubbles: true }));
	box.dispatchEvent(new FocusEvent('blur'));
	flushSync();
	expect(changeFigure).toHaveBeenCalledWith('weekly', 1);
	expect(saveRules).not.toHaveBeenCalled();
});

it('names the one backup that would go by its day', async () => {
	declared.rows = true;
	kept.pending = { daily: 2, weekly: 0, monthly: 0, keep: 1 };
	const [only] = DAYS;
	kept.preview = {
		folder: 'D:\\backups',
		readable: true,
		kept: [],
		going: [only],
		going_bytes: 1_000_000_000
	};
	await draw();
	const day = onRecord(only.taken_at, { inline: true });
	expect(host.querySelector('[role="region"]')!.textContent).toContain(
		`The backup from ${day} would be deleted (1.0 GB)`
	);
});

it('says how many would go and how large before anything is deleted, a first few at a time', async () => {
	declared.rows = true;
	kept.pending = { daily: 2, weekly: 0, monthly: 0, keep: 1 };
	kept.preview = {
		folder: 'D:\\backups',
		readable: true,
		kept: [],
		going: DAYS.slice(2),
		going_bytes: 10_000_000_000
	};
	await draw();

	const region = host.querySelector('[role="region"]')!;
	expect(region.textContent).toContain('10 older backups would be deleted (10 GB)');
	expect(region.textContent).toContain(
		"Sift doesn't delete anything until you click Delete, and it keeps backups you saved yourself"
	);
	// The shown figure is the lowered one, not yet saved.
	expect(host.querySelector<HTMLInputElement>('[id="backup.keep_daily"] input')!.value).toBe('2');
	expect(region.querySelectorAll('li')).toHaveLength(5);
	const more = [...region.querySelectorAll('button')].find((one) =>
		one.textContent?.includes('Show 5 more')
	)!;
	more.click();
	flushSync();
	expect(region.querySelectorAll('li')).toHaveLength(10);
	expect(region.textContent).not.toContain('more');
	expect(region.textContent).toContain('Show fewer');

	// The row's own quiet danger press beside what it deletes; Cancel last, under the list.
	const presses = [...region.querySelectorAll('button')];
	const named = presses.map((one) => one.textContent?.trim());
	expect(named[0]).toContain('Delete 10 backups');
	expect(presses[0].classList.contains('danger-quiet')).toBe(true);
	expect(named.at(-1)).toBe('Cancel');
	expect(deleteListed).not.toHaveBeenCalled();
	presses[0].click();
	expect(deleteListed).toHaveBeenCalledTimes(1);
	presses.at(-1)!.click();
	expect(dropPending).toHaveBeenCalledTimes(1);
});

it('offers no Delete while the backup folder cannot be read', async () => {
	kept.pending = { daily: 1, weekly: 0, monthly: 0, keep: 1 };
	kept.preview = { folder: '', readable: false, kept: [], going: [], going_bytes: 0 };
	await draw();

	const region = host.querySelector('[role="region"]')!;
	expect(region.textContent).toContain(
		"Sift can't open the backup folder, so it didn't save your new numbers."
	);
	expect([...region.querySelectorAll('button')].map((one) => one.textContent?.trim())).toEqual([
		'Cancel'
	]);
});

it('lists the backups kept now with the word for why, and says so when there are none', async () => {
	await draw();
	expect(host.textContent).toContain('No automatic backups yet.');
	host.remove();
	host = document.createElement('div');
	document.body.append(host);

	kept.keeping = {
		kept: [
			{ ...DAYS[0], reason: 'month' },
			{ ...DAYS[1], reason: 'day' },
			{ ...DAYS[7], reason: 'week' },
			{ ...DAYS[8], reason: 'by_hand' }
		]
	};
	await draw();
	const list = host.querySelector('ul[aria-label="Backups kept now"]')!;
	const words = [...list.querySelectorAll('.reason')].map((one) => one.textContent);
	// Saved by hand are listed with the backups Sift leaves alone, not here.
	expect(words).toEqual(['Monthly', 'Daily', 'Weekly']);
});
