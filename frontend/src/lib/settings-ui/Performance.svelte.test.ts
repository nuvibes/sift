import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import type { SettingSection } from '$lib/settings-ui/settings';
import type { ServerHealth } from '$lib/shell/health';
import type { Recommendation, SelfTest } from '$lib/shell/selftest';
import Performance from './Performance.svelte';
import DrilldownPage from './DrilldownPage.svelte';
import { COPY, RUN_SECONDS } from './Performance.search';
import { dayOf } from '$lib/shell/when';
import { drilldown } from './drilldown.svelte';
import { readFileSync } from 'node:fs';
import { api } from '$lib/api/client';
import { jobChanges } from '$lib/library/changes.svelte';
import { applyStyles, removeStyles } from '$lib/design/testing-styles';

/* The Performance screen: the device, the benchmark, whether Sift is keeping up, and the figures
 * for a bug report. */

const fetchSettings = vi.fn<() => Promise<SettingSection[]>>();
const saveSettings = vi.fn<(values: Record<string, unknown>) => Promise<void>>();
let drawn: Record<string, unknown> | undefined;
const fetchHealth = vi.fn<() => Promise<ServerHealth | null>>();
const fetchSelfTest = vi.fn<() => Promise<SelfTest>>();
const startSelfTest = vi.fn<() => Promise<SelfTest>>();

vi.mock('$lib/settings-ui/settings', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/settings-ui/settings')>()),
	fetchSettings: () => fetchSettings(),
	saveSettings: (values: Record<string, unknown>) => saveSettings(values),
	// A rating is drawn wherever this reaches, and the rating scale registers its watcher at module
	// scope.
	onSettingsSaved: vi.fn()
}));

vi.mock('$lib/shell/health', () => ({
	fetchHealth: () => fetchHealth()
}));

/* The machine probe, which is its own admin-only route rather than part of the settings. */
const machine = vi.fn<(url?: string) => Promise<unknown>>();
const posted = vi.fn<(url: string) => Promise<unknown>>();
const copied = vi.hoisted(() => vi.fn(async () => true));
vi.mock('$lib/shell/clipboard', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/shell/clipboard')>()),
	copyText: copied
}));
vi.mock('$lib/api/client', async (importOriginal) => {
	const actual = await importOriginal<typeof import('$lib/api/client')>();
	return {
		...actual,
		api: {
			...actual.api,
			get: (url: string) => machine(url),
			post: (url: string) => posted(url)
		}
	};
});

/* The shell, which is the only thing that can say what computer this window is on. */
const localHardware = vi.hoisted(() => vi.fn(async () => null as unknown));
/* Whether this page is inside the desktop application at all. */
const isDesktop = vi.hoisted(() => vi.fn(() => true));

vi.mock('$lib/bridge', () => ({
	bridge: { localHardware, isDesktop }
}));

vi.mock('$lib/shell/selftest', () => ({
	fetchSelfTest: () => fetchSelfTest(),
	startSelfTest: () => startSelfTest(),
	POLL_MS: 1
}));

const PERFORMANCE: SettingSection = {
	name: 'Performance',
	settings: [
		{
			key: 'performance.worker_count',
			value: 0,
			label: 'How many jobs run at the same time',
			help: '0 lets Sift choose.',
			minimum: 0,
			maximum: 64,
			scope: 'app'
		},
		/* Recognition's budget: a CHOICE, and a number drawn only while the choice is `share`. */
		{
			key: 'faces.machine_budget',
			value: 'share',
			label: 'When recognition may work',
			help: 'How much of this machine recognition may use, and when.',
			choices: ['share', 'idle', 'nightly', 'threads'],
			choice_labels: ['Share', 'Idle', 'Overnight', 'Fixed threads'],
			scope: 'app'
		},
		{
			key: 'faces.core_share',
			value: 50,
			label: 'Share of the machine to use',
			help: 'Taking the whole machine makes everything else on it feel broken.',
			minimum: 10,
			maximum: 100,
			unit: '%',
			scope: 'app'
		},
		/* Sent by an older server. Never drawn here, in any mode: quiet hours are on Tasks, and
		   the pane links there. */
		{
			key: 'faces.nightly_from',
			value: '23:00',
			label: 'Start at',
			help: 'Twenty-four hour clock.',
			scope: 'app'
		}
	]
};

/* A machine with a card in it. The readout is the only thing that reads this, and what it says
   about the two expensive features comes from their SETTINGS, not from here. */
const MACHINE = {
	cpu_model: 'A processor',
	cpu_count: 8,
	total_ram_bytes: 17_179_869_184,
	cuda: true,
	rocm: false,
	gpu_name: 'A graphics card',
	gpu_cards: [{ name: 'A graphics card', vram_bytes: null, can_compute: true }],
	gpu_driver: null,
	transcode_encoders: [],
	warnings: []
};

/* THE TWO DEVICE SETTINGS LIVE IN OTHER SECTIONS, and that is the whole point of these fixtures. */
const SMART_SEARCH: SettingSection = {
	name: 'Smart Search',
	settings: [
		{ key: 'semantic.device', value: 'nvidia', label: 'Run Smart Search on', scope: 'app' }
	]
};
const IDENTIFY: SettingSection = {
	name: 'Identify',
	settings: [{ key: 'faces.device', value: 'cpu', label: 'Run recognition on', scope: 'app' }]
};

let host: HTMLElement;

async function render(sections: SettingSection[] = [PERFORMANCE]) {
	fetchSettings.mockResolvedValue(sections);
	saveSettings.mockResolvedValue(undefined);
	host = document.createElement('div');
	document.body.append(host);
	drawn = mount(Performance, { target: host });
	/* The sub-page is mounted beside the pane, exactly as the settings shell mounts it: what
	   Sift builds ahead is a `PresetGroup`, and its rows are drawn by the SHELL rather than by
	   the pane. */
	mount(DrilldownPage, { target: host, props: { behind: 'Performance' } });
	/* onMount kicks off an async load: let the settings read land and the DOM settle. */
	await vi.waitFor(() => expect(fetchSettings).toHaveBeenCalled());
	await new Promise((settled) => setTimeout(settled, 0));
	flushSync();
}

/* A machine that will not describe itself, which is the ordinary case for every test here but
   the two about the readout. */
beforeEach(() => {
	machine.mockRejectedValue(new Error('nothing is answering'));
});

afterEach(() => {
	/* The open sub-page is MODULE state, so it outlives the host it was drawn in and the next
	   test would start with the last one's page already up. */
	drilldown.close();
	machine.mockReset();
	fetchSettings.mockReset();
	saveSettings.mockReset();
	fetchHealth.mockReset();
	fetchSelfTest.mockReset();
	startSelfTest.mockReset();
	host?.remove();
});

describe('the performance screen', () => {
	it('draws how much Sift does at the same time as one row, its numbers on a page behind its Edit', async () => {
		/* Concurrency is beside the step back that lowers it, not beside the stages on
		   Importing. */
		await render();

		const row = host.querySelector('[id="performance.concurrency"]');
		expect(row?.textContent).toContain('Concurrency');
		expect(host.querySelector('[id="performance.worker_count"]')).toBeNull();
		expect(host.textContent).not.toContain('Offer to measure');

		row?.querySelector<HTMLButtonElement>('button[aria-label="Edit concurrency"]')?.click();
		flushSync();
		await vi.waitFor(() =>
			expect(host.querySelector('[id="performance.worker_count"]')).not.toBeNull()
		);
		expect(drilldown.title).toBe('Concurrency');
		// The budget's own row, and the number that belongs to its answer; never quiet hours' times.
		expect(host.querySelector('[id="faces.machine_budget"]')).not.toBeNull();
		expect(host.querySelector('[id="faces.core_share"]')).not.toBeNull();
		expect(host.querySelector('[id="faces.nightly_from"]')).toBeNull();
		expect(host.querySelector('[data-testid="quiet-hours-link"]')).toBeNull();
	});

	it('opens Concurrency for a deep link to any of its numbers', async () => {
		await render();
		for (const key of ['performance.worker_count', 'faces.machine_budget', 'faces.thread_count']) {
			drilldown.close();
			flushSync();
			expect(drilldown.reveal(key), key).toBe(true);
			flushSync();
			expect(drilldown.title, key).toBe('Concurrency');
		}
	});

	it('draws the one setting it owns: stepping back while the computer is in use', async () => {
		/* Filed under Performance by the registry and drawn here, on by default. */
		const stepBack: SettingSection = {
			name: 'Performance',
			settings: [
				{
					key: 'performance.step_back_while_used',
					value: true,
					label: "Use fewer system resources while you're working",
					help: 'While you are typing or moving the mouse, Sift runs half as many tasks.',
					scope: 'app'
				}
			]
		};
		await render([stepBack]);

		expect(host.textContent).toContain("Use fewer system resources while you're working");
		const toggle = host.querySelector<HTMLElement>('[role="switch"]');
		expect(toggle?.getAttribute('aria-checked')).toBe('true');
		toggle!.click();
		await vi.waitFor(() =>
			expect(saveSettings).toHaveBeenCalledWith({ 'performance.step_back_while_used': false })
		);
	});

	it('draws the share of this device the step back keeps to, beside its switch', async () => {
		const stepBack: SettingSection = {
			name: 'Performance',
			settings: [
				{
					key: 'performance.step_back_while_used',
					value: true,
					label: "Use fewer system resources while you're working",
					help: 'While you are typing or moving the mouse, Sift uses a share of this device.',
					scope: 'app'
				},
				{
					key: 'performance.step_back_share',
					value: 25,
					label: 'System resource usage in eco mode',
					help: 'How much of this device background tasks use.',
					minimum: 10,
					maximum: 100,
					unit: '%',
					scope: 'app'
				}
			]
		};
		await render([stepBack]);

		expect(host.textContent).toContain('System resource usage in eco mode');
		expect(host.querySelector('[id="performance.step_back_share"]')).not.toBeNull();
	});

	it('reads what each feature runs on from ITS OWN SECTION, not from this one', async () => {
		/* THE FAULT THIS GUARDS, in one sentence: the table saying "CPU" on a machine set to use
		 * the card, because the two settings were looked up in the Performance section and they
		 * are not in it. */
		machine.mockResolvedValue(MACHINE);
		await render([PERFORMANCE, SMART_SEARCH, IDENTIFY]);

		const rows = new Map(
			[...host.querySelectorAll('.readings > div')].map((row) => [
				row.querySelector('dt')?.textContent?.trim(),
				row.querySelector('dd')?.textContent?.trim()
			])
		);
		expect(rows.get('Smart Search')).toBe('GPU');
		expect(rows.get('Recognizing faces')).toBe('CPU');
	});

	it('draws each fact as one row with one unbroken line, in the shape of every fact row', async () => {
		/* The line is the ROW's, so it runs under the name and the value alike; a line per cell
		   would leave a gap between the two halves of every fact. */
		machine.mockResolvedValue(MACHINE);
		await render([PERFORMANCE]);
		const rows = [...host.querySelectorAll<HTMLElement>('.readings > div')];
		expect(rows.length).toBeGreaterThan(1);
		applyStyles(readFileSync('src/lib/settings-ui/Readings.svelte', 'utf8'), rows[0]);
		try {
			// The unit environment keeps a logical border as written, so it is read that way.
			const line = (element: Element) =>
				/\bsolid\b/.test(getComputedStyle(element).getPropertyValue('border-block-start'));
			const second = getComputedStyle(rows[1]);
			expect(line(rows[1]), 'the row draws no line').toBe(true);
			expect(line(rows[0]), 'the first fact draws a line').toBe(false);
			const name = rows[1].querySelector('dt')!;
			const value = rows[1].querySelector('dd')!;
			expect(line(name), 'the name draws its own line').toBe(false);
			expect(line(value), 'the value draws its own line').toBe(false);
			expect(getComputedStyle(name).fontWeight).toBe('600');
			expect(getComputedStyle(value).textAlign).toBe('end');
			expect(second.display).toBe('grid');
		} finally {
			removeStyles();
		}
	});

	it('says nothing at all about a feature whose setting it cannot see', async () => {
		/* A missing key must not come back as "CPU" just because it is not the string `nvidia`. */
		machine.mockResolvedValue(MACHINE);
		await render([PERFORMANCE]);

		const names = [...host.querySelectorAll('.readings > div dt')].map((one) =>
			one.textContent?.trim()
		);
		expect(names).not.toContain('Smart Search');
		expect(names).not.toContain('Recognizing faces');
		// The one that is read off the machine rather than off a setting is still there.
		expect(names).toContain('Converting video');
	});
});

/* IS SIFT KEEPING UP: one sentence, and the four instruments behind Details. */

const QUIET: ServerHealth = {
	loop: { worstLagSeconds: 0.04, heldCount: 0 },
	threads: { worstWaitSeconds: 0.01, fullCount: 0, waitingSeconds: 0 },
	database: {
		worstWaitSeconds: 0.01,
		fullCount: 0,
		waitingSeconds: 0,
		readers: 16,
		pointReadsInline: true,
		pointReadMicroseconds: 2,
		sweeping: null
	},
	queue: { worstSeconds: 0.01, latestSeconds: 0, overCount: 0 },
	work: [],
	widest: [],
	confinement: null
};

async function show(health: ServerHealth | null) {
	fetchHealth.mockResolvedValue(health);
	await render();
	if (health) {
		await vi.waitFor(() => expect(host.querySelector('[data-testid="keeping-up"]')).not.toBeNull());
	}
	flushSync();
}

function block(): HTMLElement | null {
	return host.querySelector('[data-testid="keeping-up"]');
}

function verdict(): string {
	return host.querySelector('[data-testid="keeping-up-verdict"]')?.textContent?.trim() ?? '';
}

function row(kind: string): HTMLElement | null {
	return host.querySelector(`[data-testid="keeping-up-readings"] tr[data-kind="${kind}"]`);
}

describe('is Sift keeping up', () => {
	it('is absent for anyone the server does not answer', async () => {
		// A guest gets no reading at all, so there is nothing to draw, not a zero, which would read
		// as "measured, and fine".
		await show(null);

		expect(block()).toBeNull();
	});

	it('says yes for a device that has never had to wait', async () => {
		await show(QUIET);

		expect(block()?.querySelector('h2')?.textContent).toContain('Is Sift keeping up?');
		expect(verdict()).toBe("Yes. Sift hasn't frozen or slowed down since it started.");
		expect(block()?.querySelectorAll('.verdict.bad')).toHaveLength(0);
	});

	it('names the worst reading since start, in the words of the thing that was slow', async () => {
		await show({
			...QUIET,
			loop: { worstLagSeconds: 1.78, heldCount: 4 },
			threads: { worstWaitSeconds: 0.6, fullCount: 9, waitingSeconds: 0 }
		});

		expect(verdict()).toBe(
			'Not always. Sift has frozen 4 times since it started, for up to 1.8 seconds.'
		);
		// History, not a fault happening now: the sentence is not marked.
		expect(block()?.querySelectorAll('.verdict.bad')).toHaveLength(0);
	});

	it("leaves the benchmark's own stalls out of the count and says how many it caused", async () => {
		fetchSelfTest.mockResolvedValue({ ...MEASURED, held_while_measuring: 21 });
		await show({ ...QUIET, loop: { worstLagSeconds: 3.6, heldCount: 52 } });
		await vi.waitFor(() => expect(verdict()).toContain('during the benchmark on purpose'));

		expect(verdict()).toBe(
			'Not always. Sift has frozen 31 times since it started, for up to 3.6 seconds. ' +
				"Sift slowed down 21 times during the benchmark on purpose, so this doesn't include it."
		);
	});

	it('picks the longest wait, not the most frequent', async () => {
		await show({
			...QUIET,
			loop: { worstLagSeconds: 0.3, heldCount: 40 },
			database: { ...QUIET.database!, worstWaitSeconds: 8.4, fullCount: 1 }
		});

		expect(verdict()).toContain(
			'Pages have had to wait for the database 1 time since Sift started, for up to 8.4 seconds'
		);
		expect(verdict()).toContain('8.4 seconds');
	});

	it('puts what is happening NOW ahead of anything in the past', async () => {
		await show({
			...QUIET,
			loop: { worstLagSeconds: 9, heldCount: 3 },
			threads: { worstWaitSeconds: 2.0, fullCount: 9, waitingSeconds: 1.9 }
		});

		expect(verdict()).toBe(
			'Not right now. Video and file tasks have been waiting for 1.9 seconds, so videos may stutter.'
		);
		expect(block()?.querySelectorAll('.verdict.bad')).toHaveLength(1);
		expect(block()?.textContent).toContain(
			'To free up the computer running Sift, lower the numbers in Concurrency.'
		);
	});

	it('says a backed-up queue is slow screens, right now', async () => {
		await show({ ...QUIET, queue: { worstSeconds: 9.7, latestSeconds: 2.4, overCount: 51 } });

		expect(verdict()).toBe('Not right now. Sift is 2.4 seconds behind, so pages load slowly.');
	});

	it('draws one row per reading behind Details, each with its longest, times and now', async () => {
		await show({
			...QUIET,
			threads: { worstWaitSeconds: 1.4, fullCount: 6, waitingSeconds: 0 }
		});

		const details = host.querySelector('[id="performance.details"]');
		expect(details?.tagName).toBe('DETAILS');
		// The one fold, not a disclosure drawn by hand.
		expect(details?.classList.contains('fold')).toBe(true);
		expect(details?.querySelector('summary')?.textContent).toBe('See the details');
		const cells = [...(row('threads')?.querySelectorAll('th, td') ?? [])].map((one) =>
			one.textContent?.trim()
		);
		expect(cells).toEqual(['Video and file work', '1.4 seconds', '6', 'clear']);
		// Two marked, not three: nothing is waiting at this moment.
		expect(row('threads')?.querySelectorAll('td.bad')).toHaveLength(2);
		// The app's own heartbeat has no live reading: a held loop cannot report until it is free.
		expect(row('loop')?.querySelectorAll('td')[2]?.textContent?.trim()).toBe('');
	});

	it('leaves out a reading an older server does not send, rather than drawing it as zero', async () => {
		await show({ ...QUIET, threads: null, database: null, queue: null });

		expect(row('loop')).not.toBeNull();
		expect(row('threads')).toBeNull();
		expect(row('database')).toBeNull();
		expect(row('queue')).toBeNull();
		expect(verdict()).toContain('Yes.');
	});

	it('says the database is on a slow disk when that is what the start-up reading found', async () => {
		await show({
			...QUIET,
			database: { ...QUIET.database!, pointReadsInline: false, pointReadMicroseconds: 401.5 }
		});

		const said = host.querySelector('[data-testid="point-reads-verdict"]')?.textContent ?? '';
		expect(said).toContain('402');
		expect(said).toContain('local disk');
	});

	/* PROGRAMS THAT RAN WITHOUT THEIR PROTECTION: a fault beside the verdict, each reason in plain
	 * words. A library on a network share is expected to lose it, so that alone is not marked. */
	function unprotected(): HTMLElement | null {
		return host.querySelector('[data-testid="unprotected"]');
	}

	it('says nothing while every program ran with its protection', async () => {
		await show({ ...QUIET, confinement: { lost: 0, byWhy: {} } });
		expect(unprotected()).toBeNull();
	});

	it('says nothing where there is no protection to lose', async () => {
		await show({ ...QUIET, confinement: null });
		expect(unprotected()).toBeNull();
	});

	it('says how many ran without it, and why, in plain words', async () => {
		await show({
			...QUIET,
			confinement: { lost: 6, byWhy: { 'ffmpeg.exe': 1, share: 4, unavailable: 1 } }
		});

		expect(unprotected()?.querySelector('.verdict')?.textContent?.trim()).toBe(
			COPY.keepingUp.unprotected.lead('6 times')
		);
		expect(
			[...(unprotected()?.querySelectorAll('li') ?? [])].map((one) => one.textContent?.trim())
		).toEqual([
			'A file on a network share, which is expected when the library lives on one: 4 times',
			"ffmpeg.exe can't start with limited permissions: 1 time",
			'Windows refused the limited permissions: 1 time'
		]);
		expect(unprotected()?.querySelectorAll('.verdict.bad')).toHaveLength(1);
	});

	it('says a network share as information, not as a fault', async () => {
		await show({ ...QUIET, confinement: { lost: 2, byWhy: { share: 2 } } });

		expect(unprotected()).not.toBeNull();
		expect(unprotected()?.querySelectorAll('.verdict.bad')).toHaveLength(0);
	});

	it('names the pass reading the whole library, and how many connections screens share', async () => {
		await show({
			...QUIET,
			database: { ...QUIET.database!, sweeping: 'duplicate fingerprints' }
		});

		expect(host.querySelector('[data-testid="sweeping"]')?.textContent).toContain(
			'duplicate fingerprints'
		);
		expect(block()?.textContent).toContain('Screens reading the database');
	});
});

/* Measuring the machine. */

const MEASURED: SelfTest = {
	job_id: null,
	running: false,
	rounds: 5,
	step: null,
	seconds_left: null,
	whole_seconds: 299,
	whole_timed: false,
	finished: true,
	measured: true,
	progress: null,
	share_reads_now: 0,
	whole_to_come: false,
	whole_due: false,
	held_while_measuring: 0,
	full_while_measuring: 0,
	notes: [],
	warnings: [],
	card: null,
	models: [],
	measurement: {
		cores: 8,
		levels: [{ at_once: 2, seconds: 4, finished: 2, per_second: 0.5, responsive: true }],
		failed: null,
		storages: [],
		decode: null
	},
	recommendations: [
		{
			key: 'performance.generation_limit',
			label: 'How many previews are generated at the same time',
			current: 4,
			suggested: 2,
			reason: 'Measured directly.',
			differs: true,
			sure: true
		}
	],
	stands_from: null
};

describe('testing this machine', () => {
	/* What a case leaves out is the test's at rest: no figures, no progress, no task. */
	type Said = Omit<SelfTest, 'measurement' | 'progress' | 'job_id'> &
		Partial<Pick<SelfTest, 'measurement' | 'progress' | 'job_id'>>;
	async function withTest(state: Said | null) {
		fetchHealth.mockResolvedValue(null);
		if (state === null) fetchSelfTest.mockRejectedValue(new Error('not an admin'));
		else
			fetchSelfTest.mockResolvedValue({
				measurement: null,
				progress: null,
				job_id: null,
				...state
			});
		await render();
		flushSync();
		await vi.waitFor(() => expect(fetchSelfTest).toHaveBeenCalled());
		flushSync();
	}

	/* The apply button, found by what it SAYS rather than by a class. */
	function applyButton(): HTMLButtonElement | null {
		const buttons = [...(panel()?.querySelectorAll('button') ?? [])] as HTMLButtonElement[];
		return buttons.find((one) => /^\s*(Use the|Saving)/.test(one.textContent ?? '')) ?? null;
	}

	function panel(): HTMLElement | null {
		return host.querySelector('[data-testid="self-test"]');
	}

	it('is absent for anyone the server will not answer', async () => {
		await withTest(null);

		expect(panel()).toBeNull();
	});

	it('offers the test on a machine that has never run one', async () => {
		await withTest({
			stands_from: null,
			running: false,
			rounds: 5,
			step: null,
			seconds_left: null,
			whole_seconds: 299,
			whole_timed: false,
			finished: false,
			measured: false,
			share_reads_now: 0,
			whole_to_come: false,
			whole_due: false,
			held_while_measuring: 0,
			full_while_measuring: 0,
			notes: [],
			warnings: [],
			card: null,
			models: [],
			measurement: null,
			recommendations: []
		});

		expect(
			[...(panel()?.querySelectorAll('button') ?? [])].map((one) => one.textContent).join(' ')
		).toContain('Run the benchmark');
	});

	/* THE TEST NEVER RUNS UNASKED, so the pane has to say what is waiting on it, and has to stop
	 * saying it the moment there are rates on file. */
	it('says what is waiting on the test while this machine has never been measured', async () => {
		await withTest({
			stands_from: null,
			running: false,
			rounds: 5,
			step: null,
			seconds_left: null,
			whole_seconds: 299,
			whole_timed: false,
			finished: false,
			measured: false,
			share_reads_now: 0,
			whole_to_come: false,
			whole_due: false,
			held_while_measuring: 0,
			full_while_measuring: 0,
			notes: [],
			warnings: [],
			card: null,
			models: [],
			measurement: null,
			recommendations: []
		});

		expect(panel()?.querySelector('[data-testid="self-test-unmeasured"]')?.textContent).toContain(
			'The benchmark runs when you add your first folder.'
		);
	});

	it('and says nothing of the kind once this machine has rates on file', async () => {
		await withTest({
			stands_from: null,
			running: false,
			rounds: 5,
			step: null,
			seconds_left: null,
			whole_seconds: 299,
			whole_timed: false,
			finished: false,
			measured: true,
			share_reads_now: 0,
			whole_to_come: false,
			whole_due: false,
			held_while_measuring: 0,
			full_while_measuring: 0,
			notes: [],
			warnings: [],
			card: null,
			models: [],
			measurement: null,
			recommendations: []
		});

		expect(panel()?.querySelector('[data-testid="self-test-unmeasured"]')).toBeNull();
	});

	it('picks up a run that was already going before the screen was opened', async () => {
		// The run belongs to the server, not to this tab.
		await withTest({
			stands_from: null,
			running: true,
			rounds: 5,
			step: null,
			seconds_left: null,
			whole_seconds: 299,
			whole_timed: false,
			finished: false,
			measured: false,
			share_reads_now: 0,
			whole_to_come: false,
			whole_due: false,
			held_while_measuring: 0,
			full_while_measuring: 0,
			notes: [],
			warnings: [],
			card: null,
			models: [],
			measurement: null,
			recommendations: []
		});

		expect(panel()?.querySelector('[data-testid="self-test-running"]')).not.toBeNull();
		expect(panel()?.querySelector('button.measure')).toBeNull();
	});

	/* A RUN IN FLIGHT HAS TO LOOK LIKE ONE, for all of its two to four minutes. */
	it('hears a run that starts while the screen is open, and follows it to its end', async () => {
		// A first folder added anywhere starts one: the queue's own bell says so.
		await withTest({ ...MEASURED, measured: false, finished: false, measurement: null });
		const left = () => panel()?.querySelector('[data-testid="benchmark-left"]')?.textContent;
		expect(left()).toBeUndefined();

		const going = { ...MEASURED, measurement: null, running: true, job_id: 'job-7' };
		fetchSelfTest.mockResolvedValue({ ...going, step: 'encoding', seconds_left: 590 });
		jobChanges.changed();
		flushSync();
		await vi.waitFor(() => expect(left()?.trim()).toBe('Up to 10 minutes left.'));

		// The run is asked for by its own watch from here, and its end is seen.
		fetchSelfTest.mockResolvedValue(MEASURED);
		await vi.waitFor(() => expect(left()).toBeUndefined());
		expect(panel()?.querySelector('[data-testid="self-test-running"]')).toBeNull();
	});

	it('asks nothing more of a run going on once the page is left', async () => {
		await withTest({ ...MEASURED, running: true, job_id: 'job-7' });
		await vi.waitFor(() => expect(fetchSelfTest.mock.calls.length).toBeGreaterThan(2));
		await unmount(drawn!);
		const asked = fetchSelfTest.mock.calls.length;
		await new Promise((done) => setTimeout(done, 40));
		expect(fetchSelfTest.mock.calls.length).toBe(asked);
	});

	it('stays away at a bell where the server would not answer the first time', async () => {
		await withTest(null);
		fetchSelfTest.mockResolvedValue({ ...MEASURED, running: true, job_id: 'job-7' });
		jobChanges.changed();
		flushSync();
		await new Promise((done) => setTimeout(done, 20));
		flushSync();
		expect(panel()).toBeNull();
	});

	it('and says how far through it is, from what the server has already measured', async () => {
		await withTest({
			stands_from: null,
			running: true,
			rounds: 5,
			step: null,
			seconds_left: null,
			whole_seconds: 299,
			whole_timed: false,
			finished: false,
			measured: false,
			share_reads_now: 0,
			whole_to_come: false,
			whole_due: false,
			held_while_measuring: 0,
			full_while_measuring: 0,
			notes: [],
			warnings: [],
			card: null,
			models: [],
			progress: {
				cores: 16,
				failed: null,
				levels: [
					{ at_once: 1, seconds: 20, finished: 1, per_second: 0.05, responsive: true },
					{ at_once: 2, seconds: 21, finished: 2, per_second: 0.1, responsive: true }
				],
				storages: [],
				decode: null
			},
			recommendations: []
		});

		const said = panel()?.querySelector('[data-testid="self-test-rounds"]')?.textContent ?? '';
		expect(said).toContain('Round 3 of up to 5');
		/* And a bar, because a sentence that changes every twenty seconds is easy to miss and a
		   bar that moves is not. */
		const bar = panel()?.querySelector(
			'[role="progressbar"][aria-label="Benchmarking the computer running Sift"]'
		);
		expect(bar?.getAttribute('aria-valuenow')).toBe('2');
		expect(bar?.getAttribute('aria-valuemax')).toBe('5');
	});

	/* Before the first level lands there is nothing measured, and the count still has to be
	   honest: round one, of up to five. */
	it('and reads as the first round before anything has been measured', async () => {
		await withTest({
			stands_from: null,
			running: true,
			rounds: 5,
			step: null,
			seconds_left: null,
			whole_seconds: 299,
			whole_timed: false,
			finished: false,
			measured: false,
			share_reads_now: 0,
			whole_to_come: false,
			whole_due: false,
			held_while_measuring: 0,
			full_while_measuring: 0,
			notes: [],
			warnings: [],
			card: null,
			models: [],
			measurement: null,
			recommendations: []
		});

		expect(panel()?.querySelector('[data-testid="self-test-rounds"]')?.textContent).toContain(
			'Round 1 of up to 5'
		);
	});

	/* THE BOUNDARY: never a sixth round of up to five. */
	const rung = (at_once: number, responsive = true) => ({
		at_once,
		seconds: 20,
		finished: at_once,
		per_second: at_once / 20,
		responsive
	});

	it('never counts a round past the last rung of the ladder', async () => {
		await withTest({
			stands_from: null,
			running: true,
			rounds: 5,
			step: null,
			seconds_left: null,
			whole_seconds: 299,
			whole_timed: false,
			finished: false,
			measured: false,
			share_reads_now: 0,
			whole_to_come: false,
			whole_due: false,
			held_while_measuring: 0,
			full_while_measuring: 0,
			notes: [],
			warnings: [],
			card: null,
			models: [],
			progress: {
				cores: 24,
				failed: null,
				levels: [rung(1), rung(2), rung(4), rung(8), rung(16)],
				storages: [],
				decode: null
			},
			recommendations: []
		});

		const said = panel()?.querySelector('[data-testid="self-test-rounds"]')?.textContent ?? '';
		expect(said).not.toContain('Round 6');
		expect(said).toContain('Finished 5 of up to 5 encoding rounds');
		/* The bar is full and stays full: the ladder is over, not the run. */
		const bar = panel()?.querySelector(
			'[role="progressbar"][aria-label="Benchmarking the computer running Sift"]'
		);
		expect(bar?.getAttribute('aria-valuenow')).toBe('5');
	});

	/* And the other way the ladder ends: it broke out because the machine stopped keeping up, so
	   rungs are left unrun and none of them is about to start either. */
	it('does not name a round that the ladder broke out before reaching', async () => {
		await withTest({
			stands_from: null,
			running: true,
			rounds: 5,
			step: null,
			seconds_left: null,
			whole_seconds: 299,
			whole_timed: false,
			finished: false,
			measured: false,
			share_reads_now: 0,
			whole_to_come: false,
			whole_due: false,
			held_while_measuring: 0,
			full_while_measuring: 0,
			notes: [],
			warnings: [],
			card: null,
			models: [],
			progress: {
				cores: 24,
				failed: null,
				levels: [rung(1), rung(2), rung(4, false)],
				storages: [],
				decode: null
			},
			recommendations: []
		});

		const said = panel()?.querySelector('[data-testid="self-test-rounds"]')?.textContent ?? '';
		expect(said).not.toContain('Round 4');
		expect(said).toContain('Finished 3 of up to 5 encoding rounds');
	});

	/* The rounds' bar and count are the encoding stage's own: past it the run names the stage it is
	   on, over a bar of the time left. The time left is the server's seconds to the run's fixed end. */
	it('names the step past the rounds, counts the time left to the end and offers Cancel', async () => {
		const progress = {
			cores: 24,
			failed: null,
			levels: [rung(1), rung(2), rung(4), rung(8), rung(12), rung(16)],
			storages: [],
			decode: null
		};
		await withTest({
			...MEASURED,
			running: true,
			rounds: 6,
			progress,
			step: 'models',
			seconds_left: 100,
			job_id: 'job-7'
		} as Said);

		const at = (testid: string) =>
			panel()?.querySelector(`[data-testid="${testid}"]`)?.textContent?.trim();
		const left = () => panel()?.querySelector('[data-testid="benchmark-left"]')?.textContent;
		expect(at('self-test-step')).toBe('Testing the speed of each model\u2026');
		expect(at('self-test-rounds'), 'the ended stage still counts its rounds').toBeUndefined();
		expect(panel()?.querySelectorAll('[role="progressbar"]')).toHaveLength(1);
		expect(panel()?.querySelector('[role="progressbar"]')?.getAttribute('aria-valuemax')).toBe(
			String(RUN_SECONDS)
		);
		expect(left()?.trim()).toBe('Up to 2 minutes left.');
		expect(panel()?.textContent).not.toContain(COPY.measure.quiet);
		const buttons = [...(panel()?.querySelectorAll('button') ?? [])];
		expect(buttons.some((one) => one.textContent?.trim() === 'Cancel')).toBe(true);

		await withTest({
			...MEASURED,
			running: true,
			rounds: 6,
			step: 'encoding',
			seconds_left: 0,
			progress: { ...progress, levels: [rung(1), rung(2), rung(4), rung(8), rung(16, false)] }
		});
		expect(at('self-test-rounds')).toBe(
			'Finished 5 of up to 6 encoding rounds. One more round tests a number between the two fastest.'
		);
		expect(at('self-test-step')).toBeUndefined();
		expect(left()?.trim()).toBe('Under a minute left.');

		await withTest({ ...MEASURED, whole_timed: false, running: true, seconds_left: 500 });
		expect(left()?.trim(), 'the limit, on a device never fully run').toBe('Up to 9 minutes left.');
		await withTest({ ...MEASURED, whole_timed: true, running: true, seconds_left: 500 });
		expect(left()?.trim()).toBe('9 minutes left.');
		const after = [...(panel()?.querySelectorAll('button') ?? [])];
		expect(after.some((one) => one.textContent?.trim() === 'Cancel')).toBe(false);
	});

	it.each(['decoder', 'storage', 'previews', 'tuning', 'models', 'together'])(
		'says what the %s stage does, in the one form every stage has',
		async (step) => {
			await withTest({ ...MEASURED, running: true, step } as Said);
			const said = panel()?.querySelector('[data-testid="self-test-step"]')?.textContent?.trim();
			expect(said).toMatch(/^[A-Z][a-z]+ing .+\u2026$/);
			expect(said).not.toContain('Now');
		}
	);

	it('shows no verdict of the last run while a run goes, and shows it again after', async () => {
		const over = {
			...MEASURED,
			notes: ['Noted.', 'Busy.'],
			warnings: ['Busy.'],
			whole_to_come: true
		};
		const verdicts = () =>
			['self-test-suggested', 'self-test-disturbed', 'self-test-found', 'self-test-whole'].filter(
				(one) => panel()?.querySelector(`[data-testid="${one}"]`)
			);
		await withTest({ ...over, running: true });
		expect(verdicts()).toEqual([]);
		expect(panel()?.textContent).not.toContain(COPY.measure.apply(1));
		await withTest({
			...over,
			measurement: { ...MEASURED.measurement!, failed: 'x' },
			running: true
		});
		expect(panel()?.querySelector('[data-testid="self-test-failed"]')).toBeNull();
		await withTest({ ...over, recommendations: [], running: true });
		expect(panel()?.textContent).not.toContain(COPY.measure.notEnough);

		await withTest(over);
		expect(verdicts()).toHaveLength(4);
	});

	it('says the earlier result stands, and its date, where the last run could not replace it', async () => {
		const stands = () => panel()?.querySelector('[data-testid="self-test-stands"]')?.textContent;
		await withTest({ ...MEASURED, stands_from: null } as Said);
		expect(stands()).toBeUndefined();

		await withTest({ ...MEASURED, stands_from: 1_790_000_000 } as Said);
		expect(stands()).toBe(
			`The last benchmark's results weren't accurate enough, so Sift kept the ones from ${dayOf(1_790_000_000)}. Close your other apps and run it again.`
		);
		expect(panel()?.querySelector('[data-testid="self-test-suggested"]')).not.toBeNull();
		await withTest({ ...MEASURED, stands_from: 1_790_000_000, running: true } as Said);
		expect(stands()).toBeUndefined();
	});

	it('gives Run and Cancel a column as wide as the two, so they stand on one row', async () => {
		await withTest({ ...MEASURED, running: true, job_id: 'job-9' } as Said);
		const row = panel()?.querySelector('[id="performance.benchmark"]');
		expect(row?.querySelectorAll('.presses button')).toHaveLength(2);
		expect(row?.classList.contains('wide')).toBe(true);
	});

	it('says how long a whole run takes here, and folds what helps until a run is going', async () => {
		await withTest({ ...MEASURED, whole_seconds: 224, whole_timed: true });
		const about = panel()?.querySelector('[id="performance.benchmark"] details');
		expect(about?.textContent).toContain(
			'The last benchmark took 4 min. It never takes more than 10 minutes, and uses most of the computer running Sift.'
		);
		expect(panel()?.querySelector('[data-testid="self-test-quiet"]')?.textContent).toBe(
			COPY.measure.quiet
		);
		await withTest({ ...MEASURED, running: true });
		expect(panel()?.querySelector('[data-testid="self-test-quiet"]')).toBeNull();
		await withTest({ ...MEASURED, whole_seconds: 600, whole_timed: false });
		expect(panel()?.textContent).toContain(
			'The benchmark takes up to 10 minutes, and uses most of the computer running Sift'
		);
	});

	/* Cancel stands by Run while a run goes, cancels the job the way Activity does, once, and
	   says in one sentence what the run kept; Run stays to start again. */
	it.each([
		[true, COPY.measure.again],
		[false, COPY.measure.run]
	])('puts Cancel by Run and says what was kept (a result on file: %s)', async (measured, run) => {
		const post = vi.spyOn(api, 'post').mockResolvedValue(undefined as never);
		try {
			const was = { ...MEASURED, measured, finished: measured };
			await withTest({ ...was, running: true, job_id: 'job-9', seconds_left: null });
			const left = panel()?.querySelector('[data-testid="benchmark-left"]')?.textContent?.trim();
			expect(left).toBe('Time left: Estimating');
			const row = panel()?.querySelector('[id="performance.benchmark"]');
			const cancel = [...(row?.querySelectorAll('button') ?? [])].find(
				(one) => one.textContent?.trim() === COPY.measure.cancel
			);
			expect(cancel).toBeDefined();
			fetchSelfTest.mockResolvedValue({ ...was, measurement: null, progress: null });
			cancel?.click();
			cancel?.click();
			await vi.waitFor(() =>
				expect(panel()?.querySelector('[data-testid="self-test-canceled"]')?.textContent).toBe(
					COPY.measure.canceled(measured)
				)
			);
			expect(post.mock.calls).toEqual([['/jobs/job-9/cancel']]);
			const presses = [...(row?.querySelectorAll('button') ?? [])].map((one) =>
				one.textContent?.trim()
			);
			expect(presses).toHaveLength(1);
			expect(presses[0]).toContain(run);
		} finally {
			post.mockRestore();
		}
	});

	/* Right after a press the run is queued or pausing work: no rung of it is measured yet, and
	   the last result's rungs are never read as this run's. */
	it('starts a pressed run at round one, whatever the last run reached', async () => {
		await withTest({ ...MEASURED, running: true });

		const said = panel()?.querySelector('[data-testid="self-test-rounds"]')?.textContent ?? '';
		expect(said).toContain('Round 1 of up to 5');
		const bar = panel()?.querySelector(
			'[role="progressbar"][aria-label="Benchmarking the computer running Sift"]'
		);
		expect(bar?.getAttribute('aria-valuenow')).toBe('0');
		expect(panel()?.textContent).toContain(COPY.measure.again);
	});

	it('calls the press Run it again on a device measured before this start', async () => {
		await withTest({
			...MEASURED,
			running: true,
			finished: false,
			measurement: null,
			recommendations: []
		});

		expect(panel()?.textContent).toContain(COPY.measure.again);
		expect(
			[...(panel()?.querySelectorAll('button') ?? [])].map((one) => one.textContent?.trim())
		).not.toContain(COPY.measure.run);
	});

	it('shows what it found, and changes nothing by itself', async () => {
		await withTest(MEASURED);

		expect(panel()?.textContent).toContain('How many previews are generated at the same time');
		expect(panel()?.textContent).toContain(COPY.measure.yours(1));
		expect(saveSettings).not.toHaveBeenCalled();
	});

	it('groups the frames a second it measured, the way every other count on screen is grouped', () => {
		// Never a bare run of digits beside a count that is grouped.
		expect(COPY.measure.decode(1480, 27, false)).toContain(
			`about ${(1480).toLocaleString()} frames`
		);
	});

	it('says what the decoder means for a share only where a share was measured', () => {
		expect(COPY.measure.decode(1480, 27, false)).not.toContain('share');
		expect(COPY.measure.decode(1480, 27, true)).toContain('On a network share');
	});

	it('draws a suggestion as a row: its name, one line, the change, and the reason folded', async () => {
		await withTest(MEASURED);
		const row = panel()?.querySelector('.suggestion .row') as HTMLElement;
		expect(row.querySelector('.name')?.textContent).toBe(
			'How many previews are generated at the same time'
		);
		expect(row.querySelector('.help')?.textContent).toBe(COPY.measure.measuredHere);
		const reason = row.querySelector('details') as HTMLDetailsElement;
		expect(reason.open).toBe(false);
		expect(reason.querySelector('p')?.textContent).toBe('Measured directly.');
	});

	it('draws the change from one number to the next with the arrow character', async () => {
		await withTest(MEASURED);

		const numbers = panel()?.querySelector('.suggestion .numbers')?.textContent ?? '';
		// Never "4 -> 2", typed with a hyphen and a greater-than sign.
		expect(numbers.replace(/\s+/g, ' ')).toContain('4 \u2192 2');
		expect(numbers).not.toContain('->');
	});

	it('takes the press away once the settings are on Automatic', async () => {
		fetchSelfTest.mockResolvedValueOnce(MEASURED).mockResolvedValue({
			...MEASURED,
			recommendations: [{ ...MEASURED.recommendations[0], current: 0, differs: false }]
		});
		fetchHealth.mockResolvedValue(null);
		await render();
		await vi.waitFor(() => expect(applyButton()).not.toBeNull());

		applyButton()!.click();

		await vi.waitFor(() => expect(applyButton()).toBeNull());
		expect(panel()?.querySelector('[data-testid="self-test-agrees"]')).not.toBeNull();
	});

	it('counts the measured numbers in use beside one that is not', () => {
		expect(COPY.measure.matched(1)).toBe("Sift already uses the benchmark's other result.");
		expect(COPY.measure.matched(3)).toBe("Sift already uses the benchmark's other 3 results.");
	});

	/* Every measured number in one of three places, by whose number is in use. */
	describe('whose number is in use', () => {
		const TASKS: Recommendation = {
			key: 'performance.worker_count',
			label: 'How many tasks run at the same time',
			current: 0,
			suggested: 7,
			reason: 'Measured directly.',
			differs: false,
			sure: true
		};
		const THEIRS: Recommendation = { ...MEASURED.recommendations[0], current: 8, suggested: 6 };
		const labels = (testid: string) =>
			[...(panel()?.querySelectorAll(`[data-testid="${testid}"] :is(.row .name, dt)`) ?? [])].map(
				(one) => one.textContent
			);
		const line = (testid: string) =>
			panel()?.querySelector(`[data-testid="${testid}"]`)?.textContent?.trim();

		it('puts one a person set beside the measured one, and says it stays', async () => {
			await withTest({ ...MEASURED, recommendations: [TASKS, THEIRS] });

			expect(labels('self-test-suggested')).toEqual([THEIRS.label]);
			expect(panel()?.textContent).toContain(COPY.measure.yours(1));
			expect(applyButton()?.textContent).toContain(COPY.measure.apply(1));
			expect(line('self-test-matched')).toBe(COPY.measure.matched(1));
			expect(labels('self-test-matching')).toEqual([TASKS.label]);
		});

		it('says the measured numbers are in use, with no press, on Automatic', async () => {
			await withTest({ ...MEASURED, recommendations: [TASKS] });

			expect(line('self-test-agrees')).toBe(COPY.measure.agrees);
			expect(applyButton()).toBeNull();
		});

		it('says Automatic leaves out a number the run was unsure of', async () => {
			await withTest({ ...MEASURED, recommendations: [{ ...TASKS, sure: false }] });

			expect(line('self-test-not-set')).toBe(COPY.measure.unsure(1));
			expect(labels('self-test-unsure')).toEqual([TASKS.label]);
			expect(panel()?.querySelector('[data-testid="self-test-agrees"]')).toBeNull();
			expect(applyButton()).toBeNull();
		});

		it('sets every number a person chose to Automatic in one save', async () => {
			const both = { ...TASKS, current: 9, differs: true };
			await withTest({ ...MEASURED, recommendations: [both, THEIRS] });

			expect(applyButton()?.textContent).toContain(COPY.measure.apply(2));
			applyButton()!.click();
			await vi.waitFor(() => expect(saveSettings).toHaveBeenCalled());
			expect(saveSettings).toHaveBeenCalledExactlyOnceWith({ [TASKS.key]: 0, [THEIRS.key]: 0 });
		});
	});

	function named(word: string): HTMLButtonElement {
		const found = [...(panel()?.querySelectorAll('button') ?? [])].find((one) =>
			one.textContent?.trim().endsWith(word)
		);
		if (!found) throw new Error(`no press ${word}`);
		return found;
	}

	const RESTING = {
		...MEASURED,
		finished: false,
		measured: false,
		measurement: null,
		recommendations: []
	} as Said;

	it('starts on the press, and follows the run to its end', async () => {
		await withTest(RESTING);
		startSelfTest.mockResolvedValue({ ...RESTING, running: true, job_id: 'job-7' } as SelfTest);
		fetchSelfTest.mockResolvedValue({ ...RESTING, finished: true } as SelfTest);
		named(COPY.measure.run).click();
		await vi.waitFor(() => expect(panel()?.textContent).toContain(COPY.measure.notEnough));
		expect(startSelfTest).toHaveBeenCalledTimes(1);
	});

	it('says why it did not start', async () => {
		await withTest(RESTING);
		startSelfTest.mockRejectedValue('no answer');
		named(COPY.measure.run).click();
		await vi.waitFor(() => expect(panel()?.textContent).toContain(COPY.measure.cannotStart));
	});

	it('cancels the run by its task, and says so when that failed', async () => {
		posted.mockRejectedValueOnce(new Error('no answer'));
		await withTest({ ...MEASURED, running: true, job_id: 'job-7' } as Said);
		named('Cancel').click();
		await vi.waitFor(() => expect(panel()?.textContent).toContain(COPY.measure.cannotCancel));
		expect(posted).toHaveBeenCalledWith('/jobs/job-7/cancel');
	});

	it('says a test that could not run is not a slow machine', async () => {
		// The two call for opposite things, and a result of zero would be read as the second.
		await withTest({
			stands_from: null,
			running: false,
			rounds: 5,
			step: null,
			seconds_left: null,
			whole_seconds: 299,
			whole_timed: false,
			finished: true,
			measured: true,
			share_reads_now: 0,
			whole_to_come: false,
			whole_due: false,
			held_while_measuring: 0,
			full_while_measuring: 0,
			notes: [],
			warnings: [],
			card: null,
			models: [],
			measurement: {
				cores: 8,
				levels: [],
				failed: 'the video encoder could not be run',
				storages: [],
				decode: null
			},
			recommendations: []
		});

		expect(panel()?.querySelector('[data-testid="self-test-failed"]')?.textContent).toContain(
			'Sift keeps your current numbers'
		);
	});

	/* A share, and the three facts somebody on one needs beside its curve: what was measured,
	 * what Sift is reading at, and where the share stopped delivering more. */
	const ON_A_SHARE = {
		...MEASURED,
		share_reads_now: 2,
		whole_to_come: false,
		whole_due: false,
		measurement: {
			...MEASURED.measurement,
			cores: 8,
			levels: MEASURED.measurement?.levels ?? [],
			failed: null,
			decode: null,
			storages: [
				{
					storage: '\\\\nas\\media\\',
					label: '\\\\nas\\media',
					folders: 'Clips, Trips',
					remote: true,
					failed: null,
					best_at_once: 1,
					reads_at_once: 1,
					levels: [
						{ at_once: 1, seconds: 4, megabytes: 88, megabytes_per_second: 22 },
						{ at_once: 8, seconds: 4, megabytes: 104, megabytes_per_second: 26 }
					]
				}
			]
		}
	} as unknown as SelfTest;

	/* One storage's row: its name, the count of folders, and the two figures at its end. */
	function drives(): HTMLElement[] {
		return [
			...(panel()?.querySelectorAll<HTMLElement>('[data-testid="self-test-storages"] .storage') ??
				[])
		];
	}
	const said = (element: Element | null | undefined) =>
		(element?.textContent ?? '').replace(/\s+/g, ' ').trim();
	/* A list of figures as name and value, read the way the screen pairs them. */
	function facts(within: Element | null | undefined): [string, string][] {
		return [...(within?.querySelectorAll('.readings > div') ?? [])].map((row) => [
			said(row.querySelector('dt')),
			said(row.querySelector('dd'))
		]);
	}

	it('draws each storage as one row: its name, its folders, its top speed and its readers', async () => {
		const share = ON_A_SHARE.measurement?.storages?.[0];
		await withTest({
			...ON_A_SHARE,
			share_reads_now: 0,
			measurement: {
				...ON_A_SHARE.measurement,
				storages: [
					{ ...share, folder_count: 17, ceiling_mb_per_second: 34.6 },
					{
						...share,
						storage: 'C:\\',
						label: 'drive C:',
						remote: false,
						folder_count: 1,
						best_at_once: 16,
						reads_at_once: null,
						ceiling_mb_per_second: 5259.4,
						levels: [{ at_once: 16, seconds: 4, megabytes: 900, megabytes_per_second: 5259.4 }]
					}
				]
			}
		} as unknown as SelfTest);

		const [nas, nvme] = drives();
		expect(nas.querySelectorAll('.row')).toHaveLength(1);
		expect(said(nas.querySelector('.name'))).toBe('\\\\nas\\media');
		expect(said(nas.querySelector('.help'))).toBe('17 library folders');
		expect(said(nas.querySelector('[data-testid="storage-glance"]'))).toBe(
			'Up to 34.6 MB/s Reads 1 file at a time'
		);
		// A local drive with no limit says where it was quickest.
		expect(said(nvme.querySelector('.name'))).toBe('Drive C:');
		expect(said(nvme.querySelector('.help'))).toBe('1 library folder');
		expect(said(nvme.querySelector('[data-testid="storage-glance"]'))).toBe(
			'Up to 5,259 MB/s Quickest at 16 simultaneous reads'
		);
		// The figures are seeks into files, not a copy, and the screen says so once for them all.
		expect(panel()?.querySelectorAll('[data-testid="self-test-seek-speeds"]')).toHaveLength(1);
		expect(said(panel()?.querySelector('[data-testid="self-test-seek-speeds"]'))).toBe(
			COPY.measure.seekSpeeds
		);
	});

	it('says the number a share or a limited drive is read at, and why it is past the bold line', async () => {
		const share = {
			...ON_A_SHARE.measurement?.storages?.[0],
			reads_at_once: 8
		};
		const drive = { ...share, storage: 'D:', label: 'drive D:', remote: false, reads_at_once: 1 };
		const measurement = { ...ON_A_SHARE.measurement, storages: [share, drive] };
		await withTest({ ...ON_A_SHARE, share_reads_now: 0, measurement } as unknown as SelfTest);

		const [nas, disk] = drives();
		expect(said(nas.querySelector('[data-testid="storage-glance"]'))).toContain(
			'Sift uses 8 simultaneous reads'
		);
		expect(said(nas.querySelector('[data-testid="storage-ladder"] .best dt'))).toBe('1 read');
		expect(said(nas.querySelector('[data-testid="storage-wider"]'))).toBe(COPY.measure.widerReads);
		expect(said(disk.querySelector('[data-testid="storage-glance"]'))).toContain(
			'Reads 1 file at a time'
		);
		expect(disk.querySelector('[data-testid="storage-wider"]')).toBeNull();
	});

	it('leaves the reason out where one number is set for every share', async () => {
		const share = { ...ON_A_SHARE.measurement?.storages?.[0], reads_at_once: 8 };
		const measurement = { ...ON_A_SHARE.measurement, storages: [share] };
		await withTest({ ...ON_A_SHARE, measurement } as unknown as SelfTest);

		expect(drives()[0].querySelector('[data-testid="storage-wider"]')).toBeNull();
	});

	it('keeps every figure of a storage under Details, shut until opened', async () => {
		await withTest(ON_A_SHARE);

		const [nas] = drives();
		const details = nas.querySelector('details') as HTMLDetailsElement;
		expect(said(details.querySelector('summary'))).toBe('Details');
		expect(details.open).toBe(false);
		expect(facts(details.querySelector('[data-testid="storage-ladder"]'))).toEqual([
			['1 read', '22 MB/s'],
			['8 simultaneous reads', '26 MB/s']
		]);
		// The quickest level is the one drawn bold.
		expect(said(details.querySelector('[data-testid="storage-ladder"] .best dt'))).toBe('1 read');
		expect(said(details.querySelector('[data-testid="storage-folders"]'))).toBe(
			'Library folders Clips, Trips'
		);
	});

	it('says what a share is read at, under the share and never under a local drive', async () => {
		const share = ON_A_SHARE.measurement?.storages?.[0];
		await withTest({
			...ON_A_SHARE,
			measurement: {
				...ON_A_SHARE.measurement,
				storages: [
					share,
					{ ...share, storage: 'C:\\', label: 'drive C:', remote: false, reads_at_once: null }
				]
			}
		} as unknown as SelfTest);

		const reads = said(panel()?.querySelector('[data-testid="self-test-share-reads"]'));
		expect(reads).toContain('Sift uses 2 simultaneous reads on every network share');
		expect(reads).toContain('reading is the slow part');
		const [onShare, onDrive] = drives();
		expect(said(onShare.querySelector('[data-testid="storage-glance"]'))).toContain(
			'Sift uses 2 simultaneous reads'
		);
		expect(facts(onShare.querySelector('[data-testid="storage-rates"]'))).toContainEqual([
			'Files read per share',
			'2'
		]);
		expect(said(onDrive.querySelector('[data-testid="storage-glance"]'))).toContain(
			'Quickest reading 1 file at a time'
		);
		expect(said(onDrive)).not.toContain('Files read per share');
	});

	it('shows what each storage can give beside what Sift achieves from it', async () => {
		const share = ON_A_SHARE.measurement?.storages?.[0];
		await withTest({
			...ON_A_SHARE,
			share_reads_now: 0,
			measurement: {
				...ON_A_SHARE.measurement,
				storages: [
					{
						...share,
						ceiling_mb_per_second: 23,
						small_files_per_second: 4.5,
						small_mb_per_second: 3,
						listed_per_second: 1650,
						achieved_mb_per_second: 11.5,
						achieved_percent: 50,
						read_megabytes: 4159.2
					},
					{ ...share, storage: 'D:\\', label: 'drive D:', remote: true, read_megabytes: null }
				]
			}
		} as unknown as SelfTest);

		const [read, unread] = drives().map((one) =>
			facts(one.querySelector('[data-testid="storage-rates"]'))
		);
		expect(said(drives()[0].querySelector('[data-testid="storage-glance"]'))).toContain(
			'Up to 23 MB/s'
		);
		expect(read).toEqual([
			['Photos opened per second', '4.5 (3 MB/s)'],
			['Files and folders listed per second', '1,650'],
			["Sift's own reads, last ten minutes", '11.5 MB/s, 50% of the top speed'],
			['Read since Sift started', '4.2 GB']
		]);
		expect(unread).toEqual([['Read since Sift started', 'Nothing yet']]);
	});

	it('names a storage not measured yet with why, and no figures', async () => {
		const share = ON_A_SHARE.measurement?.storages?.[0];
		await withTest({
			...ON_A_SHARE,
			measurement: {
				...ON_A_SHARE.measurement,
				storages: [
					{
						...share,
						storage: 'E:\\',
						label: 'drive E:',
						remote: false,
						folder_count: 2,
						failed: 'Sift measures this storage by itself once nothing else is reading from it',
						best_at_once: null,
						levels: []
					}
				]
			}
		} as unknown as SelfTest);

		const [waiting] = drives();
		expect(said(waiting.querySelector('.help'))).toBe('2 library folders');
		expect(said(waiting.querySelector('[data-testid="storage-glance"]'))).toBe('Not measured');
		expect(said(waiting.querySelector('[data-testid="self-test-unmeasured-storage"]'))).toBe(
			'Not measured: Sift measures this storage by itself once nothing else is reading from it.'
		);
		expect(waiting.querySelector('[data-testid="storage-ladder"]')).toBeNull();
	});

	it('says nothing of the share setting where only a local drive was measured', async () => {
		const share = ON_A_SHARE.measurement?.storages?.[0];
		await withTest({
			...ON_A_SHARE,
			measurement: { ...ON_A_SHARE.measurement, storages: [{ ...share, remote: false }] }
		} as unknown as SelfTest);

		expect(panel()?.querySelector('[data-testid="self-test-share-reads"]')).toBeNull();
	});

	it("says what the run could not measure and what it paused, in the server's words", async () => {
		const notes = [
			'No library folder yet, so no network share was measured.',
			'Sift paused 2 tasks while it measured, waited 3 s for them to stop, and started them again after.'
		];
		await withTest({ ...MEASURED, notes });

		const said = [...(panel()?.querySelectorAll('[data-testid="self-test-note"]') ?? [])].map(
			(one) => one.textContent
		);
		expect(said).toEqual(notes);
	});

	it('says how many readings were disturbed in view, and every note folded', async () => {
		const busy = 'Faces at 4 at the same time was measured while other programs were busy.';
		const quiet = 'Sift tried 1 other mix.';
		await withTest({ ...MEASURED, notes: [busy, quiet], warnings: [busy] });

		const notes = [...(panel()?.querySelectorAll('[data-testid="self-test-note"]') ?? [])];
		const folded = (one: Element) => one.closest('details') !== null;
		expect(notes.filter((one) => !folded(one))).toEqual([]);
		expect(notes.filter(folded).map((one) => one.textContent)).toEqual([quiet]);
		const line = panel()?.querySelector('[data-testid="self-test-disturbed"]');
		expect(line?.closest('details')).toBeNull();
		expect(line?.textContent).toBe(
			'Faces at 4 at the same time was measured while other programs were busy. That result may be inaccurate.'
		);

		await withTest({ ...MEASURED, notes: [busy, `${busy} `], warnings: [busy, `${busy} `] });
		expect(panel()?.querySelector('[data-testid="self-test-disturbed"]')?.textContent).toBe(
			'2 results may be inaccurate because other apps were busy. Open What the benchmark measured to see which ones.'
		);
		expect(panel()?.querySelectorAll('details [data-testid="self-test-note"]')).toHaveLength(2);
	});

	it.each([
		[
			true,
			"The full benchmark runs automatically when Sift doesn't have other tasks and nobody is using the computer running Sift"
		],
		[false, "The full benchmark hasn't run yet."]
	])(
		'says a first measure is all there is until the full run (by itself: %s)',
		async (due, said) => {
			const whole = () => panel()?.querySelector('[data-testid="self-test-whole"]')?.textContent;
			await withTest({ ...MEASURED, whole_to_come: true, whole_due: due });
			expect(whole()).toContain(
				'Sift ran a short benchmark so it could start importing your first folder'
			);
			expect(whole()).toContain(said);

			await withTest({ ...MEASURED, running: true, whole_to_come: true });
			expect(whole()).toBeUndefined();
		}
	);

	it('lists the previews built on the GPU and each measured model, not the ones it did not', async () => {
		await withTest({
			...MEASURED,
			card: {
				encoder: 'h264_nvenc',
				decodes_on_card: true,
				failed: null,
				best_at_once: 4,
				levels: [
					{
						at_once: 4,
						seconds: 3.2,
						finished: 4,
						per_second: 1.257,
						responsive: true,
						busy: false
					},
					{ at_once: 8, seconds: 6.2, finished: 8, per_second: 1.293, responsive: true, busy: true }
				]
			},
			models: [
				{
					name: 'Faces',
					device: 'nvidia',
					failed: null,
					best_at_once: 4,
					seconds_per_file: 11.46,
					megabytes: 1257,
					card_megabytes: 596,
					levels: [
						{ at_once: 4, files_per_second: 0.349, failed: 0, busy: true },
						{ at_once: 6, files_per_second: 0, failed: 1, busy: false },
						{ at_once: 8, files_per_second: 0, failed: 8, busy: false },
						{ at_once: 12, files_per_second: 0, failed: 0, busy: true },
						{ at_once: 16, files_per_second: 0.3, failed: 2, busy: false }
					]
				},
				{
					name: 'Smart Search',
					device: 'cpu',
					failed: null,
					best_at_once: 1,
					seconds_per_file: 2,
					megabytes: 858,
					card_megabytes: null,
					levels: [
						{ at_once: 1, files_per_second: 0.5, failed: 0, busy: false, megabytes: 1418 },
						{ at_once: 2, files_per_second: 0.4, failed: 0, busy: false, megabytes: 2100 }
					]
				},
				{ name: 'Watermarks', device: 'cpu', failed: 'not installed', levels: [] }
			]
		} as unknown as SelfTest);

		const card = (
			panel()?.querySelector('[data-testid="self-test-card"]')?.textContent ?? ''
		).replace(/\s+/g, ' ');
		expect(card).toContain('Previews on your GPU');
		expect(facts(panel()?.querySelector('[data-testid="self-test-card"]'))).toEqual([
			['4 at the same time', '1.26 previews a second'],
			['8 at the same time', '1.29 previews a second']
		]);
		expect(said(panel()?.querySelector('[data-testid="self-test-card"] .best dt'))).toBe(
			'4 at the same time'
		);
		const models = (
			panel()?.querySelector('[data-testid="self-test-models"]')?.textContent ?? ''
		).replace(/\s+/g, ' ');
		expect(models).toContain('Faces on the GPU');
		expect(facts(panel()?.querySelector('[data-testid="self-test-models"]'))).toEqual([
			['4 at the same time', '0.35 files a second'],
			['6 at the same time', 'Not measured: 1 of 6 files failed'],
			['8 at the same time', 'Not measured: 8 files failed'],
			['12 at the same time', 'Not measured'],
			['16 at the same time', '0.30 files a second, then 2 of 16 files failed'],
			['1 at the same time', '0.50 files a second'],
			['2 at the same time', '0.40 files a second']
		]);
		// Everything here is folded under one line, shut until opened.
		const found = panel()?.querySelector<HTMLDetailsElement>('[id="performance.found"]');
		expect(said(found?.querySelector('summary'))).toBe(COPY.measure.found);
		expect(found?.open).toBe(false);
		expect(
			found?.contains(panel()?.querySelector('[data-testid="self-test-models"]') ?? null)
		).toBe(true);
		expect(models).toContain(
			'One task takes about 11.5 seconds for each file. One task takes up to 1,257 MB of memory. Loading the model took 596 MB on the GPU.'
		);
		expect(models).toContain('One task takes up to 1,418 MB of memory.');
		expect(models).not.toContain('Watermarks');
	});

	it.each([0, null])('says the memory of one task was not measured, kept as %s', (kept) => {
		expect(COPY.measure.perFile(2, kept)).toBe(
			"One task takes about 2.0 seconds for each file. The memory one task takes wasn't measured."
		);
	});

	it('says nothing about a number the server did not send', async () => {
		// Zero is not a reading, and "Sift reads 0 files at the same time" says the opposite of what happens.
		await withTest(MEASURED);

		expect(panel()?.querySelector('[data-testid="self-test-share-reads"]')).toBeNull();
	});

	it('is quiet when the settings already match what the machine can do', async () => {
		// Three rows all saying "leave this exactly as it is" is worse than one sentence saying so.
		await withTest({
			...MEASURED,
			recommendations: [{ ...MEASURED.recommendations[0], current: 0, differs: false }]
		});

		expect(panel()?.querySelector('[data-testid="self-test-agrees"]')).not.toBeNull();
		expect(panel()?.querySelector('button.apply')).toBeNull();
	});
});

/* The two diagnosis tables, behind the same fold under "For a bug report": their only use is
 * diagnosis, so they carry a Copy button and are not read to decide anything. */
describe('the figures for a bug report', () => {
	function report(): HTMLElement | null {
		return host.querySelector('[data-testid="bug-report"]');
	}

	const WORK = [
		{ stage: 'db.read', runs: 2169, totalMs: 8400, worstMs: 9.2 },
		{ stage: 'preview.encode', runs: 12, totalMs: 900, worstMs: 210 }
	];

	it('is absent while nothing has been measured yet', async () => {
		// The ordinary answer moments after a start. An empty table would read as a broken screen.
		await show(QUIET);

		expect(report()).toBeNull();
	});

	it('sits inside the fold, not beside it', async () => {
		await show({ ...QUIET, work: WORK });

		expect(report()?.closest('details')).not.toBeNull();
	});

	it('names each kind of work, how often it ran, and keeps the order the server ranked', async () => {
		// Ranked by the TOTAL: the fault worth catching is a cheap thing done far too often, and
		// ordering by the worst single run is exactly what hides it.
		await show({ ...QUIET, work: WORK });

		const text = report()?.textContent ?? '';
		expect(text).toContain('2,169');
		const rows = [
			...(report()?.querySelectorAll('[data-testid="work-health"] tbody th[scope="row"]') ?? [])
		];
		expect(rows.map((one) => one.textContent)).toEqual(['db.read', 'preview.encode']);
	});

	it('marks a read wider than the server escalates', async () => {
		await show({
			...QUIET,
			widest: [{ read: 'SELECT * FROM assets', widestRows: 9000, runs: 3, totalRows: 12000 }]
		});

		expect(report()?.querySelectorAll('[data-testid="widest-reads"] td.bad')).toHaveLength(1);
	});

	it('offers the figures to copy', async () => {
		await show({ ...QUIET, work: WORK });

		expect(
			report()?.querySelector('button[aria-label="Copy the figures for a bug report"]')
		).not.toBeNull();
	});
});

/* The memory row, which reads one of two numbers. */
describe('the memory row', () => {
	async function memoryRow(over: Record<string, unknown>): Promise<string | undefined> {
		machine.mockResolvedValue({ ...MACHINE, ...over });
		await render([PERFORMANCE]);
		const row = [...host.querySelectorAll('.readings > div')].find(
			(one) => one.querySelector('dt')?.textContent?.trim() === 'Memory'
		);
		return row?.querySelector('dd')?.textContent?.trim();
	}

	it('copies the table as it is read, a line to each fact, with what Sift noticed under it', async () => {
		await memoryRow({ warnings: ['The graphics driver is old.'] });
		expect(host.textContent).toContain('The graphics driver is old.');
		host.querySelector<HTMLElement>(`[aria-label="${COPY.hardware.copyDetails}"]`)!.click();
		await vi.waitFor(() => expect(copied).toHaveBeenCalled());
		const lines = (copied.mock.calls.at(-1) as unknown as [string])[0].split('\n');
		expect(lines).toContain('Memory: 16 GB');
		expect(
			lines.every((line) => /^.+: .+$/.test(line)),
			lines.join(' | ')
		).toBe(true);
	});

	it('says what the machine has, and only that', async () => {
		/* The addressable figure is deliberately NOT shown beside it. */
		const said = await memoryRow({
			installed_ram_bytes: 34_359_738_368,
			total_ram_bytes: 33_285_996_544
		});

		expect(said).toBe('32 GB');
	});

	/* Linux has no equivalent that is not a guess, so nothing is answered there and the row
	   falls back to the addressable figure rather than to "Unknown". */
	it('falls back to the addressable figure where nothing will say what is installed', async () => {
		const said = await memoryRow({ installed_ram_bytes: null });

		expect(said).toBe('16 GB');
	});
});

/* The two computers. */
describe('the machine blocks', () => {
	async function drawn(local: unknown, desktop = true) {
		isDesktop.mockReturnValue(desktop);
		localHardware.mockResolvedValue(local);
		machine.mockResolvedValue(MACHINE);
		await render([PERFORMANCE]);
		return host;
	}

	it('says whose machine it is when the library is on another one', async () => {
		const shown = await drawn({
			cpu_model: 'A laptop processor',
			thread_count: 8,
			installed_ram_bytes: 17_179_869_184,
			gpu_cards: [{ name: 'AMD Radeon(TM) Graphics', vram_bytes: 2_147_483_648 }]
		});

		expect(shown.textContent).toContain('The computer running Sift');
		expect(shown.textContent).toContain('This device');
		const block = shown.querySelector('[data-testid="local-hardware"]')?.textContent ?? '';
		expect(block).toContain('A laptop processor');
		// Its OWN card, which is not the one doing the work and is named anyway.
		expect(block).toContain('AMD Radeon(TM) Graphics');
		expect(block).toContain('2 GB');
	});

	/* On the machine running the library there is nothing to add, and a second block saying the
	   same thing twice would invite somebody to look for a difference that cannot exist. */
	it('draws one block, under the plain heading, on the machine running the library', async () => {
		const shown = await drawn(null);

		expect(shown.textContent).toContain('This device');
		expect(shown.querySelector('[data-testid="local-hardware"]')).toBeNull();
	});

	/* A BROWSER IS NOT A MACHINE. */
	it('does not call the server "this machine" when read in a browser', async () => {
		const shown = await drawn(null, false);

		expect(shown.textContent).toContain('The computer running Sift');
		expect(shown.textContent).not.toContain('This device');
		expect(shown.querySelector('[data-testid="local-hardware"]')).toBeNull();
	});

	/* THREADS, not cores. An eight-core chip with two threads each reports 16, and a row
	   labelled "Cores" over that number is simply wrong. */
	it('calls the count what it is', async () => {
		const shown = await drawn(null);

		const names = [...shown.querySelectorAll('.readings > div dt')].map((one) =>
			one.textContent?.trim()
		);
		expect(names).toContain('Threads');
		expect(names).not.toContain('Cores');
	});
});

/* Every card, not just the first. A machine can have more than one, and a description of
 * somebody's computer that names half of it is quietly wrong. */
describe('the graphics cards', () => {
	async function cardRows(cards: unknown) {
		machine.mockResolvedValue({ ...MACHINE, gpu_cards: cards });
		await render([PERFORMANCE]);
		return [...host.querySelectorAll('.readings > div')]
			.map((row) => [
				row.querySelector('dt')?.textContent?.trim(),
				row.querySelector('dd')?.textContent?.replace(/\s+/g, ' ').trim()
			])
			.filter(([name]) => name === 'GPU' || name === 'Also installed');
	}

	it('names each one, with its memory', async () => {
		const rows = await cardRows([
			{ name: 'RTX 4080', vram_bytes: 17_179_869_184 },
			{ name: 'RTX 3060', vram_bytes: 12_884_901_888 }
		]);

		expect(rows).toHaveLength(2);
		expect(rows[0][1]).toContain('RTX 4080');
		expect(rows[0][1]).toContain('16 GB');
		expect(rows[1][1]).toContain('RTX 3060');
	});

	/* Which one does the work is the question a two-card machine actually has. */
	it('says which one Sift uses, but only when there is a choice', async () => {
		const two = await cardRows([
			{ name: 'A', can_compute: true },
			{ name: 'B', can_compute: false }
		]);
		expect(two[0][1]).toContain('Sift uses this one');

		const one = await cardRows([{ name: 'A', vram_bytes: null, can_compute: true }]);
		expect(one[0][1]).not.toContain('Sift uses this one');
	});

	/* WHICH ONE, NOT WHICH POSITION. Windows enumerates adapters in its own order, so a machine
	   that lists its built-in chip first would have had the mark on the wrong row. */
	it('marks the card that can do the work, wherever it is in the list', async () => {
		const rows = await cardRows([
			{ name: 'AMD Radeon(TM) Graphics', can_compute: false },
			{ name: 'RTX 4080', can_compute: true }
		]);

		expect(rows[0][1]).not.toContain('Sift uses this one');
		expect(rows[1][1]).toContain('Sift uses this one');
	});

	it('marks only the first of two cards that can both do the work', async () => {
		const rows = await cardRows([
			{ name: 'RTX 4080', can_compute: true },
			{ name: 'RTX 3060', can_compute: true }
		]);

		expect(rows[0][1]).toContain('Sift uses this one');
		expect(rows[1][1]).not.toContain('Sift uses this one');
	});

	/* A driver that reports a device but will not name it. */
	it('still draws a row for a card that will not say what it is', async () => {
		const rows = await cardRows([{ name: null, vram_bytes: null }]);

		expect(rows[0][1]).toContain("doesn't report its model");
	});

	it('says there is none to reach when the list is empty', async () => {
		machine.mockResolvedValue({ ...MACHINE, gpu_cards: [], cuda: false, rocm: false });
		await render([PERFORMANCE]);

		expect(host.textContent).toContain('None Sift can use');
	});
});
