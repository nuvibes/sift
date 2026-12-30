/* Where the three Recognition features stand, on Identify's page, each linked to its own pane. */

import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import type { SettingEntry } from '$lib/settings-ui/settings';
import { settingChanges } from '$lib/library/changes.svelte';
import { noServerAt } from '../../test-setup';

/* Left unanswered: what the shared settings listeners read again on the bell. */
noServerAt('/api/settings');

const mocks = vi.hoisted(() => ({
	fetchSettings: vi.fn(),
	saveSettings: vi.fn(),
	faceSettings: vi.fn(),
	semanticStatus: vi.fn(),
	watermarkStatus: vi.fn(),
	refresh: vi.fn(async () => {})
}));

vi.mock('$lib/settings-ui/settings', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/settings-ui/settings')>()),
	fetchSettings: mocks.fetchSettings,
	saveSettings: mocks.saveSettings
}));

vi.mock('$lib/people/faces.svelte', () => ({
	FACES_ENABLED_KEY: 'faces.enabled',
	FACES_DEVICE_KEY: 'faces.device',
	faceSettings: mocks.faceSettings
}));

vi.mock('$lib/search/semantic.svelte', () => ({
	SEMANTIC_ENABLED_KEY: 'semantic.enabled',
	SEMANTIC_DEVICE_KEY: 'semantic.device',
	semanticStatus: mocks.semanticStatus
}));

vi.mock('$lib/jobs/semantic-runs.svelte', () => ({
	availability: { refresh: mocks.refresh }
}));

vi.mock('$lib/library/watermarks.svelte', () => ({
	WATERMARKS_ENABLED_KEY: 'watermarks.enabled',
	WATERMARKS_DEVICE_KEY: 'watermarks.device',
	watermarkStatus: mocks.watermarkStatus
}));

import RecognitionSection from './RecognitionSection.svelte';
import { runsOn } from './runs-on.svelte';

const DEVICE = { choices: ['auto', 'cpu', 'nvidia'], choice_labels: ['Automatic', 'CPU', 'GPU'] };

function entry(key: string, over: Partial<SettingEntry> = {}): SettingEntry {
	return { key, value: false, default: false, label: key, ...over };
}

function settings(on: { faces?: boolean; semantic?: boolean; watermarks?: boolean } = {}) {
	return [
		{
			name: 'Identify',
			settings: [
				entry('faces.enabled', { label: 'Recognize faces in your library', value: !!on.faces }),
				entry('faces.device', { value: 'cpu', ...DEVICE })
			]
		},
		{
			name: 'Smart Search',
			settings: [
				entry('semantic.enabled', { label: 'Smart Search', value: !!on.semantic }),
				entry('semantic.device', { value: 'cpu', ...DEVICE })
			]
		},
		{
			name: 'Watermarks',
			settings: [
				entry('watermarks.enabled', {
					label: 'Scan files for Site watermarks',
					value: !!on.watermarks
				}),
				entry('watermarks.device', { value: 'cpu', ...DEVICE })
			]
		}
	];
}

function faces(over: Record<string, unknown> = {}) {
	return {
		enabled: false,
		ready: true,
		device: 'cpu',
		device_problem: null,
		last_run_at: null,
		never_scanned: 0,
		scanned_under_older_rules: 0,
		...over
	};
}

function semantic(over: Record<string, unknown> = {}) {
	return {
		supported: true,
		enabled: false,
		ready: true,
		device: 'cpu',
		indexed_frames: 0,
		described_files: 0,
		waiting_files: 0,
		problem: null,
		...over
	};
}

function watermarks(over: Record<string, unknown> = {}) {
	return {
		enabled: false,
		ready: true,
		device: 'cpu',
		read_files: 0,
		marks_found: 0,
		waiting_files: 0,
		problem: null,
		...over
	};
}

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

beforeEach(() => {
	vi.clearAllMocks();
	mocks.saveSettings.mockResolvedValue(undefined);
	vi.spyOn(runsOn, 'read').mockResolvedValue(undefined);
	host = document.createElement('div');
	document.body.append(host);
});

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	runsOn.byFeature = {};
	host.remove();
});

async function draw(
	on: { faces?: boolean; semantic?: boolean; watermarks?: boolean },
	states: {
		faces?: Record<string, unknown>;
		semantic?: Record<string, unknown>;
		watermarks?: Record<string, unknown>;
	} = {}
): Promise<void> {
	mocks.fetchSettings.mockResolvedValue(settings(on));
	mocks.faceSettings.mockResolvedValue(faces(states.faces));
	mocks.semanticStatus.mockResolvedValue(semantic(states.semantic));
	mocks.watermarkStatus.mockResolvedValue(watermarks(states.watermarks));
	drawn = mount(RecognitionSection, { target: host }) as Record<string, unknown>;
	await vi.waitFor(() => expect(mocks.watermarkStatus).toHaveBeenCalled(), { interval: 1 });
	for (let turn = 0; turn < 6; turn += 1) await tick();
	flushSync();
}

/** The rows and the boxes, in the order drawn: `row:<its link>:<On or Off>` or `note:<line>`. */
function order(): string[] {
	return [...host.querySelectorAll('.state, .recognition-note .status')].map((one) => {
		if (!one.matches('.state')) return `note:${one.textContent?.trim() ?? ''}`;
		const link = one.parentElement?.querySelector('a')?.getAttribute('href') ?? '';
		return `row:${link}:${one.textContent?.trim() ?? ''}`;
	});
}

it('says whether each feature is on, links to its own pane, and says where it stands', async () => {
	await draw(
		{ faces: true, watermarks: true },
		{ faces: { never_scanned: 12 }, watermarks: { read_files: 4, marks_found: 1 } }
	);

	expect(order()).toEqual([
		'row:/settings/faces#faces.enabled:On',
		'note:Ready. Running on the CPU. 12 files not scanned for faces yet.',
		'row:/settings/semantic#semantic.enabled:Off',
		'note:Turned off.',
		'row:/settings/watermarks#watermarks.enabled:On',
		'note:Ready. Running on the CPU. 4 files scanned, 1 with a watermark. Every file is scanned.'
	]);
	expect(host.textContent).toContain('Recognition');
});

it('wears no ready mark while it is still checking, and says where each runs by itself', async () => {
	await draw(
		{ faces: true, semantic: true },
		{ faces: { device_checking: true }, semantic: { device_checking: true } }
	);
	const notes = () => [...host.querySelectorAll('.recognition-note')].slice(0, 2);
	const marks = () => notes().map((one) => one.querySelector('[data-icon], .icon')?.outerHTML);
	for (const one of notes())
		expect(one.textContent).toContain(
			'Sift is still checking whether the models run on the GPU or the CPU.'
		);
	const checking = marks();
	expect(host.textContent).not.toContain('Download the models in');

	mocks.faceSettings.mockResolvedValue(faces());
	mocks.semanticStatus.mockResolvedValue(semantic());
	await vi.waitFor(
		() => {
			for (const one of notes()) expect(one.textContent).toContain('Ready. Running on the CPU.');
		},
		{ timeout: 9000 }
	);
	flushSync();
	expect(checking[0]).toBeTruthy();
	expect(marks()[0], 'the mark says ready only with the sentence').not.toBe(checking[0]);
	expect(marks()[1]).not.toBe(checking[1]);
}, 15_000);

it('asks what Automatic settled on again once the check lands', async () => {
	let settled = 'CPU';
	vi.spyOn(runsOn, 'read').mockImplementation(async () => {
		runsOn.byFeature = { faces: settled };
	});
	await draw({ faces: true }, { faces: { device: 'auto', device_checking: true } });
	expect(runsOn.byFeature, 'nothing is said of a device not known yet').toEqual({});

	settled = 'GPU: harbor card';
	mocks.faceSettings.mockResolvedValue(faces({ device: 'auto' }));
	await vi.waitFor(
		() => expect(host.textContent).toContain('Running on Automatic (GPU: harbor card).'),
		{ timeout: 9000 }
	);
}, 15_000);

it('says what Automatic settled on, as each pane does', async () => {
	vi.spyOn(runsOn, 'read').mockImplementation(async () => {
		runsOn.byFeature = { faces: 'GPU: harbor card', semantic: 'CPU' };
	});
	await draw(
		{ faces: true, semantic: true, watermarks: true },
		{
			faces: { device: 'auto' },
			semantic: { device: 'auto' },
			watermarks: { device: 'auto' }
		}
	);

	const notes = order().filter((one) => one.startsWith('note:'));
	expect(notes[0]).toBe('note:Ready. Running on Automatic (GPU: harbor card).');
	expect(notes[1]).toContain('Ready. Running on Automatic (CPU). ');
	expect(notes[2]).toContain('Ready. Running on Automatic. ');
});

it("draws no switch: each is turned on or off on its feature's own pane", async () => {
	await draw({});

	expect(host.querySelector('[role="switch"]')).toBeNull();
	expect(host.querySelector('[id="faces.enabled"]')).toBeNull();
	expect([...host.querySelectorAll('a')].map((one) => one.textContent?.trim())).toEqual([
		'Open Faces settings',
		'Open Smart Search settings',
		'Open Watermarks settings'
	]);
	expect(mocks.saveSettings).not.toHaveBeenCalled();
});

it('says where to download the models, with the way to that row on its own section', async () => {
	await draw({ semantic: true }, { semantic: { ready: false, problem: null } });

	const note = [...host.querySelectorAll('.recognition-note')].find((one) =>
		one.textContent?.includes("On, but the models aren't downloaded yet.")
	);
	const link = note?.querySelector('a');
	expect(note?.textContent).toContain('Download the models in');
	expect(link?.getAttribute('href')).toBe('/settings/semantic#semantic.download');
	expect(link?.textContent).toBe('Smart Search');
});

it('offers no Smart Search row on a device that cannot hold the index, only why', async () => {
	await draw({}, { semantic: { supported: false, problem: 'This copy cannot load the add-on.' } });

	expect(host.querySelector('a[href="/settings/semantic#semantic.enabled"]')).toBeNull();
	expect(host.textContent).toContain('This copy cannot load the add-on.');
});

it('draws the features again once a re-read succeeds after one that failed', async () => {
	await draw({ faces: true });
	mocks.fetchSettings.mockRejectedValueOnce(new Error('down'));
	settingChanges.changed();
	await vi.waitFor(() => {
		flushSync();
		expect(order()).toEqual([]);
	});
	settingChanges.changed();
	await vi.waitFor(() => {
		flushSync();
		expect(order().length).toBeGreaterThan(0);
	});
});
