/*
 * The presses on the Watermarks pane: the switch, downloading the models and downloading them
 * again, deleting the results, and what the pane says while a download runs or after a press fails.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import { words as wordsOn } from '$lib/design/testing.svelte';
import type { SettingEntry } from '$lib/settings-ui/settings';
import { noServerAt } from '../../test-setup';
import { COPY } from './Watermarks.search';

noServerAt('/api/performance/models');
// How the task stands is read with its When, and is no part of these tests.
noServerAt('/api/jobs');

const mocks = vi.hoisted(() => ({
	fetchSettings: vi.fn(),
	saveSettings: vi.fn(),
	watermarkStatus: vi.fn(),
	fetchWatermarkModels: vi.fn(),
	forgetWatermarkReads: vi.fn(),
	said: [] as unknown[],
	modelFetch: {
		running: false,
		fraction: 0,
		status: '',
		outcome: null as string | null,
		resume: async () => {},
		follow: vi.fn(),
		couldNotStart: vi.fn()
	}
}));

vi.mock('$lib/shell/toasts.svelte', () => ({
	toasts: { show: (words: unknown) => mocks.said.push(words) }
}));
vi.mock('$lib/settings-ui/settings', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/settings-ui/settings')>()),
	fetchSettings: mocks.fetchSettings,
	saveSettings: mocks.saveSettings
}));
vi.mock('$lib/library/watermarks.svelte', () => ({
	WATERMARKS_ENABLED_KEY: 'watermarks.enabled',
	WATERMARKS_DEVICE_KEY: 'watermarks.device',
	watermarkStatus: mocks.watermarkStatus,
	fetchWatermarkModels: mocks.fetchWatermarkModels,
	forgetWatermarkReads: mocks.forgetWatermarkReads
}));
vi.mock('$lib/jobs/watermarks-runs.svelte', () => ({ modelFetch: mocks.modelFetch }));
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

import Watermarks from './Watermarks.svelte';
import DrilldownPage from './DrilldownPage.svelte';
import { drilldown } from './drilldown.svelte';

function entry(key: string, over: Partial<SettingEntry> = {}): SettingEntry {
	return { key, value: false, default: false, label: key, ...over };
}

let host: HTMLElement;
const drawn: Record<string, unknown>[] = [];

beforeEach(() => {
	vi.clearAllMocks();
	mocks.saveSettings.mockResolvedValue(undefined);
	host = document.createElement('div');
	document.body.append(host);
});

afterEach(() => {
	for (const one of drawn.splice(0)) unmount(one);
	host.remove();
	drilldown.close();
	mocks.said.length = 0;
	Object.assign(mocks.modelFetch, { running: false, fraction: 0, status: '', outcome: null });
});

async function settle() {
	for (let turn = 0; turn < 8; turn += 1) {
		await tick();
		await Promise.resolve();
	}
	flushSync();
}

async function draw(enabled: boolean, state: Record<string, unknown> = {}): Promise<void> {
	mocks.fetchSettings.mockResolvedValue([
		{
			name: 'Watermarks',
			settings: [
				entry('watermarks.enabled', { label: 'Scan files for Site watermarks', value: enabled }),
				entry('watermarks.device', {
					label: 'Run watermark recognition on',
					value: 'cpu',
					choices: ['cpu', 'nvidia'],
					choice_labels: ['CPU', 'GPU']
				})
			]
		}
	]);
	mocks.watermarkStatus.mockResolvedValue({
		enabled,
		ready: true,
		device: 'cpu',
		read_files: 0,
		marks_found: 0,
		waiting_files: 0,
		running_jobs: 0,
		problem: null,
		installed: [],
		...state
	});
	drawn.push(mount(Watermarks, { target: host }) as Record<string, unknown>);
	drawn.push(
		mount(DrilldownPage, { target: host, props: { behind: 'Watermarks' } }) as Record<
			string,
			unknown
		>
	);
	await vi.waitFor(() => expect(mocks.watermarkStatus).toHaveBeenCalled(), { interval: 1 });
	await settle();
}

const press = (id: string) =>
	host.querySelector<HTMLButtonElement>(`[id="${id}"] .control button`) as HTMLButtonElement;

describe('the switch', () => {
	it('turns reading on, saves it, and reads where it stands again', async () => {
		await draw(false, { enabled: false });
		const reads = mocks.watermarkStatus.mock.calls.length;

		host.querySelector<HTMLButtonElement>('[role="switch"]')?.click();
		await settle();

		expect(mocks.saveSettings).toHaveBeenCalledWith({ 'watermarks.enabled': true });
		expect(mocks.watermarkStatus.mock.calls.length).toBeGreaterThan(reads);
		expect(host.querySelector('[id="watermarks.more"]')).not.toBeNull();
	});

	it('falls back when the save is refused, and says so', async () => {
		mocks.saveSettings.mockRejectedValue(new Error('refused'));
		await draw(false, { enabled: false });

		host.querySelector<HTMLButtonElement>('[role="switch"]')?.click();
		await settle();

		expect(mocks.said).toHaveLength(1);
		expect(host.querySelector('[id="watermarks.more"]')).toBeNull();
	});
});

describe('the models', () => {
	it('downloads them with a press while reading is on and they are not here', async () => {
		mocks.fetchWatermarkModels.mockResolvedValue({ job_id: 'job-3' });
		await draw(true, { ready: false });

		press('watermarks.download').click();
		await settle();

		expect(mocks.fetchWatermarkModels).toHaveBeenCalledWith(false);
		expect(mocks.modelFetch.follow).toHaveBeenCalledWith('job-3');
	});

	it('says why when the download could not start', async () => {
		mocks.fetchWatermarkModels.mockRejectedValue(new Error('down'));
		await draw(true, { ready: false });

		press('watermarks.download').click();
		await settle();

		expect(mocks.modelFetch.couldNotStart).toHaveBeenCalledWith(COPY.models.couldNotStart);
	});

	it('draws the download running with its bar and its sentence', async () => {
		Object.assign(mocks.modelFetch, { running: true, fraction: 0.5, status: 'Downloading 1 of 2' });
		await draw(true, { ready: false });

		const row = host.querySelector('[id="watermarks.download"]');
		expect(wordsOn(row?.querySelector('.control button'))).toBe(COPY.models.downloading);
		expect(row?.textContent).toContain('Downloading 1 of 2');
	});

	it('says how the last download ended', async () => {
		mocks.modelFetch.outcome = 'Sift downloaded the models.';
		await draw(true);

		expect(host.textContent).toContain('Sift downloaded the models.');
	});

	it('downloads them again from More settings, forced', async () => {
		mocks.fetchWatermarkModels.mockResolvedValue({ job_id: 'job-4' });
		await draw(true);

		press('watermarks.more').click();
		await settle();
		expect(drilldown.title).toBe(COPY.more.label);
		press('watermarks.models').click();
		await settle();

		expect(mocks.fetchWatermarkModels).toHaveBeenCalledWith(true);
	});

	it('draws the device row on More settings, not on the pane', async () => {
		await draw(true);
		expect(host.textContent).not.toContain('Run watermark recognition on');
		press('watermarks.more').click();
		await settle();

		expect(host.textContent).toContain('Run watermark recognition on');
	});
});

describe('deleting the results', () => {
	it('asks first, deletes them, and says how many went', async () => {
		mocks.forgetWatermarkReads.mockResolvedValue({ removed: 40 });
		await draw(true, { read_files: 40 });

		press('watermarks.forget').click();
		await settle();
		expect(mocks.forgetWatermarkReads).not.toHaveBeenCalled();
		[...document.querySelectorAll<HTMLButtonElement>('[role="alertdialog"] button')]
			.find((one) => wordsOn(one) === 'Delete results')
			?.click();
		await settle();

		expect(mocks.forgetWatermarkReads).toHaveBeenCalledTimes(1);
		expect(mocks.said).toContain(
			"40 watermark results deleted. Sites on your files didn't change."
		);
	});

	it('says so when they could not be deleted', async () => {
		mocks.forgetWatermarkReads.mockRejectedValue(new Error('down'));
		await draw(true, { read_files: 40 });

		press('watermarks.forget').click();
		await settle();
		[...document.querySelectorAll<HTMLButtonElement>('[role="alertdialog"] button')]
			.find((one) => wordsOn(one) === 'Delete results')
			?.click();
		await settle();

		expect(mocks.said).toHaveLength(1);
	});
});

describe('when the settings cannot be read', () => {
	it('says so instead of the pane', async () => {
		mocks.fetchSettings.mockRejectedValue(new Error('down'));
		mocks.watermarkStatus.mockResolvedValue(null);
		drawn.push(mount(Watermarks, { target: host }) as Record<string, unknown>);

		await vi.waitFor(() =>
			expect(host.textContent).toContain("Sift couldn't load these settings.")
		);
	});
});
