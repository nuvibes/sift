/* The panes about the computer Sift runs on, as a phone gets them: a few facts read from the
 * server and the line saying where they are changed, with none of the settings under it. */
import { flushSync, mount, tick, unmount } from 'svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('$app/state', () => ({
	page: { url: new URL('http://localhost/more'), state: {}, params: {} }
}));

const { api } = await import('$lib/api/client');
const { session } = await import('$lib/shell/session.svelte');
const { phoneWidth } = await import('$lib/components/common/phone-width.svelte');
const { READ_ONLY_NOTE } = await import('./read-only');
const { onRecord } = await import('$lib/shell/when');
const { revealSetting } = await import('./settings-anchor.svelte');
const { toasts } = await import('$lib/shell/toasts.svelte');
const SettingsPane = (await import('./SettingsPane.svelte')).default;

let answers: Record<string, unknown>;
let drawn: ReturnType<typeof mount> | undefined;

const SCHEDULE = { daily: 7, weekly: 4, monthly: 6, keep: 1, folder: 'E:\\Backups' };
const LEFT = { noun: 'file', nouns: 'files', detail: '', lost: '' };
const KEEP_DAYS = { key: 'quarantine.keep_days', label: 'Keep quarantined files', unit: 'days' };

beforeEach(() => {
	answers = { '/tasks': { tasks: [], quiet_hours: null } };
	session.viewer = { id: 'one', role: 'admin', username: 'wren' } as typeof session.viewer;
	phoneWidth.yes = true;
	vi.spyOn(api, 'get').mockImplementation(async (path: string) => {
		if (path in answers) return structuredClone(answers[path]) as never;
		throw new Error('offline');
	});
	vi.stubGlobal(
		'fetch',
		vi.fn(async () => Response.json({ loop: { worst_lag_seconds: 0, held_count: 0 } }))
	);
});

afterEach(async () => {
	if (drawn) await unmount(drawn);
	drawn = undefined;
	phoneWidth.yes = false;
	session.viewer = undefined;
	vi.restoreAllMocks();
	vi.unstubAllGlobals();
	document.body.innerHTML = '';
});

async function open(section: string): Promise<void> {
	drawn = mount(SettingsPane, { target: document.body, props: { section } });
	for (let turn = 0; turn < 20; turn += 1) await tick();
	flushSync();
}

/** Each fact as "name: value". */
const facts = () =>
	[...document.querySelectorAll('.readings > div')].map(
		(row) => `${row.querySelector('dt')?.textContent}: ${row.querySelector('dd')?.textContent}`
	);

const nothingToPress = () => {
	expect(document.body.textContent).toContain(READ_ONLY_NOTE);
	expect(document.querySelectorAll('.ruled-row, fieldset')).toHaveLength(0);
};

describe('Backup and restore', () => {
	it('says when a backup is saved, where, and the newest there is', async () => {
		answers['/backup/schedule'] = SCHEDULE;
		answers['/backup/kept'] = {
			readable: true,
			kept: [{ name: 'a.zip', taken_at: 1_760_000_000, size_bytes: 1 }],
			going: []
		};
		answers['/tasks'] = {
			quiet_hours: null,
			tasks: [{ id: 'backup', when: 'daily', whens: [{ value: 'daily', label: 'Every day' }] }]
		};
		await open('backup');
		await vi.waitFor(() =>
			expect(facts()).toEqual([
				'When to run: Every day',
				'Backup folder: E:\\Backups',
				`Newest backup: ${onRecord(1_760_000_000)}`
			])
		);
		expect(document.body.textContent).toContain('not your media files');
		nothingToPress();
	});

	it("names Sift's own folder, and says there is no backup yet", async () => {
		answers['/backup/schedule'] = { ...SCHEDULE, folder: '' };
		answers['/backup/kept'] = { readable: true, kept: [], going: [] };
		await open('backup');
		await vi.waitFor(() => expect(facts()).toContain("Backup folder: Sift's own folder"));
		expect(document.body.textContent).toContain('There are no automatic backups');
	});
});

describe('Maintenance', () => {
	it('says what there is to delete, and how long quarantined files are kept', async () => {
		answers['/tidy'] = {
			leftovers: [
				{ ...LEFT, name: 'a', title: 'Old thumbnails', count: 4, frees_bytes: 2048 },
				{ ...LEFT, name: 'b', title: 'Old records', count: 1 },
				{ ...LEFT, name: 'c', title: 'Old previews', count: 0 }
			]
		};
		answers['/settings'] = {
			sections: [{ name: 'Maintenance', settings: [{ ...KEEP_DAYS, value: 30 }] }]
		};
		await open('maintenance');
		await vi.waitFor(() => expect(facts()).toHaveLength(3));
		expect(facts()[0]).toMatch(/^Old thumbnails: 4 files, .+ to free$/);
		expect(facts().slice(1)).toEqual(['Old records: 1 file', 'Keep quarantined files: 30 days']);
		nothingToPress();
	});

	it('says there is nothing to delete, or that it could not look', async () => {
		answers['/tidy'] = { leftovers: [] };
		await open('maintenance');
		await vi.waitFor(() => expect(document.body.textContent).toContain('Nothing to delete.'));
		await unmount(drawn!);
		delete answers['/tidy'];
		await open('maintenance');
		await vi.waitFor(() =>
			expect(document.body.textContent).toContain("Couldn't check for leftover files.")
		);
	});
});

describe('Performance', () => {
	const HARDWARE = { cpu_model: 'Ryzen 7', installed_ram_bytes: 32 * 1024 ** 3, gpu_cards: [] };

	it.each([
		[{ ...HARDWARE, gpu_cards: [{ name: 'RTX 4070' }] }, 'GPU: RTX 4070'],
		[{ ...HARDWARE, gpu_cards: [{ name: null }] }, "GPU: A GPU that doesn't report its model"],
		[{ ...HARDWARE, cuda: true }, "GPU: Found, but the GPU doesn't report its model"],
		[HARDWARE, 'GPU: None Sift can use']
	])('says what Sift runs on (%#)', async (hardware, gpu) => {
		answers['/performance/hardware'] = hardware;
		await open('performance');
		await vi.waitFor(() => expect(facts()).toEqual(['CPU: Ryzen 7', 'Memory: 32 GB', gpu]));
		nothingToPress();
	});

	it('says what is not known as unknown, and draws no computer it cannot read', async () => {
		answers['/performance/hardware'] = { cpu_model: null, total_ram_bytes: 0 };
		await open('performance');
		await vi.waitFor(() =>
			expect(facts().slice(0, 2)).toEqual(['CPU: Unknown', 'Memory: Unknown'])
		);
		await unmount(drawn!);
		delete answers['/performance/hardware'];
		await open('performance');
		expect(facts()).toEqual([]);
	});
});

it('answers a link to one of the settings left out with where it is changed', async () => {
	const show = vi.spyOn(toasts, 'show').mockImplementation(() => undefined as never);
	await open('performance');
	void revealSetting('performance.worker_count');
	await vi.waitFor(() => expect(show).toHaveBeenCalled(), { timeout: 8000 });
	expect(JSON.stringify(show.mock.calls[0])).toContain(READ_ONLY_NOTE);
});
