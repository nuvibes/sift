/* The panes about the computer Sift runs on, at a phone's width: every setting and press a wide
 * window draws is drawn there too, and can be pressed. */
import { choreOf, held, pageOf } from '$lib/jobs/testing-records';
import { imports } from '$lib/library/imports.svelte';
import { flushSync, mount, tick, unmount } from 'svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('$app/state', () => ({
	page: { url: new URL('http://localhost/more'), state: {}, params: {} }
}));

const { api } = await import('$lib/api/client');
const { session } = await import('$lib/shell/session.svelte');
const { phoneWidth } = await import('$lib/components/common/phone-width.svelte');
const SettingsPane = (await import('./SettingsPane.svelte')).default;

let answers: Record<string, unknown>;
let drawn: ReturnType<typeof mount> | undefined;
/* The settings are read once for each account, so every test is somebody else. */
let visits = 0;

beforeEach(() => {
	answers = { '/tasks': { tasks: [], quiet_hours: null } };
	visits += 1;
	session.viewer = { id: `${visits}`, role: 'admin', username: 'wren' } as typeof session.viewer;
	vi.spyOn(api, 'get').mockImplementation(async (path: string) => {
		if (path in answers) return structuredClone(answers[path]) as never;
		throw new Error('offline');
	});
	vi.stubGlobal(
		'fetch',
		vi.fn(async () => Response.json({ loop: { worst_lag_seconds: 0, held_count: 0 } }))
	);
});

async function close(): Promise<void> {
	if (drawn) await unmount(drawn);
	drawn = undefined;
	document.body.innerHTML = '';
}

afterEach(async () => {
	await close();
	phoneWidth.yes = false;
	session.viewer = undefined;
	vi.restoreAllMocks();
	vi.unstubAllGlobals();
});

const CONTROLS = 'button, input, select, textarea, a[href]';

/** What a control is called: its own name, or the name of the row it stands in. */
function nameOf(control: Element): string {
	const said = control.getAttribute('aria-label') ?? control.textContent;
	const row = control.closest('.ruled-row')?.querySelector('.name')?.textContent;
	// A glyph is a letter of the icon font's own.
	return (said?.replace(/\p{Co}/gu, '').trim() || row?.trim() || control.id).replace(/\s+/g, ' ');
}

/* The press that unfolds more to read is a summary in a wide window, and a row's path is copied. */
const NOT_A_SETTING = ['More about this', 'Copy settings path'];

/** Every control on the pane that is not switched off. */
const controls = (): string[] =>
	[...document.querySelectorAll(CONTROLS)]
		.filter((one) => !one.matches(':disabled') && !NOT_A_SETTING.includes(nameOf(one)))
		.map(nameOf);

/** The names of the settings rows, in order. */
const rows = (): string[] =>
	[...document.querySelectorAll('.ruled-row .name')].map((one) => one.textContent?.trim() ?? '');

async function open(section: string, wide: boolean): Promise<void> {
	await close();
	phoneWidth.yes = !wide;
	drawn = mount(SettingsPane, { target: document.body, props: { section } });
	for (let turn = 0; turn < 40; turn += 1) await tick();
	await new Promise((settled) => setTimeout(settled, 0));
	flushSync();
}

/** The pane at a phone's width, once it is seen to hold what it holds in a wide window. */
async function sameOnAPhone(section: string): Promise<{ rows: string[]; controls: string[] }> {
	await open(section, true);
	const wide = { rows: rows(), controls: controls() };
	await open(section, false);
	expect({ rows: rows(), controls: controls() }).toEqual(wide);
	expect(document.querySelector('fieldset:disabled')).toBeNull();
	return wide;
}

const setting = (key: string, label: string, value: unknown, more: object = {}) => ({
	key,
	label,
	value,
	default: value,
	scope: 'app',
	...more
});

describe('Performance', () => {
	it('keeps every setting and press on a phone', async () => {
		answers['/settings'] = {
			sections: [
				{
					name: 'Performance',
					settings: [
						setting('performance.worker_count', 'How many tasks run', 0),
						setting('performance.step_back_while_used', 'Use less while you work', true),
						setting('performance.step_back_share', 'Usage in eco mode', 25, { unit: '%' }),
						setting('performance.suggest_models', 'Suggest the models', true)
					]
				}
			]
		};
		answers['/performance/hardware'] = {
			cpu_model: 'A processor',
			cpu_count: 8,
			total_ram_bytes: 32 * 1024 ** 3,
			gpu_cards: [],
			transcode_encoders: [],
			warnings: []
		};
		answers['/performance/accelerator'] = {
			installed: true,
			supported: true,
			already_capable: false,
			download_bytes: 1_300_000_000,
			job_id: null
		};
		answers['/performance/self-test'] = {
			running: false,
			finished: true,
			measured: true,
			rounds: 5,
			whole_seconds: 299,
			whole_timed: true,
			notes: [],
			warnings: [],
			card: null,
			models: [],
			measurement: { cores: 8, levels: [], failed: null, decode: null, storages: [] },
			recommendations: [
				{
					key: 'performance.worker_count',
					label: 'How many tasks run',
					current: 4,
					suggested: 8,
					reason: 'Measured here.',
					differs: true,
					sure: true
				}
			]
		};
		const same = await sameOnAPhone('performance');
		expect(same.controls).toEqual(
			expect.arrayContaining([
				'Edit concurrency',
				'Use less while you work',
				'Usage in eco mode',
				'Run the benchmark again',
				'Use the measured number',
				'Copy these details',
				'Run the test',
				'Suggest the models',
				'Delete'
			])
		);
	});

	it('stops a benchmark on a phone while it runs', async () => {
		answers['/performance/self-test'] = {
			running: true,
			job_id: 'job-1',
			finished: false,
			measured: false,
			rounds: 5,
			whole_seconds: 299,
			whole_timed: true,
			notes: [],
			warnings: [],
			models: [],
			recommendations: []
		};
		const post = vi.spyOn(api, 'post').mockResolvedValue(undefined as never);
		await open('performance', false);
		const cancel = [...document.querySelectorAll('button')].find((one) => nameOf(one) === 'Cancel');
		cancel?.click();
		expect(post).toHaveBeenCalledExactlyOnceWith('/jobs/job-1/cancel');
	});
});

describe('Backup and restore', () => {
	it('keeps every setting and press on a phone', async () => {
		answers['/settings'] = {
			sections: [
				{
					name: 'Backup',
					settings: [
						setting('backup.include_detected_faces', 'Include detected faces', false),
						setting('backup.every_days', 'How often', 1, { minimum: 1, maximum: 90 }),
						setting('backup.keep_daily', 'Daily backups kept', 7, { minimum: 1, maximum: 60 }),
						setting('backup.keep_weekly', 'Weekly backups kept', 4, { minimum: 0, maximum: 60 }),
						setting('backup.keep_monthly', 'Monthly backups kept', 6, { minimum: 0, maximum: 60 }),
						setting('backup.keep', 'Newest backups always kept', 1, { minimum: 1, maximum: 60 }),
						setting('backup.folder', 'Backup folder', 'E:\\Backups')
					]
				}
			]
		};
		answers['/backup/schedule'] = {
			daily: 7,
			weekly: 4,
			monthly: 6,
			keep: 1,
			folder: 'E:\\Backups'
		};
		answers['/backup/contents'] = { parts: [], measuring: false };
		answers['/backup/kept'] = { readable: true, kept: [], going: [], going_bytes: 0 };
		answers['/backup/unmarked'] = {
			backups: [{ name: 'by-hand.zip', taken_at: 1_760_000_000, size_bytes: 2048 }],
			recycle_bin: true,
			folder: 'E:\\Backups'
		};
		answers['/libraries'] = { can_switch: true, folder: 'C:\\Libraries', libraries: [] };
		const waits = { ...held('quiet_hours', { opens: '23:00' }), waiting: 1 };
		imports.hold(pageOf({}, [choreOf('backup_run', 'Backups', waits)]), imports.sent());
		answers['/tasks'] = {
			quiet_hours: null,
			tasks: [
				{
					id: 'backup',
					title: 'Back up the library',
					when: 'daily',
					whens: [
						{ value: 'daily', label: 'Every day' },
						{ value: 'manual', label: 'Only when you click Run now' }
					],
					when_key: 'tasks.backup.when',
					drawn_keys: ['backup.every_days'],
					setting_keys: ['backup.every_days'],
					cadence: 'Every day',
					running: false,
					waiting: 0,
					held: 0,
					last: null,
					next_run: null,
					rows: [{ key: 'backup_run', parts: [] }],
					record: null,
					off: null
				}
			]
		};
		const same = await sameOnAPhone('backup');
		expect(same.rows).toEqual(
			expect.arrayContaining([
				'Include detected faces',
				'When to run',
				'How often',
				'Daily backups kept',
				'Weekly backups kept',
				'Monthly backups kept',
				'Newest backups always kept',
				'Backup folder'
			])
		);
		expect(same.controls.join('\n')).toMatch(/^Delete/m);
	});
});

describe('Maintenance', () => {
	it('keeps every setting and press on a phone', async () => {
		const left = { noun: 'file', nouns: 'files', detail: 'Left behind.', lost: '' };
		answers['/settings'] = {
			sections: [
				{
					name: 'Maintenance',
					settings: [
						setting('quarantine.keep_days', 'Delete quarantined files after', 30, {
							minimum: 0,
							maximum: 3650,
							unit: 'days'
						})
					]
				}
			]
		};
		answers['/tidy'] = {
			leftovers: [
				{ ...left, name: 'a', title: 'Old thumbnails', count: 4, frees_bytes: 2048 },
				{ ...left, name: 'b', title: 'Old previews', count: 0 }
			]
		};
		answers['/jobs/rebuild-thumbnails'] = { queued: 0, total: 3 };
		answers['/jobs/rebuild-previews'] = { queued: 0, total: 3 };
		answers['/jobs'] = { jobs: [] };
		const same = await sameOnAPhone('maintenance');
		expect(same.rows).toEqual([
			'Optimize the database',
			'Generate all thumbnails again',
			'Generate all hover previews again',
			'Count thumbnails and previews on disk',
			'Old thumbnails',
			'Old previews',
			'Delete quarantined files after'
		]);
		expect(same.controls).toContain('Delete quarantined files after');
	});
});
