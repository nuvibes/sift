/*
 * The presses on the Faces pane: the switch, grouping again, identifying every file again and
 * canceling it, downloading the models, deleting face data, and what the pane says while each
 * runs or after it fails.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import { words as wordsOn } from '$lib/design/testing.svelte';
import type { SettingEntry } from '$lib/settings-ui/settings';
import { settingChanges } from '$lib/library/changes.svelte';
import { noServerAt } from '../../test-setup';
import { COPY } from './Faces.search';

noServerAt('/api/creator-art');
noServerAt('/api/jobs');
noServerAt('/api/performance/models');
noServerAt('/api/settings');

const mocks = vi.hoisted(() => ({
	fetchSettings: vi.fn(),
	saveSettings: vi.fn(),
	faceSettings: vi.fn(),
	fetchModels: vi.fn(),
	forgetFaces: vi.fn(),
	regroupFaces: vi.fn(),
	scanLibrary: vi.fn(),
	stopScanning: vi.fn(),
	said: [] as unknown[],
	sweep: {
		jobId: null as string | null,
		total: 0,
		done: 0,
		scanned: 0,
		left: 0,
		failed: 0,
		problem: null as string | null,
		unread: null as unknown,
		readUnread: vi.fn(),
		timeLeft: 'About a minute left',
		announceWith: () => {},
		resume: async () => {},
		follow: vi.fn()
	},
	modelFetch: {
		running: false,
		fraction: 0,
		status: '',
		outcome: null as string | null,
		settled: null,
		resume: async () => {},
		follow: vi.fn(),
		couldNotStart: vi.fn()
	},
	removal: {
		running: false,
		resume: async () => {},
		follow: vi.fn(),
		couldNotStart: vi.fn()
	}
}));

vi.mock('$lib/shell/toasts.svelte', () => ({
	toasts: { show: (words: unknown) => mocks.said.push(words) }
}));
vi.mock('$lib/shell/interface-state.svelte', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/shell/interface-state.svelte')>()),
	recallInterfaceState: async () => undefined
}));
vi.mock('$lib/people/fingerprint-offers', () => ({
	waitingFingerprints: async () => ({ items: [] }),
	removeWaitingFingerprints: vi.fn(),
	makePersonFromFingerprints: vi.fn()
}));
vi.mock('$lib/people/fingerprint-subscriptions', () => ({
	subscriptions: vi.fn(async () => []),
	subscribe: vi.fn(),
	pauseSubscription: vi.fn(),
	checkSubscription: vi.fn(),
	unsubscribe: vi.fn()
}));
vi.mock('$lib/api/client', async (importOriginal) => {
	const actual = await importOriginal<typeof import('$lib/api/client')>();
	return {
		...actual,
		api: {
			...actual.api,
			get: (path: string, options?: unknown) =>
				path === '/libraries'
					? Promise.resolve({ libraries: [{ name: 'Home Movies', current: true }] })
					: actual.api.get(path as never, options as never)
		}
	};
});
vi.mock('$lib/jobs/watch-removal.svelte', () => ({
	faceRemoval: mocks.removal,
	indexRemoval: mocks.removal
}));
vi.mock('$lib/settings-ui/settings', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/settings-ui/settings')>()),
	fetchSettings: mocks.fetchSettings,
	saveSettings: mocks.saveSettings
}));
vi.mock('$lib/people/faces.svelte', () => ({
	FACES_ENABLED_KEY: 'faces.enabled',
	FACES_DEVICE_KEY: 'faces.device',
	faceSettings: mocks.faceSettings,
	fetchModels: mocks.fetchModels,
	forgetFaces: mocks.forgetFaces,
	regroupFaces: mocks.regroupFaces,
	knownPeople: async () => ({ items: [], total: 0, shareable: 0 }),
	startersOffer: async () => ({ people: 0 }),
	useStarters: vi.fn(),
	scanLibrary: mocks.scanLibrary,
	stopScanning: mocks.stopScanning,
	describeWait: () => '',
	sweep: mocks.sweep
}));
vi.mock('$lib/people/fingerprint-packs', () => ({ importPack: vi.fn(), exportPack: vi.fn() }));
vi.mock('$lib/people/faces-runs.svelte', () => ({ modelFetch: mocks.modelFetch }));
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
import { drilldown } from './drilldown.svelte';

function entry(key: string, over: Partial<SettingEntry> = {}): SettingEntry {
	return { key, value: false, default: false, label: key, ...over };
}

function settings(enabled: boolean) {
	return [
		{
			name: 'Identify',
			settings: [
				entry('faces.enabled', { label: 'Use facial recognition', value: enabled }),
				entry('faces.device', {
					label: 'Run recognition on',
					value: 'nvidia',
					choices: ['cpu', 'nvidia'],
					choice_labels: ['CPU', 'GPU']
				}),
				entry('faces.minimum_quality', {
					label: 'Skip blurry faces',
					value: true,
					default: true
				}),
				entry('faces.effort', { label: 'How thorough', value: 'balanced' })
			]
		}
	];
}

function feature(over: Record<string, unknown> = {}) {
	return {
		enabled: true,
		ready: true,
		family: 'accurate',
		device: 'nvidia',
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
	Object.assign(mocks.sweep, {
		jobId: null,
		total: 0,
		done: 0,
		scanned: 0,
		left: 0,
		failed: 0,
		problem: null,
		unread: null
	});
	Object.assign(mocks.modelFetch, { running: false, fraction: 0, status: '', outcome: null });
	mocks.removal.running = false;
});

async function settle() {
	for (let turn = 0; turn < 8; turn += 1) {
		await tick();
		await Promise.resolve();
	}
	flushSync();
}

async function draw(enabled: boolean, state: Record<string, unknown> = {}): Promise<void> {
	mocks.fetchSettings.mockResolvedValue(settings(enabled));
	mocks.faceSettings.mockResolvedValue(feature(state));
	drawn.push(mount(Faces, { target: host }) as Record<string, unknown>);
	drawn.push(
		mount(DrilldownPage, { target: host, props: { behind: 'Faces' } }) as Record<string, unknown>
	);
	await vi.waitFor(() => expect(mocks.faceSettings).toHaveBeenCalled(), { interval: 1 });
	await settle();
}

async function onMorePage() {
	expect(drilldown.reveal('faces.device')).toBe(true);
	await settle();
}

const press = (id: string) =>
	host.querySelector<HTMLButtonElement>(`[id="${id}"] .control button`) as HTMLButtonElement;

describe('the switch', () => {
	it('turns recognition on, saves it, and reads where it stands again', async () => {
		await draw(false, { enabled: false });
		const reads = mocks.faceSettings.mock.calls.length;

		host.querySelector<HTMLButtonElement>('[role="switch"]')?.click();
		await settle();

		expect(mocks.saveSettings).toHaveBeenCalledWith({ 'faces.enabled': true });
		expect(mocks.faceSettings.mock.calls.length).toBeGreaterThan(reads);
		expect(host.querySelector('[id="faces.more"]')).not.toBeNull();
	});

	it("falls back when the save is refused, saying so in the server's words", async () => {
		mocks.saveSettings.mockRejectedValue(new Error('refused'));
		await draw(false, { enabled: false });

		host.querySelector<HTMLButtonElement>('[role="switch"]')?.click();
		await settle();

		expect(mocks.said).toHaveLength(1);
		expect(host.querySelector('[id="faces.more"]')).toBeNull();
		expect(host.querySelector('[role="switch"]')?.getAttribute('aria-checked')).toBe('false');
	});
});

describe('More settings', () => {
	it('opens its page from the row that names it', async () => {
		await draw(true);

		press('faces.more').click();
		await settle();

		expect(drilldown.title).toBe(COPY.more.label);
	});

	it('groups the faces again with one press, and says it has started', async () => {
		mocks.regroupFaces.mockResolvedValue(undefined);
		await draw(true);
		await onMorePage();

		press('faces.regroup').click();
		await settle();

		expect(mocks.regroupFaces).toHaveBeenCalledTimes(1);
		expect(mocks.said).toEqual([COPY.regroup.started]);
	});

	it('says so when grouping again could not start', async () => {
		mocks.regroupFaces.mockRejectedValue(new Error('down'));
		await draw(true);
		await onMorePage();

		press('faces.regroup').click();
		await settle();

		expect(mocks.said).toEqual([COPY.regroup.failed]);
	});

	it('identifies every file again, following the job it queued', async () => {
		mocks.scanLibrary.mockResolvedValue('job-7');
		await draw(true);
		await onMorePage();

		press('faces.rescan').click();
		await settle();

		expect(mocks.scanLibrary).toHaveBeenCalledWith({ everything: true });
		expect(mocks.sweep.follow).toHaveBeenCalledWith('job-7');
	});

	it('says so under the row when identifying every file could not start', async () => {
		mocks.scanLibrary.mockRejectedValue(new Error('down'));
		await draw(true);
		await onMorePage();

		press('faces.rescan').click();
		await settle();

		expect(host.textContent).toContain("Sift couldn't start the scan.");
	});

	it('saves a setting changed on the page', async () => {
		await draw(true);
		await onMorePage();

		host.querySelector<HTMLButtonElement>('[id="faces.minimum_quality"] [role="switch"]')?.click();
		await settle();

		expect(mocks.saveSettings).toHaveBeenCalledWith({ 'faces.minimum_quality': false });
	});
});

describe('the models', () => {
	it('downloads them with a press while recognition is on and they are not here', async () => {
		mocks.fetchModels.mockResolvedValue('job-2');
		await draw(true, { ready: false });

		press('faces.download').click();
		await settle();

		expect(mocks.fetchModels).toHaveBeenCalledTimes(1);
		expect(mocks.modelFetch.follow).toHaveBeenCalledWith('job-2');
	});

	it('says why when the download could not start', async () => {
		mocks.fetchModels.mockRejectedValue(new Error('down'));
		await draw(true, { ready: false });

		press('faces.download').click();
		await settle();

		expect(mocks.modelFetch.couldNotStart).toHaveBeenCalledWith(COPY.models.couldNotStart);
	});

	it('draws the download running with its bar, its sentence and its size', async () => {
		Object.assign(mocks.modelFetch, { running: true, fraction: 0.4, status: 'Downloading 2 of 5' });
		await draw(true, { ready: false });

		const row = host.querySelector('[id="faces.download"]');
		expect(wordsOn(row?.querySelector('.control button'))).toBe(COPY.models.downloading);
		expect(row?.textContent).toContain('Downloading 2 of 5');
		expect(row?.textContent).toContain(COPY.models.size);
	});

	it('says how the last download ended once it has', async () => {
		mocks.modelFetch.outcome = 'Sift downloaded the models.';
		await draw(true, { ready: true });

		expect(host.textContent).toContain('Sift downloaded the models.');
	});
});

describe('a scan of every file, followed on the pane', () => {
	it('counts down the files left while the total is not known', async () => {
		Object.assign(mocks.sweep, { jobId: 'job-1', left: 3 });
		await draw(true);

		const row = host.querySelector('[id="faces.sweep"]');
		expect(row?.textContent).toContain('3');
		expect(row?.textContent).toContain('files left to scan. About a minute left.');
	});

	it('says it is finding the files before any are counted', async () => {
		Object.assign(mocks.sweep, { jobId: 'job-1', left: 0 });
		await draw(true);

		expect(host.querySelector('[id="faces.sweep"]')?.textContent).toContain(
			'Finding the files to scan'
		);
	});

	it('draws how many are scanned of the total once it is fixed, and the files that failed', async () => {
		Object.assign(mocks.sweep, {
			jobId: 'job-1',
			total: 10,
			done: 4,
			scanned: 4,
			failed: 1,
			problem: 'The disk was busy.'
		});
		await draw(true);

		const text = host.querySelector('[id="faces.sweep"]')?.textContent ?? '';
		expect(text).toContain('4 of 10 files scanned. About a minute left.');
		expect(text).toContain("couldn't be read.");
		expect(text).toContain('The disk was busy.');
	});

	it('names and links the one file a scan could not read', async () => {
		Object.assign(mocks.sweep, {
			jobId: 'job-1',
			total: 10,
			failed: 1,
			problem: 'The disk was busy.',
			unread: { key: 'j1', id: 'A1', name: 'kestrel-vane.mp4', why: null }
		});
		await draw(true);

		const row = host.querySelector('[id="faces.sweep"]')!;
		expect(row.textContent?.replace(/\s+/g, ' ')).toContain(
			"kestrel-vane.mp4 couldn't be read. The disk was busy."
		);
		expect(row.querySelector('a')?.getAttribute('href')).toBe('/asset/A1');
	});

	it('names no file it was not told, and links nothing', async () => {
		Object.assign(mocks.sweep, {
			jobId: 'job-1',
			total: 10,
			failed: 1,
			unread: { key: 'j1', id: null, name: null, why: null }
		});
		await draw(true);

		const row = host.querySelector('[id="faces.sweep"]')!;
		expect(row.textContent?.replace(/\s+/g, ' ')).toContain("A file couldn't be read.");
		expect(row.querySelector('a')).toBeNull();
	});

	it('opens the files a scan could not read from their count', async () => {
		mocks.sweep.readUnread.mockResolvedValue({ total: 0, items: [] });
		Object.assign(mocks.sweep, { jobId: 'job-1', total: 10, failed: 4 });
		await draw(true);

		const which = [...host.querySelectorAll('button')].find((one) =>
			one.textContent?.includes('Show which')
		)!;
		which.click();
		await settle();

		expect(drilldown.title).toBe("Files that couldn't be read");
		expect(mocks.sweep.readUnread).toHaveBeenCalledWith(50, 0);
		drilldown.close();
	});

	it('cancels the scan it follows', async () => {
		mocks.stopScanning.mockResolvedValue(undefined);
		Object.assign(mocks.sweep, { jobId: 'job-1', left: 3 });
		await draw(true);

		press('faces.sweep').click();
		await settle();

		expect(mocks.stopScanning).toHaveBeenCalledWith('job-1');
	});

	it('says so when the scan could not be canceled', async () => {
		mocks.stopScanning.mockRejectedValue(new Error('down'));
		Object.assign(mocks.sweep, { jobId: 'job-1', left: 3 });
		await draw(true);

		press('faces.sweep').click();
		await settle();

		expect(mocks.said).toContain("Sift couldn't cancel the scan");
	});
});

describe('what the pane says about the faces it has', () => {
	it('says how many files a previous model measured, and faces without pictures', async () => {
		await draw(true, { measured_by_another_model: 7, references_without_pictures: 2 });

		expect(host.textContent).toContain('the GPU. 7 files still have faces');
		expect(host.textContent).toContain(
			"Facial fingerprints only work with the model that created them. If you leave this off, the file doesn't include any pictures of faces."
		);
	});

	it('says recognition is paused on a device it cannot use', async () => {
		await draw(true, { device_problem: 'That GPU is not supported.' });

		expect(host.textContent).toContain(
			"Facial recognition is paused because Sift can't use the device you chose"
		);
	});

	it('says the settings could not be loaded when the read fails', async () => {
		mocks.fetchSettings.mockRejectedValue(new Error('down'));
		mocks.faceSettings.mockResolvedValue(feature());
		drawn.push(mount(Faces, { target: host }) as Record<string, unknown>);
		await vi.waitFor(() =>
			expect(host.textContent).toContain("Sift couldn't load these settings.")
		);
	});
});

describe('deleting face data', () => {
	it('asks first, then starts the deletion and follows it', async () => {
		mocks.forgetFaces.mockResolvedValue('job-9');
		await draw(true);

		press('faces.forget').click();
		await settle();
		const confirm = [
			...document.querySelectorAll<HTMLButtonElement>('[role="alertdialog"] button')
		].find((one) => wordsOn(one) === 'Delete face data');
		expect(mocks.forgetFaces).not.toHaveBeenCalled();
		confirm?.click();
		await settle();

		expect(mocks.forgetFaces).toHaveBeenCalledTimes(1);
		expect(mocks.removal.follow).toHaveBeenCalledWith('job-9');
	});

	it('says the deletion could not start when it is refused', async () => {
		mocks.forgetFaces.mockRejectedValue(new Error('down'));
		await draw(true);

		press('faces.forget').click();
		await settle();
		[...document.querySelectorAll<HTMLButtonElement>('[role="alertdialog"] button')]
			.find((one) => wordsOn(one) === 'Delete face data')
			?.click();
		await settle();

		expect(mocks.removal.couldNotStart).toHaveBeenCalledTimes(1);
	});
});

it('draws the settings again once a re-read succeeds after one that failed', async () => {
	await draw(true);
	mocks.fetchSettings.mockRejectedValueOnce(new Error('down'));
	settingChanges.changed();
	await vi.waitFor(() => {
		flushSync();
		expect(host.textContent).toContain("Sift couldn't load these settings.");
	});
	settingChanges.changed();
	await vi.waitFor(() => {
		flushSync();
		expect(host.textContent).not.toContain("Sift couldn't load these settings.");
	});
	expect(host.querySelector('[id="faces.more"]')).not.toBeNull();
});
