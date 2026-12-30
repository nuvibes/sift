/* Import tasks: the switches on each stage's Edit page, and trying again the files a product gave up
 * on. */

import { pageOf, passOf, record } from '$lib/jobs/testing-records';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import { ApiError } from '$lib/api/client';
import type { TaskView } from '$lib/jobs/tasks.svelte';
import type { BuildRow, BuildSheet } from '$lib/library/importing';
import { pressWithMouse } from '../../test-setup';
import { imports } from '$lib/library/imports.svelte';
import { drilldown } from './drilldown.svelte';
import DrilldownPage from './DrilldownPage.svelte';
import Importing from './Importing.svelte';
import { COPY } from './Importing.search';
import type { SettingEntry } from './settings';

const mocks = vi.hoisted(() => ({
	fetchSettings: vi.fn(),
	saveSettings: vi.fn(),
	fetchBuildSheet: vi.fn(),
	retryBuild: vi.fn(),
	get: vi.fn(),
	show: vi.fn()
}));

vi.mock('$lib/settings-ui/settings', async (original) => ({
	...(await original<typeof import('$lib/settings-ui/settings')>()),
	fetchSettings: mocks.fetchSettings,
	saveSettings: mocks.saveSettings
}));
vi.mock('$lib/library/importing', async (original) => ({
	...(await original<typeof import('$lib/library/importing')>()),
	fetchBuildSheet: mocks.fetchBuildSheet,
	retryBuild: mocks.retryBuild,
	fetchFolderAnswers: async () => ({ folders: [] }),
	foldersOutOfReach: async () => []
}));
/* The task list the stages' rows are drawn from. */
vi.mock('$lib/api/client', async (original) => ({
	...(await original<typeof import('$lib/api/client')>()),
	api: { get: mocks.get, post: vi.fn() }
}));
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: mocks.show } }));
/* Its own reads and its own test file; stood in for here. */
vi.mock('./RecognitionSection.svelte', async () => ({
	default: (await import('$lib/components/AssetModalStub.test.svelte')).default
}));

const ZIPS = 'photo_sets.from_archives';
const PREVIEWS = 'performance.generate_previews';
const SHAPE = 'performance.preview_shape';

const ENTRIES: SettingEntry[] = [
	{ key: ZIPS, value: true, default: true, label: 'Create Photo Sets from ZIP files' },
	{ key: PREVIEWS, value: false, default: false, label: 'Generate hover previews' },
	{
		key: SHAPE,
		value: 'parts',
		default: 'parts',
		label: 'What a hover preview shows',
		choices: ['parts', 'start'],
		choice_labels: ['Parts of the video', 'The start of the video']
	}
];

/* Each stage's rows on Activity, as the server names them. */
const ROWS: Record<string, TaskView['rows']> = {
	scan: [{ key: 'scan', parts: [] }],
	generate: [{ key: 'generate', parts: [] }],
	identify: [{ key: 'identify', parts: [] }]
};

/** Activity's page, with this many files Generate gave up on. */
const page = (cannot = 0) =>
	pageOf({
		scan: passOf('Scan', record()),
		generate: passOf('Generate', record(cannot ? { refused: { thumbnails: cannot } } : {})),
		identify: passOf('Identify', record())
	});

const taskRow = (id: string): TaskView => ({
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
	whens: [{ value: 'quiet', label: 'In quiet hours' }],
	on: true,
	cadence: 'In quiet hours',
	setting_keys: [],
	drawn_keys: [],
	set_in: id,
	last: null,
	next_run: null,
	rows: ROWS[id],
	record: null,
	press: 'Run now',
	reads: [],
	off: null
});

const TASKS = {
	quiet_hours: { starts: '23:00', ends: '07:00', open: false, opens_at: 0, closes_at: null },
	keep_awake: true,
	awake_now: false,
	tasks: ['scan', 'generate', 'identify'].map(taskRow)
};

/** What the two reads of the pane's rows answer: the tasks, and Activity's page. */
function answers(activity: ReturnType<typeof page>): void {
	mocks.get.mockImplementation(async (url: string) => (url === '/jobs' ? activity : TASKS));
}

/** The sheet with this many thumbnails waiting, and this many given up on. */
function sheet(files: number, cannot = 0): BuildSheet {
	const thumbnails: BuildRow = {
		key: 'thumbnails',
		label: 'Thumbnails',
		help: '',
		switched_on: true,
		files,
		seconds_per_file: null,
		cannot
	};
	return {
		rows: [thumbnails],
		files: 40,
		identifying: 0,
		unread: 0,
		running: false,
		night_start: '23:00',
		measure_first: false,
		measuring: false
	};
}

let host: HTMLElement;
let drawn: Record<string, unknown>[] = [];

async function settle() {
	for (let turn = 0; turn < 8; turn += 1) await tick();
	flushSync();
}

/** The pane, with the place the shell draws a stage's Edit page in. */
async function draw() {
	host = document.createElement('div');
	document.body.append(host);
	drawn = [
		mount(Importing, { target: host }),
		mount(DrilldownPage, { target: host, props: { behind: 'Tasks' } })
	];
	await settle();
	await vi.waitFor(() => {
		flushSync();
		expect(host.querySelector('[id="tasks.identify.when"]')).not.toBeNull();
	});
}

async function openEdit(stage: string) {
	host.querySelector<HTMLElement>(`[aria-label="${COPY.editStage(stage)}"]`)?.click();
	await settle();
}

function control(key: string): HTMLElement {
	const found = document.getElementById(`${key}-control`);
	if (!found) throw new Error(`no control for ${key}`);
	return found;
}

const isOn = (key: string) => control(key).getAttribute('aria-checked');

beforeEach(() => {
	mocks.fetchSettings.mockResolvedValue([{ name: 'Importing', settings: ENTRIES }]);
	mocks.saveSettings.mockResolvedValue(undefined);
	mocks.fetchBuildSheet.mockResolvedValue(sheet(5));
	answers(page());
	imports.hold(page(), imports.sent());
	for (const name of ['setPointerCapture', 'releasePointerCapture', 'hasPointerCapture'] as const) {
		if (!(name in Element.prototype)) {
			Object.defineProperty(Element.prototype, name, { value: () => false, writable: true });
		}
	}
});

afterEach(() => {
	for (const one of drawn) unmount(one);
	drawn = [];
	/* The open page is held by the module, so the next test would start with it up. */
	drilldown.close();
	vi.resetAllMocks();
	document.body.innerHTML = '';
});

describe("a stage's Edit page", () => {
	it('saves a switch on the Scan page', async () => {
		await draw();
		await openEdit(COPY.scan.heading);
		expect(drilldown.title).toBe(COPY.scan.pageTitle);

		control(ZIPS).click();
		await settle();

		expect(mocks.saveSettings).toHaveBeenCalledExactlyOnceWith({ [ZIPS]: false });
		expect(isOn(ZIPS)).toBe('false');
	});

	it('saves a switch on the Generate page, and counts again what is missing', async () => {
		await draw();
		const read = mocks.fetchBuildSheet.mock.calls.length;
		await openEdit(COPY.generate.heading);
		expect(drilldown.title).toBe(COPY.generate.pageTitle);

		control(PREVIEWS).click();
		await settle();

		expect(mocks.saveSettings).toHaveBeenCalledExactlyOnceWith({ [PREVIEWS]: true });
		expect(isOn(PREVIEWS)).toBe('true');
		expect(mocks.fetchBuildSheet.mock.calls.length, 'what a switch changes is read again').toBe(
			read + 1
		);
	});

	it('saves what a hover preview shows, as the answer that was picked', async () => {
		await draw();
		await openEdit(COPY.generate.heading);

		pressWithMouse(control(SHAPE));
		await settle();
		pressWithMouse(
			[...document.querySelectorAll('.ui-select-item')].find((one) =>
				one.textContent?.includes('The start of the video')
			)
		);
		await settle();

		expect(mocks.saveSettings).toHaveBeenCalledExactlyOnceWith({ [SHAPE]: 'start' });
		expect(control(SHAPE).textContent).toContain('The start of the video');
	});

	it('draws where each recognition feature stands on the Identify page', async () => {
		await draw();
		expect(host.querySelector('.stub-view')).toBeNull();

		await openEdit(COPY.identify.heading);

		expect(drilldown.title).toBe(COPY.identify.pageTitle);
		expect(host.querySelector('.sub-page .stub-view')).not.toBeNull();
	});

	it.each([
		["the server's sentence", new ApiError(400, 'Bad Request', 'Another task is using this.')],
		['a sentence of its own', new Error('down')]
	])('puts a refused switch back, and says so in %s', async (_what, refusal) => {
		let refuse: (error: Error) => void = () => {};
		mocks.saveSettings.mockReturnValue(new Promise((_, no) => (refuse = no)));
		await draw();
		await openEdit(COPY.scan.heading);

		control(ZIPS).click();
		await settle();
		expect(isOn(ZIPS)).toBe('false');
		refuse(refusal);
		await settle();

		expect(isOn(ZIPS)).toBe('true');
		expect(mocks.show).toHaveBeenCalledExactlyOnceWith(
			refusal instanceof ApiError ? refusal.detail : "That setting couldn't be saved.",
			{ tone: 'error', failure: expect.anything() }
		);
	});
});

describe('trying again the files a product gave up on', () => {
	/** The press at the end of the thumbnails' own sentence. */
	const again = () =>
		host.querySelector<HTMLButtonElement>('[id="tasks.generate.when"] .with-press button');

	beforeEach(() => {
		answers(page(2));
		imports.hold(page(2), imports.sent());
	});

	it('offers them once more, says so while it does, and counts them again', async () => {
		let done: () => void = () => {};
		mocks.retryBuild.mockReturnValue(new Promise<void>((resolve) => (done = resolve)));
		await draw();
		expect(again()?.textContent?.trim()).toBe(COPY.tryAgain);

		again()?.click();
		await settle();
		expect(mocks.retryBuild).toHaveBeenCalledExactlyOnceWith(['thumbnails']);
		expect(again()?.textContent?.trim()).toBe(COPY.tryingAgain);

		// A second press while the first is out asks for nothing more.
		again()?.click();
		await settle();
		expect(mocks.retryBuild).toHaveBeenCalledOnce();

		answers(page());
		done();
		await settle();
		expect(again()).toBeNull();
	});

	it('says when they could not be offered, and leaves the press to try once more', async () => {
		mocks.retryBuild.mockRejectedValue(new ApiError(409, 'Conflict', 'A pass is running.'));
		await draw();

		again()?.click();
		await settle();

		expect(mocks.show).toHaveBeenCalledExactlyOnceWith('A pass is running.', {
			tone: 'error',
			failure: expect.anything()
		});
		expect(again()?.textContent?.trim()).toBe(COPY.tryAgain);
		expect(again()?.disabled).toBe(false);
	});
});
