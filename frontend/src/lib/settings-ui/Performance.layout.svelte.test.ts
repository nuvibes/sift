/* The Performance pane as somebody with ten drives sees it: what stays in view, counted. */
import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount } from 'svelte';
import type { SettingSection } from '$lib/settings-ui/settings';
import type { SelfTest } from '$lib/shell/selftest';
import Performance from './Performance.svelte';
import { revealNamed } from './settings-anchor.svelte';
import { COPY } from './Performance.search';

const fetchSelfTest = vi.fn<() => Promise<SelfTest>>();

vi.mock('$lib/settings-ui/settings', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/settings-ui/settings')>()),
	fetchSettings: async (): Promise<SettingSection[]> => [SETTINGS],
	saveSettings: vi.fn(),
	onSettingsSaved: vi.fn()
}));
vi.mock('$lib/shell/health', () => ({
	fetchHealth: async () => ({
		loop: { worstLagSeconds: 0.04, heldCount: 0 },
		threads: null,
		database: null,
		queue: null,
		work: [],
		widest: [],
		confinement: null
	})
}));
vi.mock('$lib/api/client', async (importOriginal) => {
	const actual = await importOriginal<typeof import('$lib/api/client')>();
	const get = async (url: string) => {
		if (url === '/performance/hardware') return MACHINE;
		throw new Error('nothing is answering');
	};
	return { ...actual, api: { ...actual.api, get } };
});
vi.mock('$lib/bridge', () => ({
	bridge: { localHardware: async () => null, isDesktop: () => true }
}));
vi.mock('$lib/shell/selftest', () => ({
	fetchSelfTest: () => fetchSelfTest(),
	startSelfTest: () => fetchSelfTest(),
	POLL_MS: 1
}));

const MACHINE = vi.hoisted(() => ({
	cpu_model: 'A processor',
	cpu_count: 16,
	total_ram_bytes: 34_359_738_368,
	cuda: true,
	rocm: false,
	gpu_name: 'A graphics card',
	gpu_cards: [
		{ name: 'A graphics card', vram_bytes: 17_179_869_184, can_compute: true },
		{ name: 'A built-in card', vram_bytes: null, can_compute: false }
	],
	gpu_driver: '581.57',
	transcode_encoders: ['h264_nvenc', 'hevc_nvenc'],
	warnings: []
}));

const SETTINGS: SettingSection = vi.hoisted(() => ({
	name: 'Performance',
	settings: [
		{ key: 'performance.worker_count', value: 0, label: 'How many tasks run', scope: 'app' },
		{
			key: 'performance.step_back_while_used',
			value: true,
			label: "Use less system resources while you're working",
			help: 'While you are typing, Sift does less.',
			scope: 'app'
		},
		{
			key: 'performance.suggest_models',
			value: true,
			label: 'Suggest downloading the models',
			help: 'Suggest downloading the models from Browse on a new install.',
			scope: 'app'
		}
	]
}));

const LADDER = [1, 2, 4, 8, 16].map((at, step) => ({
	at_once: at,
	seconds: 4,
	megabytes: 100,
	megabytes_per_second: [34.6, 31.2, 32.3, 31.2, 31.2][step]
}));

/* Seventeen folders on one share, a fast local drive, seven more, and one not measured yet. */
function storage(at: number) {
	const base = {
		storage: `${String.fromCharCode(68 + at)}:\\`,
		label: `drive ${String.fromCharCode(68 + at)}:`,
		folders: 'Clips',
		folder_count: 1,
		remote: false,
		failed: null,
		best_at_once: 16,
		levels: LADDER.map((one) => ({ ...one, megabytes_per_second: 5259 - one.at_once })),
		ceiling_mb_per_second: 5259,
		small_files_per_second: 27.2,
		small_mb_per_second: 28.6,
		listed_per_second: 1487,
		achieved_mb_per_second: null,
		achieved_percent: null,
		read_megabytes: 4159.2
	};
	if (at === 0) {
		const names = Array.from({ length: 17 }, (_, n) => `Folder ${n + 1}`).join(', ');
		return {
			...base,
			storage: '\\\\nas\\media\\',
			label: '\\\\nas\\media',
			folders: names,
			folder_count: 17,
			remote: true,
			best_at_once: 1,
			levels: LADDER,
			ceiling_mb_per_second: 34.6
		};
	}
	if (at === 9)
		return {
			...base,
			failed: 'Sift measures it by itself once nothing else reads it',
			levels: [],
			best_at_once: null,
			ceiling_mb_per_second: null
		};
	return base;
}

const REASON =
	'Measured: the computer running Sift encoded 12 clips at the same time without falling behind, 4 clips more than it was finishing at 8. Sift is sure of this number, because each number was read 3 times in turn.';

const TEN_DRIVES = {
	job_id: null,
	running: false,
	rounds: 5,
	step: null,
	seconds_left: null,
	whole_seconds: 299,
	whole_timed: true,
	finished: true,
	measured: true,
	progress: null,
	share_reads_now: 0,
	whole_to_come: false,
	whole_due: false,
	held_while_measuring: 0,
	full_while_measuring: 0,
	notes: [
		'Faces at 4 at the same time was measured while other programs were busy.',
		'Everything recommended ran together for 40 s and Sift kept up.',
		'Sift tried 1 other mix.'
	],
	warnings: ['Faces at 4 at the same time was measured while other programs were busy.'],
	card: {
		encoder: 'h264_nvenc',
		decodes_on_card: true,
		failed: null,
		best_at_once: 4,
		levels: [2, 4, 8].map((at) => ({
			at_once: at,
			seconds: 3,
			finished: at,
			per_second: 1.2,
			responsive: true,
			busy: false
		}))
	},
	models: ['Faces', 'Smart Search', 'Watermarks'].map((name) => ({
		name,
		device: 'nvidia',
		failed: null,
		best_at_once: 4,
		seconds_per_file: 1.5,
		megabytes: 900,
		card_megabytes: 400,
		levels: [2, 4, 8].map((at) => ({ at_once: at, files_per_second: 0.4, failed: 0, busy: false }))
	})),
	measurement: {
		cores: 8,
		levels: [],
		failed: null,
		decode: { frames_per_second: 3146, seek_seconds: 0.012 },
		storages: Array.from({ length: 10 }, (_, at) => storage(at))
	},
	recommendations: [
		{
			key: 'performance.worker_count',
			label: 'How many tasks run at the same time',
			current: 23,
			suggested: 18,
			reason: REASON,
			differs: true,
			sure: true
		},
		{
			key: 'performance.generation_limit',
			label: 'How many previews are generated at the same time',
			current: 6,
			suggested: 8,
			reason: REASON,
			differs: true,
			sure: true
		}
	]
} as unknown as SelfTest;

let host: HTMLElement;

/* The settings search scrolls to what it found; this document has no layout to scroll. */
Element.prototype.scrollIntoView = () => {};

afterEach(() => host?.remove());

async function render(): Promise<void> {
	fetchSelfTest.mockResolvedValue(TEN_DRIVES);
	host = document.createElement('div');
	host.className = 'section-body';
	document.body.append(host);
	mount(Performance, { target: host });
	await vi.waitFor(() =>
		expect(host.querySelector('[data-testid="self-test-storages"]')).not.toBeNull()
	);
	flushSync();
}

/** In view: not inside a fold that is shut (a fold's own summary is in view). */
function seen(element: Element): boolean {
	for (let at = element.parentElement; at; at = at.parentElement) {
		if (at instanceof HTMLDetailsElement && !at.open && element.closest('summary') === null) {
			return false;
		}
	}
	return true;
}

/* A block of text a person reads as one line or more: a ladder list counts once. */
const BLOCKS = 'p, li, dt, summary, h2, h3, .name, .help, .figures > span, ul';

function blocks(within: Element): Element[] {
	return [...within.querySelectorAll(BLOCKS)].filter(
		(one) => seen(one) && !one.closest('ul li') && (one.textContent ?? '').trim() !== ''
	);
}

function figures(text: string): number {
	return (text.match(/\d[\d,.]*/g) ?? []).length;
}

it('keeps one row per drive in view and every figure folded under it', async () => {
	await render();
	const drives = [...host.querySelectorAll('[data-testid="self-test-storages"] .storage')];
	const perDrive = drives.map((one) => blocks(one).length);
	const headings = [...host.querySelectorAll('h2, h3')].filter(seen).length;
	const crowded = blocks(host).filter(
		(one) => (one.matches('ul') || !one.querySelector(BLOCKS)) && figures(one.textContent ?? '') > 2
	);
	const words = blocks(host)
		.filter((one) => one.matches('ul') || !one.querySelector(BLOCKS))
		.reduce((sum, one) => sum + (one.textContent ?? '').trim().split(/\s+/).length, 0);
	/* Drawn as one list of figures per drive, this fixture read 8 blocks a drive, 20 lines of more
	   than two figures and 1,205 words in view. */
	expect(
		perDrive.every((one) => one <= 5),
		String(perDrive)
	).toBe(true);
	expect(words).toBeLessThanOrEqual(375);
	expect(drives).toHaveLength(10);
	expect(headings).toBeLessThanOrEqual(5);
	expect(crowded.map((one) => one.textContent)).toEqual([]);
	for (const one of drives) expect(one.querySelectorAll('.row')).toHaveLength(1);
});

it('opens the fold a search hit lands in', async () => {
	await render();
	const fold = host.querySelector<HTMLDetailsElement>('[id="performance.found"]');
	expect(fold?.open).toBe(false);
	await revealNamed(COPY.measure.gpu, 'performance');
	expect(fold?.open).toBe(true);
});

it('folds the Browse suggestion under its own words, and a search for it opens them', async () => {
	await render();
	const fold = host.querySelector<HTMLDetailsElement>('[id="performance.suggesting"]');
	await vi.waitFor(() => expect(fold?.textContent).toContain('Suggest downloading the models'));
	expect(fold?.open).toBe(false);
	expect(fold?.querySelector('summary')?.textContent?.trim()).toBe(COPY.suggesting);
	await revealNamed(COPY.suggesting, 'performance');
	expect(fold?.open).toBe(true);
});

it('puts whether Sift is keeping up first and the settings under their heading third', async () => {
	await render();
	const headings = [...host.querySelectorAll('h2')].map((one) => one.textContent?.trim());
	expect(headings).toEqual([
		COPY.keepingUp.name,
		COPY.much.atOnce,
		COPY.measure.name,
		COPY.hardware.thisDevice
	]);
	const group = host.querySelector('[id="performance.concurrency"]')?.closest('section');
	expect(group?.querySelector('h2')?.textContent?.trim()).toBe(COPY.much.atOnce);
});

/* The pane as it was seen: five readings disturbed, three suggestions that change nothing beside
   two that do. */
const DISTURBED = [
	'The GPU at 1, 2, 4 at the same time was measured while other programs were busy.',
	'Smart Search at 1 at the same time was measured while other programs were busy.',
	'Watermarks at 1, 2, 4 at the same time was measured while other programs were busy.',
	'Encoding 1, 2, 4, 8 at the same time was measured while other programs were busy.',
	'On \\\\nas\\media, reading 1, 2, 3, 4 at the same time was measured while other programs were busy.'
];
const SAME = (key: string, label: string, at: number) => ({
	key,
	label,
	current: 0,
	suggested: at,
	reason: REASON,
	differs: false,
	sure: true
});
const AS_SEEN = {
	...TEN_DRIVES,
	notes: [...DISTURBED, 'Sift tried 1 other mix.'],
	warnings: DISTURBED,
	recommendations: [
		...(TEN_DRIVES.recommendations as unknown[]),
		SAME('performance.share_reads', 'How many files are read at the same time from a share', 0),
		SAME('performance.faces_limit', 'How many faces are found at the same time', 4),
		SAME('performance.watermark_limit', 'How many watermarks are read at the same time', 2)
	]
} as unknown as SelfTest;

it('says the disturbed readings and the matching settings once each, and keeps three device rows', async () => {
	fetchSelfTest.mockResolvedValue(AS_SEEN);
	host = document.createElement('div');
	host.className = 'section-body';
	document.body.append(host);
	mount(Performance, { target: host });
	await vi.waitFor(() =>
		expect(host.querySelector('[data-testid="self-test-storages"]')).not.toBeNull()
	);
	flushSync();
	const leaves = blocks(host).filter((one) => one.matches('ul') || !one.querySelector(BLOCKS));
	const words = leaves.reduce(
		(sum, one) => sum + (one.textContent ?? '').trim().split(/\s+/).length,
		0
	);
	const machine = [...host.querySelectorAll('[data-testid="hardware"] dt')].filter(seen);
	const rows = [...host.querySelectorAll('.suggestion')].filter(seen);
	const busy = leaves.filter((one) =>
		/results may be inaccurate because other apps were busy/.test(one.textContent ?? '')
	);
	/* Drawn before: 94 blocks and 495 words in view, five busy lines, five suggestion rows (three
	   changing nothing) and every device row Sift has. */
	expect(words).toBeLessThanOrEqual(380);
	expect(busy.map((one) => one.textContent?.trim())).toEqual([COPY.measure.disturbed(DISTURBED)]);
	expect(rows.map((one) => one.getAttribute('data-key'))).toEqual([
		'performance.worker_count',
		'performance.generation_limit'
	]);
	expect(host.querySelector('[data-testid="self-test-matched"]')?.textContent?.trim()).toBe(
		COPY.measure.matched(3)
	);
	const found = host.querySelector('[data-testid="self-test-found"]');
	expect(found?.textContent).toContain(DISTURBED[4]);
	expect(found?.querySelector('[data-testid="self-test-matching"]')?.textContent).toContain(
		'How many faces are found at the same time'
	);
	expect(machine.map((one) => one.textContent?.trim())).toEqual([
		COPY.hardware.cpu,
		COPY.hardware.memory,
		COPY.hardware.gpu
	]);
});

it('sets to Automatic only the number a person set, and counts only it', async () => {
	const { saveSettings } = await import('$lib/settings-ui/settings');
	vi.mocked(saveSettings).mockClear();
	fetchSelfTest.mockResolvedValue({
		...TEN_DRIVES,
		recommendations: [
			(TEN_DRIVES.recommendations as unknown[])[0],
			SAME('performance.generation_limit', 'How many previews are generated at the same time', 6)
		]
	} as unknown as SelfTest);
	host = document.createElement('div');
	host.className = 'section-body';
	document.body.append(host);
	mount(Performance, { target: host });
	const apply = () =>
		[...host.querySelectorAll('button')].find((one) =>
			one.textContent?.includes(COPY.measure.apply(1))
		);
	await vi.waitFor(() => expect(apply()).toBeDefined());
	expect(apply()?.textContent).toContain(COPY.measure.apply(1));
	apply()!.click();
	await vi.waitFor(() => expect(saveSettings).toHaveBeenCalled());
	expect(saveSettings).toHaveBeenCalledWith({ 'performance.worker_count': 0 });
});
