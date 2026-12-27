import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { setCsrfToken } from '$lib/api/client';
import { Backup, copyAddress, type ScheduleView } from './backup-state.svelte';
import { toasts } from '$lib/shell/toasts.svelte';

/* Backup, as the settings screen sees it. The behaviour worth testing here is what the screen
 * says when it does not know something. */

const fetchMock = vi.fn();
const clickMock = vi.fn();
const createObjectURL = vi.fn(() => 'blob:sift');
const revokeObjectURL = vi.fn();

const SCHEDULE: ScheduleView = {
	every_days: 1,
	at: '03:00',
	keep: 5,
	daily: 7,
	weekly: 4,
	monthly: 6,
	folder: '/media/nas/backups',
	beside_sift_data: false,
	working: null
};

beforeEach(() => {
	vi.stubGlobal('fetch', fetchMock);
	vi.stubGlobal('window', { location: { origin: 'http://sift.test' } });
	vi.stubGlobal('URL', Object.assign(URL, { createObjectURL, revokeObjectURL }));
	vi.stubGlobal('document', {
		createElement: () => ({ click: clickMock, href: '', download: '' })
	});
	fetchMock.mockReset();
	clickMock.mockReset();
	createObjectURL.mockClear();
	revokeObjectURL.mockClear();
	setCsrfToken('a-token');
});

afterEach(() => {
	vi.restoreAllMocks();
	vi.unstubAllGlobals();
	setCsrfToken(null);
});

function answers(...responses: Array<{ ok: boolean; status?: number; body?: unknown }>) {
	for (const response of responses) {
		fetchMock.mockResolvedValueOnce({
			ok: response.ok,
			status: response.status ?? (response.ok ? 200 : 409),
			json: async () => response.body ?? {}
		});
	}
}

describe('reading what a backup holds', () => {
	it('takes the parts as measured so far, and that the server is measuring the rest', async () => {
		const parts = [
			{ name: 'covers', label: 'Uploaded covers', files: 2, bytes: 10, included: true },
			{ name: 'faces/detected', label: 'Detected', files: null, bytes: null, included: true }
		];
		answers({ ok: true, body: { parts, measuring: true } });
		const view = new Backup();

		await view.loadContents();

		expect(view.parts).toEqual(parts);
		expect(view.measuring).toBe(true);

		answers({ ok: false, status: 500 });
		await view.loadContents();
		expect(view.measuring, 'a failed read stops the re-reading').toBe(false);
	});
});

describe('reading the schedule', () => {
	it('takes what the server says', async () => {
		answers({ ok: true, body: SCHEDULE });
		const view = new Backup();

		await view.load();

		expect(view.keep).toBe(5);
		expect(view.folder).toBe('/media/nas/backups');
		expect(view.besideSiftData).toBe(false);
		expect(view.loaded).toBe(true);
		expect(view.working).toBeNull();
	});

	it('takes the whole-library work the server says is running, a save from elsewhere included', async () => {
		answers({ ok: true, body: { ...SCHEDULE, working: 'backup' } });
		const view = new Backup();

		await view.load();

		expect(view.working).toBe('backup');
	});

	it('does not claim backups are off when it could not ask', async () => {
		/* The one that matters. `loaded` staying false is what lets the screen say "Sift could
		   not read your backup settings" rather than drawing a form that says Never. */
		answers({ ok: false, status: 500 });
		const view = new Backup();

		await view.load();

		expect(view.loaded).toBe(false);
		expect(view.failure).toBeTruthy();
	});
});

describe('saving a backup now', () => {
	const FOLDER = 'C:\\Users\\somebody\\AppData\\Local\\Sift\\data\\backups';
	const LISTED = {
		name: 'sift-backup-0123456789ab-20260720-141500-0400-1.2.3-saved.zip',
		path: `${FOLDER}\\sift-backup-0123456789ab-20260720-141500-0400-1.2.3-saved.zip`,
		taken_at: 1784556900,
		size_bytes: 2048,
		saved: true
	};
	const SAVED = { ...LISTED, folder: FOLDER };
	const job = (state: string, extra: Record<string, unknown> = {}) => ({
		id: 'j1',
		state,
		progress: 0,
		created_at: 1784556899,
		...extra
	});
	const page = (...jobs: unknown[]) => ({ ok: true, body: { jobs, total: jobs.length } });

	afterEach(() => vi.useRealTimers());

	it('answers the press with the task, follows it from its counts, and keeps where it went', async () => {
		vi.useFakeTimers();
		const said = vi.spyOn(toasts, 'show');
		const view = new Backup();
		answers({ ok: true, status: 202, body: { job_id: 'j1' } });

		await view.exportNow();
		// The press has answered; its arc turns for the task, not for the request.
		expect(view.busy).toBe(false);
		expect(view.exporting).toBe(true);
		expect(String(fetchMock.mock.calls[0][0])).toContain('/backup/export');

		answers(page(job('running', { progress: 0.4 })));
		await vi.advanceTimersByTimeAsync(2000);
		expect(view.saving.fraction).toBe(0.4);

		answers(page(job('done')), page(job('done')), {
			ok: true,
			body: { backups: [LISTED], recycle_bin: false, folder: FOLDER }
		});
		await vi.advanceTimersByTimeAsync(2000);
		expect(view.exporting).toBe(false);
		expect(view.saved).toEqual(SAVED);
		// Said in a toast as well, which outlives the pane.
		expect(said).toHaveBeenCalledWith(`Saved a backup in ${FOLDER}`);
		// Nothing was downloaded: a copy for this device is its own press.
		expect(clickMock).not.toHaveBeenCalled();
		view.arrive();
		expect(view.saved).toBeNull();
	});

	it('says the task-s own sentence when the backup failed, and keeps nothing', async () => {
		vi.useFakeTimers();
		const said = vi.spyOn(toasts, 'show');
		const view = new Backup();
		answers({ ok: true, status: 202, body: { job_id: 'j1' } });
		await view.exportNow();

		const why = 'The copy of the library came out damaged, so it was not kept.';
		answers(page(job('failed', { error: why })), page(job('failed', { error: why })), {
			ok: true,
			body: { backups: [], recycle_bin: false, folder: FOLDER }
		});
		await vi.advanceTimersByTimeAsync(2000);

		expect(view.exporting).toBe(false);
		expect(view.saved).toBeNull();
		expect(said).toHaveBeenCalledWith(why, { tone: 'error' });
	});

	it('picks up a backup already running when the pane is opened again', async () => {
		fetchMock.mockImplementation(async (url: unknown) => ({
			ok: true,
			status: 200,
			json: async () => (String(url).includes('/jobs') ? { jobs: [job('running')], total: 1 } : {})
		}));
		const view = new Backup();

		view.arrive();
		await vi.waitFor(() => expect(view.exporting).toBe(true));
	});

	it('hands a copy to this device only when asked, by the name the list shows', () => {
		const view = new Backup();

		view.copyOf(SAVED.name);

		expect(clickMock).toHaveBeenCalledOnce();
		expect(copyAddress(SAVED.name)).toBe(`/api/backup/saved/${encodeURIComponent(SAVED.name)}`);
	});

	it('says the server-s own reason when it could not take one, and keeps nothing', async () => {
		answers({ ok: false, status: 409, body: { detail: 'A restore is running.' } });
		const said = vi.spyOn(toasts, 'show');
		const view = new Backup();

		await view.exportNow();

		expect(view.saved).toBeNull();
		expect(said).toHaveBeenCalledWith('A restore is running.', {
			tone: 'error',
			failure: expect.anything()
		});
	});
});

describe('saving the schedule', () => {
	it('reports back what the server stored rather than what was typed', async () => {
		/* The server is what decides: it may refuse a folder, and the screen has to show the
		   state that really took rather than the one somebody was in the middle of. */
		answers({ ok: true, body: { ...SCHEDULE, keep: 3, monthly: 12 } });
		const view = new Backup();
		view.keep = 99;
		view.monthly = 0;

		await view.saveSchedule();

		expect(view.keep).toBe(3);
		expect(view.monthly).toBe(12);
		/* Only what this pane draws: How often and the time of day are the task's rows on Tasks,
		   and a body without them keeps what is stored there. */
		const sent = JSON.parse(String(fetchMock.mock.calls[0][1].body));
		expect(Object.keys(sent).sort()).toEqual(['daily', 'folder', 'keep', 'monthly', 'weekly']);
		expect(sent.monthly).toBe(0);
		// Saved quietly, as every other setting is.
		expect(view.done).toBeNull();
	});

	it('saves a rule the moment it changes, each save carrying the values of its own moment', async () => {
		const nothing = { folder: '', readable: true, kept: [], going: [], going_bytes: 0 };
		answers(
			{ ok: true, body: { ...SCHEDULE, keep: 6 } },
			{ ok: true, body: { backups: [], recycle_bin: false } },
			{ ok: true, body: nothing },
			{ ok: true, body: { ...SCHEDULE, keep: 6, daily: 30 } },
			{ ok: true, body: { backups: [], recycle_bin: false } },
			{ ok: true, body: nothing }
		);
		const view = new Backup();
		view.keep = 5;

		const first = view.saveRules({ keep: 6 });
		const second = view.saveRules({ daily: 30 });
		await Promise.all([first, second]);

		const puts = fetchMock.mock.calls.filter(([, init]) => init?.method === 'PUT');
		const figures = { weekly: 4, monthly: 6, folder: '' };
		expect(puts.map(([, init]) => JSON.parse(String(init.body)))).toEqual([
			{ keep: 6, daily: 7, ...figures },
			{ keep: 6, daily: 30, ...figures }
		]);
		expect(view.daily).toBe(30);
	});

	it('says the refusal in the server-s words and goes back to what is stored', async () => {
		answers(
			{ ok: false, status: 409, body: { detail: 'Sift cannot write to that folder.' } },
			{ ok: true, body: SCHEDULE }
		);
		const said = vi.spyOn(toasts, 'show');
		const view = new Backup();

		await view.saveRules({ folder: 'Z:\\nowhere' });

		expect(said).toHaveBeenCalledWith('Sift cannot write to that folder.', {
			tone: 'error',
			failure: expect.anything()
		});
		expect(view.folder).toBe(SCHEDULE.folder);
		expect(view.done).toBeNull();
	});
});

describe('restoring', () => {
	it('sends the file and then re-reads the schedule from the restored install', async () => {
		answers(
			{ ok: true, body: { app_version: '1.2.3', created_at: 1_700_000_000 } },
			{ ok: true, body: SCHEDULE }
		);
		const view = new Backup();

		await view.restore(new File(['a database'], 'backup.sqlite3'));

		expect(fetchMock.mock.calls[0][1].body).toBeInstanceOf(FormData);
		expect(view.done).toContain('Scan your folders again');
		// The settings shown afterwards are the restored install's, not the ones from before.
		expect(view.folder).toBe('/media/nas/backups');
	});

	it('passes on the server refusal for a backup from a newer Sift', async () => {
		answers({
			ok: false,
			status: 422,
			body: { detail: 'This backup was made by a newer version of Sift than the one running.' }
		});
		const view = new Backup();

		await view.restore(new File(['a database'], 'backup.sqlite3'));

		expect(view.problem).toContain('newer version of Sift');
		expect(view.done).toBeNull();
	});
});

describe('the backups no rule deletes', () => {
	const LISTED = {
		backups: [{ name: 'sift-backup-20260918-030012-0.1.198.zip', taken_at: 1, size_bytes: 9 }],
		recycle_bin: true
	};

	it('reads the list and what a Delete does', async () => {
		answers({ ok: true, body: LISTED });
		const view = new Backup();

		await view.loadUnmarked();

		expect(String(fetchMock.mock.calls[0][0])).toContain('/backup/unmarked');
		expect(view.unmarked).toEqual(LISTED.backups);
		expect(view.recycleBin).toBe(true);
	});

	it('deletes one by its name and takes the list the server answers', async () => {
		answers({ ok: true, body: LISTED }, { ok: true, body: { backups: [], recycle_bin: true } });
		const view = new Backup();
		await view.loadUnmarked();

		await view.deleteUnmarked(LISTED.backups[0].name);

		const [path, init] = fetchMock.mock.calls[1];
		expect(String(path)).toContain('/backup/unmarked/sift-backup-20260918-030012-0.1.198.zip');
		expect(init.method).toBe('DELETE');
		expect(view.unmarked).toEqual([]);
		expect(view.done).toBe('sift-backup-20260918-030012-0.1.198.zip is in the Recycle Bin.');
	});

	it('says what the server said when the backup is not there any more', async () => {
		answers({
			ok: false,
			status: 404,
			body: { detail: "That backup isn't in the backup folder any more." }
		});
		const view = new Backup();

		await view.deleteUnmarked('sift-backup-20260918-030012-0.1.198.zip');

		expect(view.problem).toBe("That backup isn't in the backup folder any more.");
		expect(view.done).toBeNull();
	});
});

describe('lowering a kept figure', () => {
	const going = [
		{ name: 'sift-backup-b.zip', taken_at: 1_700_000_000, size_bytes: 300, reason: null },
		{ name: 'sift-backup-a.zip', taken_at: 1_699_900_000, size_bytes: 200, reason: null }
	];
	const preview = { folder: 'D:\\backups', readable: true, kept: [], going, going_bytes: 500 };
	const methods = () =>
		fetchMock.mock.calls.map(([url, init]) => `${init?.method ?? 'GET'} ${url}`);

	it('lists what it would delete and saves nothing until the press', async () => {
		answers({ ok: true, body: preview });
		const view = new Backup();

		await view.changeFigure('daily', 2);

		expect(view.pending).toEqual({ daily: 2, weekly: 4, monthly: 6, keep: 1 });
		expect(view.preview?.going).toHaveLength(2);
		expect(view.daily).toBe(7);
		expect(methods()).toEqual([expect.stringMatching(/^GET .*\/backup\/kept\?/)]);
		expect(String(fetchMock.mock.calls[0][0])).toContain('daily=2');

		answers(
			{ ok: true, body: { ...preview, going: [], going_bytes: 0 } },
			{ ok: true, body: { ...SCHEDULE } }
		);
		await view.deleteListed();
		const press = fetchMock.mock.calls[1];
		expect(press[1].method).toBe('POST');
		expect(JSON.parse(String(press[1].body))).toEqual({
			daily: 2,
			weekly: 4,
			monthly: 6,
			keep: 1,
			going: ['sift-backup-b.zip', 'sift-backup-a.zip']
		});
		expect(view.pending).toBeNull();
		expect(view.daily).toBe(2);
		expect(view.done).toBe('Deleted 2 older backups, 500 B in all.');
	});

	it('names the one backup it deleted by its day', async () => {
		const one = { ...preview, going: going.slice(0, 1), going_bytes: 300 };
		answers({ ok: true, body: one });
		const view = new Backup();
		await view.changeFigure('daily', 2);
		answers(
			{ ok: true, body: { ...preview, going: [], going_bytes: 0 } },
			{ ok: true, body: { ...SCHEDULE } }
		);
		await view.deleteListed();
		expect(view.done).toMatch(/^Deleted the backup from .*2023.*, 300 B\.$/);
	});

	it('is saved at once when nothing would go', async () => {
		answers(
			{ ok: true, body: { ...preview, going: [], going_bytes: 0 } },
			{ ok: true, body: { ...SCHEDULE, weekly: 1 } }
		);
		const view = new Backup();

		await view.changeFigure('weekly', 1);

		expect(view.pending).toBeNull();
		expect(methods()[1]).toMatch(/^PUT .*\/backup\/schedule/);
	});

	it('raised, is saved at once without asking what would go', async () => {
		answers({ ok: true, body: { ...SCHEDULE, monthly: 12 } });
		const view = new Backup();

		await view.changeFigure('monthly', 12);

		expect(methods()[0]).toMatch(/^PUT .*\/backup\/schedule/);
		expect(view.pending).toBeNull();
		expect(view.monthly).toBe(12);
	});

	it('cancelled, goes back to the saved figures having deleted nothing', async () => {
		answers({ ok: true, body: preview });
		const view = new Backup();
		await view.changeFigure('daily', 1);
		view.dropPending();

		expect(view.pending).toBeNull();
		expect(view.preview).toBeNull();
		expect(methods().every((one) => one.startsWith('GET'))).toBe(true);
	});
});
