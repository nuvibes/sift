/* Links to rows the Faces pane is not drawing, and what the pane reads again as jobs run. */

import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';

import type { SettingEntry } from '$lib/settings-ui/settings';
import { noServerAt, pressWithMouse } from '../../test-setup';

noServerAt('/api/performance/models');
// How the task stands is read with its When, and is no part of these tests.
noServerAt('/api/jobs');

const mocks = vi.hoisted(() => ({
	show: vi.fn(),
	fetchSettings: vi.fn(),
	saveSettings: vi.fn(),
	faceSettings: vi.fn(),
	sweep: {
		jobId: null as string | null,
		announceWith: () => {},
		resume: async () => {},
		follow: vi.fn()
	},
	still: { running: false, outcome: null, settled: null, resume: async () => {} }
}));

vi.mock('./FacesLists.svelte', () => ({ default: () => ({}) }));
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: mocks.show } }));
vi.mock('$lib/jobs/watch-removal.svelte', () => ({
	faceRemoval: mocks.still,
	indexRemoval: mocks.still
}));
vi.mock('$lib/people/faces-runs.svelte', () => ({ modelFetch: mocks.still }));
vi.mock('$lib/settings-ui/settings', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/settings-ui/settings')>()),
	fetchSettings: mocks.fetchSettings,
	saveSettings: mocks.saveSettings
}));
vi.mock('$lib/people/faces.svelte', () => ({
	FACES_ENABLED_KEY: 'faces.enabled',
	FACES_DEVICE_KEY: 'faces.device',
	faceSettings: mocks.faceSettings,
	fetchModels: vi.fn(),
	forgetFaces: vi.fn(),
	regroupFaces: vi.fn(),
	scanLibrary: vi.fn(),
	stopScanning: vi.fn(),
	sweep: mocks.sweep
}));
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

import Faces from './Faces.svelte';
import DrilldownPage from './DrilldownPage.svelte';
import { COPY } from './Faces.search';
import { drilldown } from './drilldown.svelte';
import { revealSetting } from './settings-anchor.svelte';
import { jobChanges } from '$lib/library/changes.svelte';

function entry(key: string, over: Partial<SettingEntry> = {}): SettingEntry {
	return { key, value: false, default: false, label: key, ...over };
}

function feature(over: Record<string, unknown> = {}) {
	return {
		enabled: true,
		ready: true,
		family: 'accurate',
		device: 'cpu',
		depth: 'fast',
		device_problem: null,
		last_run_at: null,
		measured_by_another_model: 0,
		references_without_pictures: 0,
		never_scanned: 0,
		scanned_under_older_rules: 0,
		installed: [],
		...over
	};
}

let host: HTMLElement;
const drawn: Record<string, unknown>[] = [];

beforeEach(() => {
	Element.prototype.scrollIntoView = vi.fn();
	Element.prototype.setPointerCapture = vi.fn();
	Element.prototype.releasePointerCapture = vi.fn();
	Element.prototype.hasPointerCapture = vi.fn(() => false);
	mocks.saveSettings.mockResolvedValue(undefined);
	host = document.createElement('div');
	host.className = 'section-body';
	document.body.append(host);
});

afterEach(() => {
	for (const one of drawn.splice(0)) unmount(one);
	drilldown.close();
	vi.resetAllMocks();
	document.body.innerHTML = '';
});

async function settle(): Promise<void> {
	for (let turn = 0; turn < 12; turn += 1) await tick();
	flushSync();
}

async function draw(enabled: boolean, state: Record<string, unknown> = {}): Promise<void> {
	mocks.fetchSettings.mockResolvedValue([
		{
			name: 'Identify',
			settings: [
				entry('faces.enabled', { label: 'Recognize faces in your library', value: enabled }),
				entry('faces.effort', {
					label: 'How thorough',
					value: 'balanced',
					choices: ['quick', 'balanced'],
					choice_labels: ['Quick', 'Balanced']
				})
			]
		}
	]);
	mocks.faceSettings.mockResolvedValue(feature(state));
	drawn.push(mount(Faces, { target: host }));
	drawn.push(mount(DrilldownPage, { target: host, props: { behind: 'Faces' } }));
	await settle();
}

const rung = () =>
	[...document.querySelectorAll<HTMLElement>('[data-sift-found]')].map((one) => one.id);

it('answers a link to the running scan by ringing the press that starts one', async () => {
	await draw(true);
	await expect(revealSetting('faces.sweep')).resolves.toBe(true);
	expect(mocks.show).toHaveBeenCalledExactlyOnceWith(COPY.sweep.notRunning);
	await vi.waitFor(() => expect(rung()).toEqual(['faces.rescan']));
});

it('rings nothing for the running scan where no scan can be started', async () => {
	await draw(true, { device_problem: 'no such device' });
	await expect(revealSetting('faces.sweep')).resolves.toBe(false);
	expect(mocks.show).toHaveBeenCalledExactlyOnceWith(COPY.sweep.notRunning);
	expect(rung()).toEqual([]);
});

it.each([
	['faces.rescan', COPY.rescan.label],
	['faces.models', COPY.models.again]
])('answers a link to %s before the models are here by ringing the download', async (key, row) => {
	await draw(true, { ready: false });
	await expect(revealSetting(key)).resolves.toBe(true);
	expect(mocks.show).toHaveBeenCalledExactlyOnceWith(COPY.models.notReady(row));
	await vi.waitFor(() => expect(rung()).toEqual(['faces.download']));
});

it('rings where the switch is instead while recognition is off', async () => {
	await draw(false, { enabled: false, ready: false });
	await expect(revealSetting('faces.models')).resolves.toBe(true);
	expect(mocks.show).toHaveBeenCalledExactlyOnceWith(COPY.models.notReady(COPY.models.again));
	await vi.waitFor(() => expect(rung()).toEqual(['faces.scan']));
});

it('follows the jobs as they run, keeping what it shows when a read fails', async () => {
	await draw(true);
	const said = () => host.textContent?.replace(/\s+/g, ' ') ?? '';
	expect(said()).not.toContain('measured by the previous model');

	mocks.faceSettings.mockResolvedValue(feature({ measured_by_another_model: 7 }));
	jobChanges.changed();
	await vi.waitFor(() => {
		flushSync();
		expect(said()).toContain('7 files still have faces measured by the previous model');
	});

	const reads = mocks.faceSettings.mock.calls.length;
	mocks.faceSettings.mockRejectedValue(new Error('offline'));
	jobChanges.changed();
	await vi.waitFor(() => expect(mocks.faceSettings.mock.calls.length).toBeGreaterThan(reads), {
		timeout: 5000
	});
	await settle();
	expect(said()).toContain('7 files still have faces measured by the previous model');
});

it('saves how thorough the scans are from the pane itself', async () => {
	await draw(true);
	const dial = host.querySelector<HTMLElement>('[id="faces.effort-control"]');
	expect(dial?.textContent).toContain('Balanced');
	pressWithMouse(dial!);
	await settle();
	const quick = [...document.body.querySelectorAll<HTMLElement>('.ui-select-item')].find(
		(one) => one.querySelector('.ui-select-item-label')?.textContent?.trim() === 'Quick'
	);
	pressWithMouse(quick!);
	await settle();

	expect(mocks.saveSettings).toHaveBeenCalledExactlyOnceWith({ 'faces.effort': 'quick' });
	expect(dial?.textContent).toContain('Quick');
});
