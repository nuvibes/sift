/* The Search-by-meaning pane. Everything here is a claim the screen makes about what this
 * install can do, and each one is a sentence somebody would act on. */

import { readFileSync } from 'node:fs';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { words as wordsOn } from '$lib/design/testing.svelte';
import { flushSync, mount, unmount } from 'svelte';
import type { SettingSection } from '$lib/settings-ui/settings';
import type { SemanticStatus } from '$lib/search/semantic.svelte';
import Semantic from './Semantic.svelte';
import DrilldownPage from './DrilldownPage.svelte';
import { drilldown } from './drilldown.svelte';
import { revealSetting } from './settings-anchor.svelte';
import { imports } from '$lib/library/imports.svelte';
import { toasts } from '$lib/shell/toasts.svelte';
import { noServerAt } from '../../test-setup';

/* Left unanswered: where Automatic settled, read for the device row; its own file is ModelsOffer's. */
noServerAt('/api/performance/models');
// How the task stands is read with its When, and is no part of these tests.
noServerAt('/api/jobs');
import { settingChanges } from '$lib/library/changes.svelte';

const fetchSettings = vi.fn<() => Promise<SettingSection[]>>();
const saveSettings = vi.fn<(values: Record<string, unknown>) => Promise<void>>();
const semanticStatus = vi.fn<() => Promise<SemanticStatus>>();
const semanticHeldBack = vi.fn();
const startSemanticSwitch = vi.fn(() => Promise.resolve({ job_id: 'walk' }));
const switchSemanticNow = vi.fn(() => Promise.resolve({ job_id: 'clear' }));
const stopSemanticSwitch = vi.fn(() => Promise.resolve({ job_id: 'clear' }));
const fetchSemanticModels = vi.fn(async (_again?: boolean) => ({ job_id: 'job-1' }));
const removeSemanticIndex = vi.fn(async () => ({ removed_frames: 12 }));
const jobProgress =
	vi.fn<
		(
			type: string,
			jobId: string
		) => Promise<{ state: string; progress: number; note: string | null } | null>
	>();

/* The task's When row reads the tasks store. */
/* The two deletions are jobs followed by `$lib/jobs/watch-removal`, tested beside it. */
vi.mock('$lib/jobs/watch-removal.svelte', () => {
	const watch = {
		running: false,
		resume: async () => {},
		follow: () => {},
		couldNotStart: () => {}
	};
	return { faceRemoval: watch, indexRemoval: watch };
});

vi.mock('$lib/jobs/tasks.svelte', () => ({
	taskList: {
		row: () => undefined,
		pressing: {},
		failed: false,
		ensure: async () => {},
		setWhen: async () => {}
	},
	pressTask: vi.fn(async () => true)
}));

vi.mock('$lib/settings-ui/settings', () => ({
	fetchSettings: () => fetchSettings(),
	saveSettings: (values: Record<string, unknown>) => saveSettings(values),
	// A rating is drawn wherever this reaches, and the rating scale registers its watcher at module
	// scope.
	onSettingsSaved: vi.fn()
}));

vi.mock('$lib/search/semantic.svelte', () => ({
	SEMANTIC_ENABLED_KEY: 'semantic.enabled',
	SEMANTIC_DEVICE_KEY: 'semantic.device',
	FETCHING_MODELS: 'semantic_fetch_models',
	semanticStatus: () => semanticStatus(),
	fetchSemanticModels: (again?: boolean) => fetchSemanticModels(again),
	removeSemanticIndex: () => removeSemanticIndex(),
	semanticHeldBack: (...asked: unknown[]) => semanticHeldBack(...asked),
	startSemanticSwitch: () => startSemanticSwitch(),
	switchSemanticNow: () => switchSemanticNow(),
	stopSemanticSwitch: () => stopSemanticSwitch(),
	jobProgress: (type: string, jobId: string) => jobProgress(type, jobId)
}));

/* The two runs, stood in for. They live outside this component on purpose: a watcher held here
 * would die with the pane. */
const runs = vi.hoisted(() => {
	const fetching = {
		jobId: null as string | null,
		fraction: 0,
		note: null as string | null,
		/* Where the download has got to, IN WORDS. */
		status: 'Waiting to start',
		outcome: null as string | null
	};
	const describingState = {
		status: null as unknown,
		outcome: null as string | null,
		done: 0,
		left: 0,
		fraction: null as number | null,
		timeLeft: 'Calculating: waiting for the first files to finish',
		running: false,
		stopped: false
	};
	return { fetching, describingState };
});

vi.mock('$lib/jobs/semantic-runs.svelte', () => ({
	availability: { load: async () => {}, refresh: async () => {}, available: false },
	modelFetch: {
		get running() {
			return runs.fetching.jobId !== null;
		},
		get fraction() {
			return runs.fetching.fraction;
		},
		get note() {
			return runs.fetching.note;
		},
		get status() {
			return runs.fetching.status;
		},
		get outcome() {
			return runs.fetching.outcome;
		},
		resume: async () => {},
		follow: (jobId: string) => {
			runs.fetching.jobId = jobId;
			runs.fetching.fraction = 0;
			runs.fetching.note = null;
			runs.fetching.status = 'Waiting to start';
			runs.fetching.outcome = null;
		},
		couldNotStart: (why: string) => {
			runs.fetching.jobId = null;
			runs.fetching.outcome = why;
		}
	},
	describing: {
		get status() {
			return runs.describingState.status;
		},
		get running() {
			return runs.describingState.running;
		},
		get stopped() {
			return runs.describingState.stopped;
		},
		get done() {
			return runs.describingState.done;
		},
		get left() {
			return runs.describingState.left;
		},
		get fraction() {
			return runs.describingState.fraction;
		},
		get timeLeft() {
			return runs.describingState.timeLeft;
		},
		get outcome() {
			return runs.describingState.outcome;
		},
		attach: async () => {},
		detach: () => {},
		follow: () => {
			runs.describingState.running = true;
			runs.describingState.fraction = 0;
			runs.describingState.outcome = null;
		},
		couldNotStart: (why: string) => {
			runs.describingState.running = false;
			runs.describingState.outcome = why;
		}
	}
}));

const SETTINGS: SettingSection[] = [
	{
		name: 'Smart Search',
		settings: [
			{
				key: 'semantic.enabled',
				value: false,
				label: 'Search by what a picture looks like',
				help: 'Off until you turn it on.',
				scope: 'app'
			},
			{
				key: 'semantic.device',
				value: 'cpu',
				label: 'What to run them on',
				choices: ['cpu'],
				scope: 'app'
			}
		]
	}
];

function status(over: Partial<SemanticStatus> = {}): SemanticStatus {
	return {
		supported: true,
		enabled: false,
		ready: false,
		family: 'base',
		device: 'cpu',
		indexed_frames: 0,
		described_files: 0,
		counted: true,
		device_checking: false,
		waiting_files: 0,
		unread_files: 0,
		running_jobs: 0,
		described_by_another_model: 0,
		problem: null,
		why: over.ready ? null : 'no_models',
		installed: [],
		switch: null,
		...over
	};
}

let host: HTMLElement;
/** Taken down after each test: a pane left mounted goes on answering for the rows it hides. */
let drawn: Record<string, unknown>[] = [];

/* The watchers wait on real timers, so the clock is this test's to move. */
beforeEach(() => {
	vi.useFakeTimers();
	Object.assign(runs.fetching, {
		jobId: null,
		fraction: 0,
		note: null,
		status: 'Waiting to start',
		outcome: null
	});
	Object.assign(runs.describingState, {
		status: null,
		outcome: null,
		done: 0,
		left: 0,
		fraction: null,
		timeLeft: 'Calculating: waiting for the first files to finish',
		running: false,
		stopped: false
	});
});

afterEach(() => {
	vi.useRealTimers();
	for (const one of drawn) void unmount(one);
	drawn = [];
	imports.tasks = null;
	host?.remove();
	vi.clearAllMocks();
	/* The open sub-page is MODULE state, so it outlives the host it was drawn in. */
	drilldown.close();
});

/** Let the watcher's next tick happen, and everything it awaits after it. */
async function tick() {
	await vi.advanceTimersByTimeAsync(2000);
	for (let turn = 0; turn < 6; turn += 1) await Promise.resolve();
	flushSync();
}

async function render(state: SemanticStatus, enabled = false) {
	const sections: SettingSection[] = JSON.parse(JSON.stringify(SETTINGS));
	sections[0].settings![0].value = enabled;
	fetchSettings.mockResolvedValue(sections);
	saveSettings.mockResolvedValue(undefined);
	semanticStatus.mockResolvedValue(state);
	host = document.createElement('div');
	document.body.append(host);
	drawn.push(mount(Semantic, { target: host }));
	// The page behind More settings is drawn by the settings frame, so it is mounted beside the
	// pane exactly as the frame mounts it.
	mount(DrilldownPage, { target: host, props: { behind: 'Smart Search' } });
	await vi.waitFor(() => expect(semanticStatus).toHaveBeenCalled(), { interval: 1 });
	await Promise.resolve();
	await Promise.resolve();
	flushSync();
	return host;
}

function toggle(): HTMLElement | null {
	return host.querySelector('[role="switch"]');
}

/* The switch's row, first on the pane: Smart Search is turned on and off here. */
function pointer(): HTMLElement | null {
	return host.querySelector<HTMLElement>('[id="semantic.enabled"]');
}

function stateOf(row: HTMLElement | null): string {
	const checked = row?.querySelector('[role="switch"]')?.getAttribute('aria-checked');
	if (checked === undefined || checked === null) return '';
	return checked === 'true' ? 'On' : 'Off';
}

function button(label: string): HTMLButtonElement | undefined {
	return [...host.querySelectorAll('button')].find((each) => wordsOn(each) === label);
}

/** Open the More settings page, where the models and the device are. */
function openMore(): void {
	host.querySelector<HTMLButtonElement>('[id="semantic.more"] button')?.click();
	flushSync();
}

/** The task's own When row, by the address it carries. */
function whenRow(): Element | null {
	return host.querySelector('[id="tasks.smart-search.when"]');
}

it('offers no switch at all on a machine that cannot hold the index', async () => {
	await render(
		status({
			supported: false,
			problem: 'Smart Search needs an add-on this copy cannot load.'
		})
	);

	expect(toggle()).toBeNull();
	expect(host.textContent).toContain('cannot load');
});

it('draws nothing but the switch and where it stands until somebody turns it on', async () => {
	await render(status());

	expect(stateOf(pointer())).toBe('Off');
	expect(button('Download the models')).toBeUndefined();
	expect(whenRow()).toBeNull();
	// Off is a status, not a blank page.
	expect(host.textContent).toContain('Turned off.');
});

it.each([
	['files to describe again', { described_by_another_model: 5 }, {}, 'the previous model'],
	['files being described', {}, { running: true, done: 40, left: 60, fraction: 0.4 }, '40 of 100'],
	['a run that stopped', {}, { stopped: true, left: 60 }, "60 files weren't described"]
])('says nothing of %s while it is off', async (_what, stands, run, words) => {
	Object.assign(runs.describingState, { status: {}, ...run });
	await render(status(stands));

	expect(host.textContent).toContain('Turned off.');
	expect(host.textContent).not.toContain(words);
	expect(host.querySelector('[role="progressbar"]')).toBeNull();
});

it('says the models are not here yet rather than reading as broken', async () => {
	await render(
		status({
			enabled: true,
			ready: false,
			problem: 'The models have not been obtained yet.'
		}),
		true
	);

	expect(host.textContent).toContain('The models have not been obtained yet.');
	expect(button('Download the models')).toBeDefined();
});

it('says how much of the library has been described', async () => {
	await render(status({ enabled: true, ready: true, described_files: 7, waiting_files: 3 }), true);

	expect(host.textContent).toContain(
		'Ready. Running on the CPU. 7 files described, 3 not described yet.'
	);
});

it('says how many files the previous model described and that search leaves them out', async () => {
	await render(
		status({
			enabled: true,
			ready: true,
			described_files: 7,
			waiting_files: 3,
			described_by_another_model: 2
		}),
		true
	);

	// The sentence wraps across template lines, so the text is read with its whitespace folded.
	expect(host.textContent?.replace(/\s+/g, ' ')).toContain(
		'2 of your files were described by the previous model and are left out of Smart Search'
	);
});

it('does not offer to remove an index that does not exist', async () => {
	await render(status({ enabled: true, ready: true }), true);

	expect(button('Delete index')).toBeUndefined();
});

it('answers a link to Delete index before anything is described by saying why it is not there', async () => {
	await render(status({ enabled: true, ready: true }), true);
	host.className = 'section-body';
	const { toasts } = await import('$lib/shell/toasts.svelte');
	const { revealSetting, NOTHING_TO_DELETE } = await import('./settings-anchor.svelte');
	const said = vi.spyOn(toasts, 'show');
	const scrolled = Element.prototype.scrollIntoView;
	Element.prototype.scrollIntoView = vi.fn();
	try {
		await expect(revealSetting('semantic.forget')).resolves.toBe(true);
		expect(said).toHaveBeenCalledWith(NOTHING_TO_DELETE);
	} finally {
		Element.prototype.scrollIntoView = scrolled;
		said.mockRestore();
	}
});

it('offers to remove the index once something has been described', async () => {
	await render(status({ enabled: true, ready: true, indexed_frames: 40 }), true);

	expect(button('Delete index')).toBeDefined();
});

it('is the one home of its switch: turning it off here saves that one setting', async () => {
	/* One setting, one place: Identify's page only says whether it is on and links here. */
	await render(status({ enabled: true, ready: true, indexed_frames: 40 }), true);

	expect(stateOf(pointer())).toBe('On');
	expect(pointer()?.querySelector('a')).toBeNull();
	toggle()!.click();
	await vi.waitFor(() => expect(saveSettings).toHaveBeenCalledWith({ 'semantic.enabled': false }));
	expect(saveSettings).toHaveBeenCalledTimes(1);
});

it('starts the download rather than fetching the models itself', async () => {
	await render(status({ enabled: true, ready: false, problem: 'Not yet.' }), true);

	button('Download the models')!.click();
	await vi.waitFor(() => expect(fetchSemanticModels).toHaveBeenCalledTimes(1));
});

it("describing the library is the task's own When row, not a button of the pane's", async () => {
	/* Describing the library is the Smart Search task's row, the same row Tasks draws, so there
	   is one Run now and it is the same everywhere, not a button here starting the Build for one
	   product. */
	await render(status({ enabled: true, ready: true }), true);

	expect(whenRow()).not.toBeNull();
	expect(button('Run now')).toBeUndefined();
	expect(button('Resume')).toBeUndefined();
});

/* --- progress, and saying which way it ended
 * --------------------------------------------------- */

it('shows how far the download has got, where the button was', async () => {
	runs.fetching.jobId = 'job-1';
	runs.fetching.fraction = 0.42;
	runs.fetching.status = '42%: downloading';
	await render(status({ enabled: true, ready: false, problem: 'Not yet.' }), true);

	expect(host.querySelector('[role="progressbar"]')).not.toBeNull();
	expect(host.textContent).toContain('42%');
	// And the button is gone while it runs, so it cannot be pressed a second time.
	expect(button('Download the models')).toBeUndefined();
});

it('says a download is waiting when nothing has picked it up yet', async () => {
	/* A download queued behind other jobs must not draw "0% - downloading" for minutes, which
	   reads as a stuck download rather than a queue. */
	runs.fetching.jobId = 'job-1';
	await render(status({ enabled: true, ready: false, problem: 'Not yet.' }), true);

	expect(host.querySelector('[role="progressbar"]')).not.toBeNull();
	expect(host.textContent).toContain('Waiting to start');
	expect(host.textContent).not.toContain('downloading');
	expect(button('Download the models')).toBeUndefined();
});

it('says the models arrived, rather than leaving the bar where it stopped', async () => {
	runs.fetching.outcome = 'The models are on this machine. Sift can search by meaning now.';
	await render(status({ enabled: true, ready: true }), true);

	expect(host.textContent).toContain('The models are on this machine.');
	expect(host.querySelector('[role="progressbar"]')).toBeNull();
});

it('offers to fetch them AGAIN once they are already here, and says why you would', async () => {
	/* "Download the models" over models that are on the disk is an instruction to somebody who
	   has already followed it. */
	await render(status({ enabled: true, ready: true }), true);
	openMore();

	expect(button('Download the models')).toBeUndefined();
	expect(button('Download')?.getAttribute('aria-label')).toBe('Download the models again');
	expect(host.textContent).toContain('Download the models again only if a file is damaged');
});

it('asks for a forced fetch only when the files are already here', async () => {
	/* The difference is the whole of the second press: without it every file is skipped, nothing
	   is downloaded, and the job reports success. */
	await render(status({ enabled: true, ready: true }), true);
	openMore();

	button('Download')!.click();
	await vi.waitFor(() => expect(fetchSemanticModels).toHaveBeenCalledWith(true), { interval: 1 });
});

it("counts files described rather than files queued, and says Activity's time left", async () => {
	/* The pass only QUEUES: it finishes in seconds while the reading runs for hours, so a bar
	   following the job would read "200 queued so far" and then report itself done. */
	Object.assign(runs.describingState, {
		running: true,
		done: 40,
		left: 60,
		fraction: 0.4,
		timeLeft: 'about 10 to 15 minutes',
		status: {}
	});
	await render(status({ enabled: true, ready: true }), true);

	expect(host.querySelector('[role="progressbar"]')).not.toBeNull();
	expect(host.textContent).toContain('40 of 100');
	expect(host.textContent).toContain('About 10 to 15 minutes left');
	expect(host.textContent).not.toContain('queued');
});

it('does not report a failure to start as work in progress', async () => {
	runs.describingState.outcome = 'That could not be started.';
	await render(status({ enabled: true, ready: true }), true);

	expect(host.querySelector('[role="progressbar"]')).toBeNull();
	expect(host.textContent).toContain('That could not be started.');
});

it('names which of the set is arriving, rather than only a percentage', async () => {
	/* Three separate downloads of wildly different sizes, so the fraction alone runs to one and
	   back to zero three times, which reads as a download that keeps failing and starting again. */
	runs.fetching.jobId = 'job-1';
	runs.fetching.fraction = 0.5;
	runs.fetching.note = '2 of 3 - word reader';
	runs.fetching.status = '50%: 2 of 3 - word reader';
	await render(status({ enabled: true, ready: false, problem: 'Not yet.' }), true);

	expect(host.textContent).toContain('2 of 3 - word reader');
});

it('falls back to a plain word when the job has nothing to say yet', async () => {
	runs.fetching.jobId = 'job-1';
	runs.fetching.fraction = 0.2;
	runs.fetching.status = '20%: downloading';
	await render(status({ enabled: true, ready: false, problem: 'Not yet.' }), true);

	expect(host.textContent).toContain('downloading');
});

it('says a run stopped rather than drawing a bar that will never move again', async () => {
	/* Switching the feature off does not cancel what it has already queued: every one of those
	   jobs runs, finds the switch off, and finishes having done nothing. */
	Object.assign(runs.describingState, {
		running: false,
		stopped: true,
		done: 40,
		left: 60,
		status: {}
	});
	await render(status({ enabled: true, ready: true }), true);

	expect(host.querySelector('[role="progressbar"]')).toBeNull();
	expect(host.textContent).toContain("60 files weren't described");
	// And the way out is named: the task's Run now, on Tasks, where every press lives.
	expect(host.textContent?.replace(/\s+/g, ' ')).toContain(
		'To describe the rest, press Run now beside Describe files for Smart Search in Tasks.'
	);
	expect(host.querySelector('a[href="/settings/tasks#tasks.smart-search.when"]')).not.toBeNull();
	expect(whenRow()).not.toBeNull();
});

it('says nothing about a stopped run when none was interrupted', async () => {
	Object.assign(runs.describingState, { running: false, stopped: false, status: {} });
	await render(status({ enabled: true, ready: true }), true);

	expect(host.textContent).not.toContain('were not described');
});

/* The stand-in above answers every field this component reads. */
it('the stand-in answers every field the pane reads off the two runs', async () => {
	const source = readFileSync('src/lib/settings-ui/Semantic.svelte', 'utf8');
	// The stand-in itself, as the component receives it, not the plain object behind it, which a
	// reset can quietly put a field back onto.
	const stood = await import('$lib/jobs/semantic-runs.svelte');
	const answered: Record<string, Set<string>> = {
		modelFetch: new Set(Object.keys(stood.modelFetch)),
		describing: new Set(Object.keys(stood.describing))
	};

	const missing: string[] = [];
	for (const [, store, field] of source.matchAll(/\b(modelFetch|describing)\.([A-Za-z_]+)/g)) {
		if (!answered[store].has(field)) missing.push(`${store}.${field}`);
	}

	expect(missing, 'the pane reads fields the stand-in has no answer for').toEqual([]);
});

/* The pane follows the bus. */
it('re-reads when a setting moves somewhere else', async () => {
	await render(status({ supported: true }), false);
	expect(stateOf(pointer())).toBe('Off');

	const moved: SettingSection[] = JSON.parse(JSON.stringify(SETTINGS));
	moved[0].settings![0].value = true;
	fetchSettings.mockResolvedValue(moved);

	settingChanges.changed();
	flushSync();
	for (let turn = 0; turn < 8; turn += 1) await Promise.resolve();
	flushSync();

	expect(stateOf(pointer())).toBe('On');
});

/* --- moving a library to the new models ------------------------------------------------------ */

function offer(over: Record<string, unknown> = {}) {
	return {
		reading: 'compact',
		target: 'standard',
		under_way: false,
		found_first_now: 83.6,
		found_first_after: 91.4,
		described: 0,
		waiting: 1200,
		download_bytes: 380_000_000,
		disk_bytes: 9_000_000,
		seconds_low: null,
		seconds_high: null,
		running_jobs: 0,
		clearing: 0,
		held_back: 0,
		untried: 0,
		gone: 0,
		unreadable: 0,
		on_hold: false,
		...over
	};
}

function switchRow(): HTMLElement | null {
	return host.querySelector<HTMLElement>('[id="semantic.switch"]');
}

it('offers the new models with what they gain and cost, and starts nothing until pressed', async () => {
	await render(
		status({ enabled: true, ready: true, indexed_frames: 40, switch: offer() } as never),
		true
	);

	const words = switchRow()?.textContent ?? '';
	expect(words).toContain(
		'first 91.4% of the time, compared with 83.6% for the models this library uses now'
	);
	/* What the two sets put first was not measured as one figure: no sentence says it. */
	expect(words).not.toContain('first ten');
	expect(words).toContain(
		'It downloads 380 MB of models and takes about 9.0 MB of extra space until the switch.'
	);
	/* No pace on this device yet: no time at all, never a guess. */
	expect(words).not.toContain('on this device');
	expect(startSemanticSwitch).not.toHaveBeenCalled();

	button('Describe again')?.click();
	await vi.waitFor(() => expect(startSemanticSwitch).toHaveBeenCalledTimes(1), { interval: 1 });
});

/** The Tasks page as the app keeps it, saying this of Smart Search. */
function tasksSay(done: number, total: number, quick: number, slow: number): void {
	const record = { done, total, ends: { quick, slow, unknown: null } };
	imports.tasks = { families: { semantic: { record } } } as never;
}

it('shows how far the pass has got, and Switch now and Stop and remove each ask first', async () => {
	/* The count and the time are the Tasks row's, not the figures the switch came with. */
	tasksSay(310, 1200, 600, 900);
	await render(
		status({
			enabled: true,
			ready: true,
			indexed_frames: 40,
			switch: offer({
				under_way: true,
				described: 300,
				waiting: 900,
				seconds_low: 3000,
				seconds_high: 3600
			})
		} as never),
		true
	);

	const words = switchRow()?.textContent ?? '';
	expect(words).toContain(
		`310 of ${(1200).toLocaleString()} \u00b7 26% \u00b7 About 10 to 15 minutes left`
	);
	expect(words).toContain('takes');

	button('Switch now')?.click();
	flushSync();
	expect(switchSemanticNow).not.toHaveBeenCalled();
	expect(document.body.textContent).toContain("there's no going back");

	button('Stop and delete')?.click();
	flushSync();
	expect(stopSemanticSwitch).not.toHaveBeenCalled();
	expect(document.body.textContent).toContain('Smart Search keeps the models it uses now');
});

it('says the old descriptions are being cleared after the switch, with no button to go back', async () => {
	await render(
		status({
			enabled: true,
			ready: true,
			indexed_frames: 40,
			switch: offer({ reading: 'standard', clearing: 2 })
		} as never),
		true
	);

	expect(host.textContent).toContain(
		'Switched to the new models. Deleting the old descriptions: 2 files left.'
	);
	expect(button('Stop and delete')).toBeUndefined();
	expect(switchRow()).toBeNull();
});

it('draws nothing of the switch for a library on the new models', async () => {
	await render(status({ enabled: true, ready: true, indexed_frames: 40 }), true);

	expect(switchRow()).toBeNull();
	expect(host.textContent).not.toContain('new models');
});

/** The pane part way through a switch-over none of whose tasks is queued or running. */
async function atRest(over: Record<string, unknown>) {
	const going = offer({ under_way: true, described: 1190, ...over });
	await render(
		status({ enabled: true, ready: true, indexed_frames: 40, switch: going } as never),
		true
	);
	return switchRow()?.textContent?.replace(/\s+/g, ' ') ?? '';
}

it('says which files were tried and not described, and offers to try them again', async () => {
	expect(await atRest({ waiting: 10, held_back: 10 })).toContain(
		"10 files couldn't be described with the new models, and may be on a drive that isn't connected. Press Describe again to try them again, or Switch now to use the new models anyway."
	);
	expect(button('Switch now')).toBeUndefined();

	button('Describe again')?.click();
	await vi.waitFor(() => expect(startSemanticSwitch).toHaveBeenCalledTimes(1), { interval: 1 });
});

it.each([
	[12, "12 files aren't described with the new models yet, and nothing is queued for them."],
	[1, "1 file isn't described with the new models yet, and nothing is queued for it."]
])('never says of %i files nothing tried that they could not be described', async (n, words) => {
	const said = await atRest({ waiting: n, untried: n });

	expect(said).toContain(words);
	expect(said).not.toContain("couldn't be described");
	expect(button('Describe again')).toBeDefined();
	switchRow()?.querySelector<HTMLButtonElement>('[aria-label="More for the new models"]')?.click();
	flushSync();
	const items = [...document.body.querySelectorAll<HTMLElement>('[role="menuitem"]')];
	expect(items.map(wordsOn)).toEqual(['Switch now']);
});

it.each([
	[3, 0, '3 files that are no longer in your library folders.'],
	[1, 0, '1 file that is no longer in your library folders.'],
	[0, 1, "1 file that it can't read."],
	[3, 1, "3 files that are no longer in your library folders or 1 file that it can't read."]
])('counts apart the files Sift does not wait for: %i and %i', async (gone, unreadable, said) => {
	const words = await atRest({ waiting: 0, gone, unreadable });

	expect(words).toContain(`Sift doesn't wait for ${said}`);
	expect(words).not.toContain("couldn't be described");
	// Nothing is left to describe, so the one press is the switch itself.
	expect(button('Switch now')).toBeDefined();
});

it('offers Switch now alone while files are being described', async () => {
	await atRest({ waiting: 10, running_jobs: 4 });

	expect(button('Switch now')).toBeDefined();
	expect(button('Describe again')).toBeUndefined();
});

it('opens the files that hold the switch back from their count', async () => {
	semanticHeldBack.mockResolvedValue({ total: 1, files: [{ id: 'A1', name: 'clip.mp4' }] });
	await render(
		status({
			enabled: true,
			ready: true,
			indexed_frames: 40,
			switch: offer({ under_way: true, described: 1190, waiting: 0, held_back: 10 })
		} as never),
		true
	);

	button('Show which')?.click();
	await vi.waitFor(() => expect(semanticHeldBack).toHaveBeenCalledWith(50, 0), { interval: 1 });
	expect(drilldown.title).toBe("Files the new models couldn't describe");
	drilldown.close();
});

it('names and links the one file that holds the switch back', async () => {
	await render(
		status({
			enabled: true,
			ready: true,
			indexed_frames: 40,
			switch: offer({
				under_way: true,
				waiting: 0,
				held_back: 1,
				held_back_file: { id: 'A1', name: 'clip.mp4' }
			})
		} as never),
		true
	);

	expect(switchRow()?.textContent?.replace(/\s+/g, ' ')).toContain(
		"clip.mp4 couldn't be described with the new models"
	);
	expect(switchRow()?.querySelector('a')?.getAttribute('href')).toBe('/asset/A1');
	expect(button('Show which')).toBeUndefined();
});

it('counts and names nothing where no file that holds the switch back may be shown', async () => {
	await render(
		status({
			enabled: true,
			ready: true,
			indexed_frames: 40,
			switch: offer({ under_way: true, waiting: 0, held_back: 0, held_back_unseen: true })
		} as never),
		true
	);

	expect(switchRow()?.textContent).toContain(
		"Some files aren't described with the new models yet."
	);
	expect(switchRow()?.textContent).not.toMatch(/\d+ files?/);
});

it('says a canceled pass is on hold, and Describe again carries it on', async () => {
	await render(
		status({
			enabled: true,
			ready: true,
			indexed_frames: 40,
			switch: offer({
				under_way: true,
				described: 300,
				waiting: 900,
				held_back: 900,
				seconds_low: 3000,
				seconds_high: 3600,
				on_hold: true
			})
		} as never),
		true
	);

	const words = switchRow()?.querySelector('.foot')?.textContent ?? '';
	expect(words).toContain(
		'Describing with the new models is on hold because its tasks were canceled.'
	);
	expect(words).not.toContain("isn't connected");
	expect(words).not.toContain('This runs in the background');
	expect(words).not.toContain(' left');
	expect(button('Stop and delete')).toBeDefined();

	switchRow()?.querySelector<HTMLButtonElement>('[aria-label="More for the new models"]')?.click();
	flushSync();
	const now = [...document.body.querySelectorAll<HTMLElement>('[role="menuitem"]')].find(
		(each) => wordsOn(each) === 'Switch now'
	);
	expect(now).toBeDefined();

	button('Describe again')?.click();
	await vi.waitFor(() => expect(startSemanticSwitch).toHaveBeenCalledTimes(1), { interval: 1 });
	expect(switchSemanticNow).not.toHaveBeenCalled();
});

it('offers no download where the models are not what is in the way', async () => {
	await render(
		status({ enabled: true, why: 'gpu_stopped', problem: 'An NVIDIA GPU stopped answering.' }),
		true
	);

	expect(host.textContent).toContain('An NVIDIA GPU stopped answering.');
	expect(host.querySelector('[id="semantic.download"]')).toBeNull();
});

/* The search box's greyed Smart Search leads to the Download row, which is drawn only while the
 * models are missing: a press that lands late says so rather than "isn't on this page". */
it.each([
	['off', false, 'is hidden while'],
	['ready', true, 'Sift already downloaded the Smart Search models.']
])('explains the Download row where it is not drawn: %s', async (_when, on, says) => {
	const show = vi.spyOn(toasts, 'show');
	const scrolled = Element.prototype.scrollIntoView;
	Element.prototype.scrollIntoView = vi.fn();
	const pane = document.createElement('div');
	pane.className = 'section-body';
	document.body.append(pane);
	try {
		await render(status({ enabled: on, ready: on }), on);
		void revealSetting('semantic.download');
		await vi.advanceTimersByTimeAsync(200);
		expect(show).toHaveBeenCalledWith(expect.stringContaining(says));
	} finally {
		Element.prototype.scrollIntoView = scrolled;
		pane.remove();
	}
});

it('draws the settings again once a re-read succeeds after one that failed', async () => {
	await render(status({ enabled: true, ready: true }), true);
	fetchSettings.mockRejectedValueOnce(new Error('down'));
	settingChanges.changed();
	await vi.advanceTimersByTimeAsync(5_000);
	flushSync();
	expect(host.textContent).toContain("These settings couldn't be loaded.");

	settingChanges.changed();
	await vi.advanceTimersByTimeAsync(5_000);
	flushSync();
	expect(host.textContent).not.toContain("These settings couldn't be loaded.");
	expect(toggle()).not.toBeNull();
});

it('says it is still checking the device, then where it runs, with nothing pressed', async () => {
	await render(status({ enabled: true, ready: true, device_checking: true }), true);
	expect(host.textContent).toContain(
		'Sift is still checking whether the models run on the GPU or the CPU.'
	);

	semanticStatus.mockResolvedValue(status({ enabled: true, ready: true }));
	await tick();
	expect(host.textContent).toContain('Ready. Running on the CPU.');
	expect(host.textContent).not.toContain('still checking');

	const asked = semanticStatus.mock.calls.length;
	await tick();
	await tick();
	expect(semanticStatus).toHaveBeenCalledTimes(asked);
});
