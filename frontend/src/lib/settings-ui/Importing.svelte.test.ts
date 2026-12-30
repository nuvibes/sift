/* Import tasks: what happens to a file as it arrives, and what is missing from the files here. */

import { held, noEnd, pageOf, passOf, range, record } from '$lib/jobs/testing-records';
import type { TaskRecord } from '$lib/jobs/standing';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { applyStyles, removeStyles } from '$lib/design/testing-styles';
import taskWhenSource from './TaskWhen.svelte?raw';
import importingSource from './Importing.svelte?raw';
import { words as wordsOn } from '$lib/design/testing.svelte';
import { flushSync, mount, tick, unmount } from 'svelte';

import type { SettingEntry } from '$lib/settings-ui/settings';
import type { BuildRow, BuildSheet } from '$lib/library/importing';
import { taskList, type TaskView } from '$lib/jobs/tasks.svelte';
import type { components } from '$lib/api/schema';
import { sayWindow } from '$lib/shell/when';
import { jobChanges } from '$lib/library/changes.svelte';
import { imports } from '$lib/library/imports.svelte';

const mocks = vi.hoisted(() => ({
	fetchSettings: vi.fn(),
	saveSettings: vi.fn(),
	fetchBuildSheet: vi.fn(),
	retryBuild: vi.fn(),
	fetchFolderAnswers: vi.fn(),
	foldersOutOfReach: vi.fn(),
	get: vi.fn(),
	post: vi.fn(),
	show: vi.fn(),
	showSection: vi.fn()
}));

vi.mock('$lib/settings-ui/settings-view', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/settings-ui/settings-view')>()),
	showSettingsSection: mocks.showSection
}));

vi.mock('$lib/settings-ui/settings', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/settings-ui/settings')>()),
	fetchSettings: mocks.fetchSettings,
	saveSettings: mocks.saveSettings
}));

vi.mock('$lib/library/importing', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/library/importing')>()),
	fetchBuildSheet: mocks.fetchBuildSheet,
	retryBuild: mocks.retryBuild,
	fetchFolderAnswers: mocks.fetchFolderAnswers,
	foldersOutOfReach: mocks.foldersOutOfReach
}));

/* The task list the stages' rows are drawn from. */
vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get: mocks.get, post: mocks.post }
}));

vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: mocks.show } }));

/* The three recognition switches on Identify's page are their own component, proved beside it;
   here it stands in as nothing, so its status reads do not need answering. */
vi.mock('./RecognitionSection.svelte', () => ({ default: () => {} }));

import Importing from './Importing.svelte';
import DrilldownPage from './DrilldownPage.svelte';
import { drilldown } from './drilldown.svelte';

function row(key: string, label: string, over: Partial<BuildRow> = {}): BuildRow {
	return {
		key,
		label,
		help: label,
		switched_on: true,
		files: 0,
		seconds_per_file: null,
		cannot: 0,
		...over
	};
}

function sheet(over: Partial<BuildSheet> = {}): BuildSheet {
	return {
		rows: [],
		files: 0,
		identifying: 0,
		unread: 0,
		running: false,
		night_start: '23:00',
		measure_first: false,
		measuring: false,
		...over
	};
}

function setting(key: string, over: Partial<SettingEntry> = {}): SettingEntry {
	return { key, value: true, default: true, label: key, ...over };
}

/* Each stage's rows on Activity, as the server names them. */
const ROWS: Record<string, TaskView['rows']> = {
	scan: [{ key: 'scan', parts: [] }],
	generate: [
		{ key: 'generate', parts: [] },
		{ key: 'fingerprint', parts: ['fingerprint_file'] }
	],
	identify: [
		{ key: 'identify', parts: [] },
		{ key: 'semantic', parts: [] }
	]
};

const LABELS: Record<string, string> = {
	scan: 'Scan',
	generate: 'Generate',
	fingerprint: 'Fingerprint',
	identify: 'Identify',
	semantic: 'Smart Search'
};

/** Activity's page with these passes as they stand, and the rest at rest. */
function standing(records: Record<string, TaskRecord>): void {
	const page = pageOf(
		Object.fromEntries(
			Object.entries(LABELS).map(([key, label]) => [key, passOf(label, records[key] ?? record())])
		)
	);
	mocks.get.mockImplementation(async (url: string) => (url === '/jobs' ? page : AT_REST));
	imports.hold(page, imports.sent());
	flushSync();
}

/** The passes at rest, with files they gave up on. */
function refusing({ meaning, faces, ...rest }: Record<string, number>): void {
	standing({
		generate: record({ refused: rest }),
		identify: record({ refused: faces ? { faces } : {} }),
		semantic: record({ refused: meaning ? { meaning } : {} })
	});
}

/** One task row, as `/api/tasks` sends it. */
function taskRow(id: string, over: Partial<TaskView> = {}): TaskView {
	return {
		id,
		title: `Task ${id}`,
		unit: 'file',
		units: 'files',
		parts: [],
		locations: false,
		dry: false,
		dry_run: null,
		dry_running: false,
		explain: `What ${id} does.`,
		when_help: '',
		when: 'quiet',
		when_key: `tasks.${id}.when`,
		whens: [
			{ value: 'work', label: 'As soon as there is work' },
			{ value: 'quiet', label: 'In quiet hours' },
			{ value: 'press', label: 'Only when you press Run now' }
		],
		on: true,
		cadence: 'In quiet hours',
		setting_keys: [],
		drawn_keys: [],
		set_in: id === 'smart-search' ? 'semantic' : id,
		last: null,
		next_run: null,
		rows: ROWS[id] ?? [],
		record: ROWS[id] ? null : record(),
		press: 'Run now',
		reads: [],
		off: null,
		...over
	};
}

const TASKS = [
	'scan',
	'generate',
	'identify',
	'suggestions',
	'duplicates',
	'music',
	'faces',
	'smart-search',
	'watermarks'
];

/** The Tasks page with nothing running or queued. */
const AT_REST = {
	quiet_hours: { starts: '23:00', ends: '07:00', open: false, opens_at: 0, closes_at: null },
	keep_awake: true,
	awake_now: false,
	tasks: TASKS.map((id) => taskRow(id))
};

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

beforeEach(() => {
	vi.clearAllMocks();
	mocks.fetchSettings.mockResolvedValue([
		{ name: 'Importing', settings: [setting('photo_sets.from_folders')] }
	]);
	mocks.saveSettings.mockResolvedValue(undefined);
	mocks.fetchBuildSheet.mockResolvedValue(sheet());
	mocks.retryBuild.mockResolvedValue({ forgotten: 0 });
	mocks.fetchFolderAnswers.mockResolvedValue({ folders: [] });
	mocks.foldersOutOfReach.mockResolvedValue([]);
	standing({});
	host = document.createElement('div');
	document.body.append(host);
});

afterEach(async () => {
	// The task list is module state too: the next test's rows are at rest until it says otherwise.
	mocks.get.mockResolvedValue(AT_REST);
	await taskList.load();
	if (drawn) unmount(drawn);
	drawn = null;
	host?.remove();
	/* The open sub-page is MODULE state and outlives the host it was drawn in, so the next test
	   would start with the last one's page already up. */
	drilldown.close();
});

async function draw(): Promise<void> {
	drawn = mount(Importing, { target: host }) as Record<string, unknown>;
	flushSync();
	// One tick per awaited request in `load`, and one more for the render that follows the last of
	// them.
	await tick();
	await tick();
	await tick();
	flushSync();
}

/* Found by the id each stage's row carries (its task's When) rather than by its words, so a
   change of wording is not a change of what is being tested. */
function rowOf(id: string): HTMLElement {
	const row = host.querySelector<HTMLElement>(`[id="${id}"]`);
	if (row === null) throw new Error(`no row called ${id}`);
	return row;
}

const stageRow = (stage: string): HTMLElement => rowOf(`tasks.${stage}.when`);

/** What a stage's foot says of its rows, a line apiece: the row's name where it has several, its
 * state and its work. */
async function linesOf(stage: string): Promise<string[]> {
	await vi.waitFor(() => expect(stageRow(stage).querySelector('.badge')).not.toBeNull());
	const row = stageRow(stage);
	const several = [...row.querySelectorAll('.row-of')];
	const said = (one: Element) =>
		[
			...one.querySelectorAll(
				'.row-name, [data-fact]:not([data-fact="when"]) .word, [data-fact="work"]'
			)
		]
			.map((part) => wordsOn(part))
			.join(' | ');
	return several.length ? several.map(said) : [said(row)];
}

const GENERATE = 'generate';
const IDENTIFY = 'identify';

it("says what could not be generated on the stage row's own foot line, never loose between rows", async () => {
	/* A sentence dropped between two rows would leave the next row with no line above it; as the
	   row's foot it sits under the row's help, inside the row, and the line rule holds. */
	mocks.fetchBuildSheet.mockResolvedValue(
		sheet({ files: 40, rows: [row('thumbnails', 'Thumbnails', { files: 0, cannot: 2 })] })
	);
	refusing({ thumbnails: 2 });

	await draw();

	expect(await linesOf(GENERATE), 'a state beside them').toContain('Generate | Up to date');
	const foot = stageRow('generate').querySelector('.foot');
	expect(foot?.textContent).toContain('2');
	expect(foot?.textContent).toContain('thumbnails');
	expect(document.querySelector('.gave-up')).toBeNull();
});

const working = (over: Parameters<typeof record>[0] = {}) =>
	record({ state: 'working', running: 1, left: { queued: 33 }, ...over });

it("says each of a stage's rows as Activity draws it, and no sum of them", async () => {
	/* Smart Search at work and faces waiting for a press: one card said "In progress, 454 files
	   queued" beside a row's "530 files left". */
	standing({
		identify: record({ left: { on_request: 530 }, done: 12_000, total: 12_530 }),
		semantic: working({
			left: { queued: 454 },
			done: 12_000,
			total: 12_454,
			ends: range(600, 1200)
		})
	});
	await draw();
	expect(await linesOf(IDENTIFY)).toEqual([
		'Identify | 530 files left',
		`Smart Search | In progress | 12,000 of 12,454 files, ${sayWindow(600, 1200)}`
	]);
});

it.each(['scan', 'generate', 'identify'])(
	'reads Paused with no time while %s is paused, and In progress with one after Resume',
	async (stage) => {
		standing({ [stage]: held('paused') });
		await draw();
		expect((await linesOf(stage))[0]).toMatch(/Paused$/);

		standing({ [stage]: working({ done: 7, total: 40, ends: range(600, 1500) }) });
		expect((await linesOf(stage))[0]).toMatch(
			new RegExp(`In progress \\| 7 of 40 files, ${sayWindow(600, 1500)}$`)
		);
	}
);

it('with no run going, says what a run over what waits would take', async () => {
	standing({ scan: record({ left: { on_request: 90000 }, would_take: range(64800, 86400) }) });
	await draw();
	expect(await linesOf('scan')).toEqual(['90,000 files left | A run takes about 18 to 24 hours.']);
});

it('says Calculating, and what for, while the stage cannot say a range', async () => {
	standing({ scan: working({ done: 0, total: 40, ends: noEnd('first_files') }) });
	await draw();
	expect(await linesOf('scan')).toEqual([
		'In progress | 0 of 40 files. Calculating: waiting for the first files to finish'
	]);
});

it("names each stage's Edit by its stage, so they are not all just Edit", async () => {
	await draw();
	await vi.waitFor(() => expect(stageRow('identify').querySelector('.facts')).not.toBeNull());

	const names = [...host.querySelectorAll('button')]
		.filter((one) => wordsOn(one) === 'Edit')
		.map((one) => one.getAttribute('aria-label'));
	expect(names).toEqual(['Edit Scan', 'Edit Generate', 'Edit Identify']);
});

it('says a state on every card at rest, beside files that failed too', async () => {
	standing({ generate: record({ refused: { thumbnails: 14 }, done: 40, total: 40 }) });
	mocks.fetchBuildSheet.mockResolvedValue(sheet({ rows: [row('thumbnails', 'Thumbnails')] }));
	await draw();
	expect(await linesOf('scan')).toEqual(['Up to date']);
	expect(await linesOf(GENERATE)).toEqual(['Generate | Up to date', 'Fingerprint | Up to date']);
	expect(await linesOf(IDENTIFY)).toEqual(['Identify | Up to date', 'Smart Search | Up to date']);
	expect(stageRow(GENERATE).textContent).toContain('14 files failed');
});

it('names the library folders a scan cannot reach, as a way to Folders', async () => {
	standing({});
	mocks.foldersOutOfReach.mockResolvedValue([
		{ id: 'r1', name: 'Holidays' },
		{ id: 'r2', name: 'Archive' }
	]);

	await draw();

	const note = await vi.waitFor(() => {
		const found = host.querySelector('[data-count="scan"]');
		expect(found).not.toBeNull();
		return found!;
	});
	expect(wordsOn(note)).toBe("Sift can't reach Holidays and Archive.");
	expect(note.querySelector('a')?.getAttribute('href')).toBe('/settings/library');
});

it("draws each stage as its task's row, its Edit before Run now and the When said on the foot", async () => {
	/* One place for a stage: what it does behind Edit, starting it and when it runs beside. */
	await draw();
	for (const stage of ['scan', 'generate', 'identify']) {
		const when = await vi.waitFor(() => {
			const found = stageRow(stage).querySelector('[data-fact="when"]');
			expect(found, stage).not.toBeNull();
			return found!;
		});
		expect(when.textContent?.trim()).toBe('In quiet hours (11 PM to 7 AM)');
		const presses = [...stageRow(stage).querySelectorAll('.when button')].map((one) =>
			wordsOn(one)
		);
		expect(presses.slice(0, 2), stage).toEqual(['Edit', 'Run now']);
		expect(stageRow(stage).querySelector(`[id="importing.${stage}-settings"]`)).not.toBeNull();
	}
	expect(host.querySelector('[id="tasks.stages"]')).not.toBeNull();
	expect(host.textContent).not.toContain('chosen on');
	expect(host.textContent).not.toMatch(/tonight|overnight|nightly/i);
});

it("says Identify's When as Mixed while its three tasks disagree", async () => {
	mocks.get.mockResolvedValue({
		quiet_hours: { starts: '23:00', ends: '07:00', open: false, opens_at: 0, closes_at: null },
		keep_awake: true,
		awake_now: false,
		tasks: TASKS.map((id) => taskRow(id, id === 'identify' ? { when: 'mixed' } : {}))
	});
	const { taskList } = await import('$lib/jobs/tasks.svelte');
	await taskList.load();
	await draw();
	await vi.waitFor(() =>
		expect(stageRow('identify').querySelector('[data-fact="when"]')?.textContent).toBe('Mixed')
	);
});

it('leaves quiet hours to Tasks and how much at the same time to Performance', async () => {
	await draw();
	await vi.waitFor(() =>
		expect(stageRow('scan').querySelector('[data-fact="when"]')).not.toBeNull()
	);

	for (const gone of ['importing.quiet-hours', 'importing.at-once', 'importing.limits']) {
		expect(host.querySelector(`[id="${gone}"]`), gone).toBeNull();
	}
	expect(host.textContent).not.toContain('Concurrency');
	expect(host.textContent).not.toContain('Quiet hours');
	/* Nothing here claims their rows, so a link to one goes where it is drawn. */
	for (const key of [
		'performance.worker_count',
		'faces.machine_budget',
		'tasks.quiet_from',
		'tasks.duplicates.when',
		'tasks.faces.when'
	]) {
		expect(drilldown.reveal(key), key).toBe(false);
	}
});

it('leaves the pane as it was when a read fails, rather than blanking every count', async () => {
	/* A pane that emptied itself over one dropped request would hide what it exists to show. */
	mocks.fetchBuildSheet.mockResolvedValue(
		sheet({ rows: [row('thumbnails', 'Thumbnails', { files: 5 })] })
	);
	standing({ generate: working({ done: 35, total: 40 }) });
	await draw();
	expect((await linesOf(GENERATE))[0]).toContain('35 of 40 files');

	mocks.fetchSettings.mockRejectedValue(new Error('unreachable'));
	mocks.fetchBuildSheet.mockRejectedValue(new Error('unreachable'));
	const { settingChanges } = await import('$lib/library/changes.svelte');
	settingChanges.changed();
	flushSync();
	await tick();

	expect((await linesOf(GENERATE))[0]).toContain('35 of 40 files');
});

/* The per-stage switches are not on the pane: each stage holds its task row and an Edit, and the
 * rows are drawn by the settings SHELL on a sub-page. */
async function drawAndOpen(key: string): Promise<void> {
	await draw();
	mount(DrilldownPage, { target: host, props: { behind: 'Importing' } });
	expect(drilldown.reveal(key), `nothing on this pane owns ${key}`).toBe(true);
	flushSync();
	await tick();
	flushSync();
}

it('files "Create Photo Sets from ZIP files" on the Scan page beside its sisters', async () => {
	mocks.fetchSettings.mockResolvedValue([
		{
			name: 'Importing',
			settings: [setting('photo_sets.from_archives'), setting('dedup.scan', { value: false })]
		}
	]);
	await drawAndOpen('photo_sets.from_archives');
	expect(host.querySelector('[id="photo_sets.from_archives"]')).not.toBeNull();
	expect(host.querySelector('[id="dedup.scan"]')).not.toBeNull();
});

it("sends a link to a recognition switch to its feature's own pane, and the group to Identify's page", async () => {
	/* Each switch has one home, its feature's pane; Identify's page only says where each stands. */
	const { resolveAddress } = await import('./sections');
	for (const [key, home] of [
		['faces.enabled', 'faces'],
		['semantic.enabled', 'semantic'],
		['watermarks.enabled', 'watermarks']
	]) {
		expect(resolveAddress('tasks', key)).toEqual({ section: home, key });
		expect(resolveAddress('importing', key)).toEqual({ section: home, key });
	}
	await draw();
	for (const key of ['faces.enabled', 'semantic.enabled', 'watermarks.enabled']) {
		expect(drilldown.reveal(key), `this pane still claims ${key}`).toBe(false);
	}
	expect(drilldown.reveal('importing.recognition')).toBe(true);
	expect(drilldown.title).toBe('Identify settings');
	drilldown.close();
});

it("gives each stage its task's own line, the one Tasks draws under the same task", async () => {
	/* One task, one sentence: the stage on Importing and the row on Tasks are two doors to it. */
	await draw();
	for (const stage of ['scan', 'generate', 'identify']) {
		await vi.waitFor(() => expect(stageRow(stage).textContent).toContain(`What ${stage} does.`));
	}
});

it('lets a sentence about files left out wrap, where the facts beside it keep to one line', async () => {
	/* On a phone a sentence kept to one line would run under the Edit button and off the pane,
	   and its Try again could not be reached. */
	mocks.fetchBuildSheet.mockResolvedValue(
		sheet({ files: 40, rows: [row('thumbnails', 'Thumbnails', { files: 0, cannot: 22 })] })
	);
	refusing({ thumbnails: 22 });
	await draw();
	const facts = await vi.waitFor(() => {
		const found = stageRow('generate').querySelector<HTMLElement>('.facts');
		expect(found?.textContent).toContain('failed');
		return found!;
	});
	applyStyles(taskWhenSource, facts);
	const sentence = [...facts.children].find((one) => one.textContent?.includes('failed'));
	expect(sentence?.classList.contains('sentence')).toBe(true);
	expect(getComputedStyle(sentence!).whiteSpace).not.toBe('nowrap');
	removeStyles();
});

it('keeps Try again on the line with the last word of its sentence', async () => {
	/* Wrapped alone under the sentence, the press reads as a stray line of help rather than as
	   something to press. */
	mocks.fetchBuildSheet.mockResolvedValue(
		sheet({ files: 40, rows: [row('thumbnails', 'Thumbnails', { files: 0, cannot: 22 })] })
	);
	refusing({ thumbnails: 22 });
	await draw();
	const sentence = await vi.waitFor(() => {
		const found = [...stageRow('generate').querySelectorAll<HTMLElement>('.sentence')].find((one) =>
			one.textContent?.includes('failed')
		);
		expect(found?.textContent).toContain('failed');
		return found!;
	});
	const joined = sentence.querySelector<HTMLElement>('.with-press')!;
	applyStyles(importingSource, joined);
	expect(joined.querySelector('button')?.textContent?.trim()).toBe('Try again');
	expect(joined.textContent?.trim().startsWith('thumbnails.')).toBe(true);
	expect(getComputedStyle(joined).whiteSpace).toBe('nowrap');
	/* The rest of the sentence is still free to wrap. */
	expect(sentence.textContent?.replace(/\s+/g, ' ')).toContain(
		"Sift couldn't generate thumbnails. Try again"
	);
	removeStyles();
});

it('makes the count of files a product left out open them, each with why, beside Try again', async () => {
	/* A count of files nobody can see is a number with no way to act on it. */
	mocks.fetchBuildSheet.mockResolvedValue(
		sheet({
			files: 40,
			rows: [
				row('thumbnails', 'Thumbnails', { files: 0, cannot: 24 }),
				row('faces', 'Faces', { files: 0, cannot: 1 }),
				row('meaning', 'Smart Search', { files: 0, cannot: 8 })
			]
		})
	);
	refusing({ thumbnails: 24, faces: 1, meaning: 8 });
	await draw();
	const count = await vi.waitFor(() => {
		const found = stageRow('generate').querySelector<HTMLElement>('[data-left-out] button');
		expect(found).not.toBeNull();
		return found!;
	});
	expect(count.textContent?.trim()).toBe('24 files failed.');
	const sentence = count.closest('.sentence')!;
	expect(sentence.textContent?.replace(/\s+/g, ' ').trim()).toBe(
		"24 files failed. Sift couldn't generate thumbnails. Try again"
	);
	const one = stageRow('identify').querySelector('[data-left-out="faces"] button')!;
	expect(one.closest('.sentence')?.textContent?.replace(/\s+/g, ' ').trim()).toBe(
		"1 file failed. Sift couldn't check for faces. Try again"
	);
	// A name keeps its capitals inside the sentence.
	const named = stageRow('identify').querySelector('[data-left-out="meaning"] button')!;
	expect(named.closest('.sentence')?.textContent?.replace(/\s+/g, ' ').trim()).toBe(
		"8 files failed. Sift couldn't describe them for Smart Search. Try again"
	);

	const tasks = mocks.get.getMockImplementation();
	const asked: unknown[] = [];
	mocks.get.mockImplementation((path: string, options?: { query?: unknown }) => {
		if (path !== '/assets') return tasks ? tasks(path, options) : Promise.resolve({});
		asked.push(options?.query);
		const items = [
			{ id: 'A1', original_filename: 'clip.mp4', left_out: "The file wouldn't open." }
		];
		return Promise.resolve({
			items: [...items, { id: 'A2', original_filename: null }],
			total: 124
		});
	});
	mount(DrilldownPage, { target: host, props: { behind: 'Importing' } });
	count.click();
	flushSync();
	const page = await vi.waitFor(() => {
		const found = host.querySelectorAll('.what');
		expect(found.length).toBe(2);
		return found;
	});
	expect(drilldown.title).toBe('Failed: Thumbnails');
	expect(asked).toEqual([{ left_out: 'thumbnails', limit: 100 }]);
	expect(page[0].getAttribute('href')).toBe('/asset/A1');
	expect([...host.querySelectorAll('.why')].map((why) => why.textContent)).toEqual([
		"The file wouldn't open.",
		'Failed with no reason recorded.'
	]);
	expect(page[1].textContent).toBe('A file');
	const all = host.querySelector<HTMLAnchorElement>('.more a')!;
	expect([all.textContent, all.getAttribute('href')]).toEqual([
		'Show all 124 in Browse',
		'/browse?left_out=thumbnails'
	]);
});

it('says so when the left-out files cannot be read', async () => {
	mocks.fetchBuildSheet.mockResolvedValue(
		sheet({ rows: [row('thumbnails', 'Thumbnails', { files: 0, cannot: 2 })] })
	);
	refusing({ thumbnails: 2 });
	await draw();
	const count = await vi.waitFor(() => {
		const found = stageRow('generate').querySelector<HTMLElement>('[data-left-out] button');
		expect(found).not.toBeNull();
		return found!;
	});
	mocks.get.mockRejectedValue(new Error('gone'));
	mount(DrilldownPage, { target: host, props: { behind: 'Importing' } });
	count.click();
	await vi.waitFor(() =>
		expect(host.textContent).toContain("Couldn't load the files that failed.")
	);
});

it('says a benchmark is going while one is, and that none has run once it ends without a result', async () => {
	mocks.fetchBuildSheet.mockResolvedValue(sheet({ measure_first: true, measuring: true }));
	await draw();
	const note = () => host.querySelector('.note-block')?.textContent ?? '';
	await vi.waitFor(() =>
		expect(note()).toContain(
			'Benchmarking\u2026 the computer running Sift is busy until the benchmark finishes.'
		)
	);
	expect(note()).not.toContain("hasn't benchmarked");

	mocks.fetchBuildSheet.mockResolvedValue(sheet({ measure_first: true }));
	jobChanges.changed();
	await vi.waitFor(() => expect(note()).toContain("hasn't benchmarked"));
	expect(note()).not.toContain('Benchmarking');
});

it('links the benchmark sentence to the row it runs from, by its breadcrumb', async () => {
	/* Saying the benchmark has not run is not enough: the reader has to find where it is run. */
	mocks.fetchBuildSheet.mockResolvedValue(sheet({ measure_first: true }));

	await draw();

	const link = await vi.waitFor(() => {
		const found = host.querySelector<HTMLAnchorElement>('a.setting-link[href*="performance"]');
		if (found === null) throw new Error('no link to the benchmark');
		return found;
	});
	expect(link.textContent?.trim()).toBe(
		'Settings > Performance > Benchmark the computer running Sift'
	);
	expect(link.getAttribute('href')).toContain('performance.measure');
	expect(link.parentElement?.textContent?.replace(/\s+/g, ' ')).toContain(
		"Sift hasn't benchmarked the computer running it yet, which takes up to 10 minutes"
	);
});
