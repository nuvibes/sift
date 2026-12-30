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
		types: [],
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

const working = (over: Parameters<typeof record>[0] = {}) =>
	record({ state: 'working', running: 1, left: { queued: 33 }, ...over });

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
