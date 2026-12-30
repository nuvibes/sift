/* The Smart Search pane when something is refused, what its three questions do once answered, and
 * the press that waits beside a switch-over on hold. */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import { ApiError } from '$lib/api/client';
import type { SemanticStatus, SemanticSwitch } from '$lib/search/semantic.svelte';
import { asTheFeed, jobChanges } from '$lib/library/changes.svelte';
import { noServerAt, pressWithMouse } from '../../test-setup';

// How the task stands is read with its When, and is no part of these tests.
noServerAt('/api/jobs');
import { drilldown } from './drilldown.svelte';
import DrilldownPage from './DrilldownPage.svelte';
import Semantic from './Semantic.svelte';
import { COPY, HELD_BACK_ONE, HELD_BACK_PAGE } from './Semantic.search';
import { revealSetting } from './settings-anchor.svelte';
import type { SettingEntry } from './settings';

const mocks = vi.hoisted(() => ({
	fetchSettings: vi.fn(),
	saveSettings: vi.fn(),
	status: vi.fn(),
	fetchModels: vi.fn(),
	removeIndex: vi.fn(),
	start: vi.fn(),
	now: vi.fn(),
	stop: vi.fn(),
	show: vi.fn(),
	refreshOffer: vi.fn(),
	models: { follow: vi.fn(), couldNotStart: vi.fn() },
	removal: { follow: vi.fn(), couldNotStart: vi.fn() }
}));

vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: mocks.show } }));
vi.mock('$lib/settings-ui/settings', async (original) => ({
	...(await original<typeof import('$lib/settings-ui/settings')>()),
	fetchSettings: mocks.fetchSettings,
	saveSettings: mocks.saveSettings
}));
vi.mock('$lib/search/semantic.svelte', async (original) => ({
	...(await original<typeof import('$lib/search/semantic.svelte')>()),
	semanticStatus: mocks.status,
	fetchSemanticModels: mocks.fetchModels,
	removeSemanticIndex: mocks.removeIndex,
	startSemanticSwitch: mocks.start,
	switchSemanticNow: mocks.now,
	stopSemanticSwitch: mocks.stop
}));
/* The runs each have their own test file: here, what the pane hands them. */
vi.mock('$lib/jobs/semantic-runs.svelte', () => ({
	availability: { refresh: mocks.refreshOffer },
	modelFetch: {
		running: false,
		outcome: null,
		resume: async () => {},
		follow: mocks.models.follow,
		couldNotStart: mocks.models.couldNotStart
	},
	describing: {
		status: null,
		running: false,
		stopped: false,
		outcome: null,
		attach: async () => {},
		detach: () => {}
	}
}));
vi.mock('$lib/jobs/watch-removal.svelte', () => ({
	indexRemoval: {
		running: false,
		resume: async () => {},
		follow: mocks.removal.follow,
		couldNotStart: mocks.removal.couldNotStart
	}
}));
vi.mock('$lib/jobs/tasks.svelte', () => ({
	taskList: { row: () => undefined, pressing: {}, failed: false, ensure: async () => {} },
	pressTask: vi.fn()
}));
vi.mock('./runs-on.svelte', () => ({
	runsOn: { byFeature: {}, readOnceKnown: () => {}, read: async () => {} }
}));

const ENABLED = 'semantic.enabled';
const DEVICE = 'semantic.device';

const entries = (on: boolean): SettingEntry[] => [
	{ key: ENABLED, value: on, default: false, label: 'Smart Search' },
	{
		key: DEVICE,
		value: 'cpu',
		default: 'cpu',
		label: 'What to run them on',
		choices: ['cpu', 'cuda'],
		choice_labels: ['Processor', 'Graphics card']
	}
];

const status = (over: Partial<SemanticStatus> = {}): SemanticStatus => ({
	supported: true,
	enabled: true,
	ready: true,
	family: 'base',
	device: 'cpu',
	indexed_frames: 40,
	described_files: 40,
	counted: true,
	device_checking: false,
	waiting_files: 0,
	unread_files: 0,
	running_jobs: 0,
	described_by_another_model: 0,
	problem: null,
	why: null,
	installed: [],
	switch: null,
	...over
});

const going = (over: Partial<SemanticSwitch> = {}): SemanticSwitch => ({
	reading: 'compact',
	target: 'standard',
	under_way: true,
	found_first_now: 83.6,
	found_first_after: 91.4,
	described: 300,
	waiting: 900,
	download_bytes: 0,
	disk_bytes: 0,
	seconds_low: null,
	seconds_high: null,
	running_jobs: 1,
	clearing: 0,
	held_back: 0,
	untried: 0,
	gone: 0,
	unreadable: 0,
	held_back_file: null,
	held_back_unseen: false,
	on_hold: false,
	...over
});

let host: HTMLElement;
let drawn: Record<string, unknown>[] = [];

async function settle() {
	for (let round = 0; round < 10; round += 1) await tick();
	flushSync();
}

async function draw(state = status(), on = true) {
	mocks.fetchSettings.mockResolvedValue([{ name: 'Smart Search', settings: entries(on) }]);
	mocks.status.mockResolvedValue(state);
	host = document.createElement('div');
	host.className = 'section-body';
	document.body.append(host);
	drawn = [
		mount(Semantic, { target: host }),
		mount(DrilldownPage, { target: host, props: { behind: 'Smart Search' } })
	];
	await settle();
}

const row = (id: string) => document.getElementById(id);
const said = (button: Element) => {
	const copy = button.cloneNode(true) as Element;
	for (const icon of copy.querySelectorAll('[aria-hidden="true"]')) icon.remove();
	return copy.textContent?.trim();
};

async function press(words: string, within: ParentNode | null = host) {
	const button = [...(within?.querySelectorAll('button') ?? [])].find((one) => said(one) === words);
	if (!button) throw new Error(`no button ${words}`);
	button.click();
	await settle();
}

async function confirm(words: string) {
	const button = document.querySelector<HTMLButtonElement>('[role="alertdialog"] .confirm');
	expect(button && said(button)).toBe(words);
	button?.click();
	await settle();
}

beforeEach(() => {
	mocks.saveSettings.mockResolvedValue(undefined);
	mocks.fetchModels.mockResolvedValue({ job_id: 'models' });
	mocks.removeIndex.mockResolvedValue({ job_id: 'removal' });
	for (const pressed of [mocks.start, mocks.now, mocks.stop]) {
		pressed.mockResolvedValue({ job_id: 'walk' });
	}
	Element.prototype.scrollIntoView = vi.fn();
	for (const name of ['setPointerCapture', 'releasePointerCapture', 'hasPointerCapture'] as const) {
		if (!(name in Element.prototype)) {
			Object.defineProperty(Element.prototype, name, { value: () => false, writable: true });
		}
	}
});

afterEach(() => {
	for (const one of drawn) unmount(one);
	drawn = [];
	drilldown.close();
	vi.resetAllMocks();
	document.body.innerHTML = '';
});

describe('the settings', () => {
	it("say they couldn't be loaded, and draw no switch", async () => {
		mocks.fetchSettings.mockRejectedValue(new Error('down'));
		host = document.createElement('div');
		document.body.append(host);
		drawn = [mount(Semantic, { target: host })];
		await settle();

		expect(host.textContent).toContain(
			"These settings couldn't be loaded. Reload the page to try again."
		);
		expect(host.querySelector('[role="switch"]')).toBeNull();
	});

	it('put the switch back when turning it off is refused, in the words of the server', async () => {
		mocks.saveSettings.mockRejectedValue(new ApiError(409, 'Conflict', 'A run is under way.'));
		await draw();
		const toggle = host.querySelector<HTMLElement>('[role="switch"]')!;

		toggle.click();
		await settle();

		expect(mocks.saveSettings).toHaveBeenCalledExactlyOnceWith({ [ENABLED]: false });
		expect(mocks.show).toHaveBeenCalledExactlyOnceWith('A run is under way.', {
			tone: 'error',
			failure: expect.anything()
		});
		expect(toggle.getAttribute('aria-checked')).toBe('true');
	});

	it('save the device chosen on the page behind More settings', async () => {
		await draw();
		await press(COPY.more.action, row('semantic.more'));

		pressWithMouse(row(`${DEVICE}-control`));
		await settle();
		pressWithMouse(
			[...document.querySelectorAll('.ui-select-item')].find((one) =>
				one.textContent?.includes('Graphics card')
			)
		);
		await settle();

		expect(mocks.saveSettings).toHaveBeenCalledExactlyOnceWith({ [DEVICE]: 'cuda' });
		expect(row(`${DEVICE}-control`)?.textContent).toContain('Graphics card');
	});
});

it("says why the download of the models couldn't start", async () => {
	mocks.fetchModels.mockRejectedValue(new Error('down'));
	await draw(status({ ready: false, why: 'no_models' }));

	await press(COPY.models.download);

	expect(mocks.models.couldNotStart).toHaveBeenCalledExactlyOnceWith(COPY.models.couldNotStart);
	expect(mocks.models.follow).not.toHaveBeenCalled();
});

describe('deleting the index', () => {
	it('starts only once confirmed, and is then followed', async () => {
		await draw();

		await press(COPY.forget.action);
		expect(mocks.removeIndex).not.toHaveBeenCalled();
		await confirm('Delete index');

		expect(mocks.removeIndex).toHaveBeenCalledOnce();
		expect(mocks.removal.follow).toHaveBeenCalledExactlyOnceWith('removal');
	});

	it("is said to have failed when it couldn't start", async () => {
		mocks.removeIndex.mockRejectedValue(new Error('down'));
		await draw();

		await press(COPY.forget.action);
		await confirm('Delete index');

		expect(mocks.removal.couldNotStart).toHaveBeenCalledOnce();
		expect(mocks.removal.follow).not.toHaveBeenCalled();
	});
});

describe('moving to the new models', () => {
	it('switches now once confirmed, and draws where the library then stands', async () => {
		await draw(status({ switch: going() }));

		await press(COPY.switchOver.now);
		mocks.status.mockResolvedValue(
			status({ switch: going({ reading: 'standard', under_way: false, clearing: 2 }) })
		);
		await confirm(COPY.switchOver.now);

		expect(mocks.now).toHaveBeenCalledOnce();
		expect(row('semantic.switch')).toBeNull();
		expect(host.textContent).toContain('Deleting the old descriptions: 2 files left.');
	});

	it('follows the tasks while it goes', async () => {
		await draw(status({ switch: going() }));
		expect(row('semantic.switch')?.textContent).toContain('300 of 1,200');

		mocks.status.mockResolvedValue(status({ switch: going({ described: 600, waiting: 600 }) }));
		asTheFeed(() => jobChanges.changed());
		await settle();
		expect(row('semantic.switch')?.textContent).toContain('600 of 1,200');
	});

	it('is not read again for a task while no move is under way', async () => {
		await draw(status({ switch: going({ under_way: false }) }));
		const asked = mocks.status.mock.calls.length;

		asTheFeed(() => jobChanges.changed());
		await settle();
		expect(mocks.status.mock.calls.length).toBe(asked);
	});

	it('stops once confirmed, and offers to begin again', async () => {
		await draw(status({ switch: going() }));

		await press(COPY.switchOver.stop);
		mocks.status.mockResolvedValue(status({ switch: going({ under_way: false }) }));
		await confirm(COPY.switchOver.stop);

		expect(mocks.stop).toHaveBeenCalledOnce();
		expect(row('semantic.switch')?.textContent).toContain(COPY.switchOver.start);
		expect(row('semantic.switch')?.textContent).not.toContain(COPY.switchOver.stop);
	});

	it.each([
		['the reason the server gave', new ApiError(409, 'Conflict', 'Nothing to switch.')],
		['a sentence of its own where the server gave none', new Error('down')]
	])('says %s when it cannot begin', async (_what, error) => {
		mocks.start.mockRejectedValue(error);
		await draw(status({ switch: going({ under_way: false }) }));

		await press(COPY.switchOver.start);

		expect(mocks.show).toHaveBeenCalledExactlyOnceWith(
			error instanceof ApiError ? 'Nothing to switch.' : COPY.switchOver.couldNotStart,
			{ tone: 'error', failure: expect.anything() }
		);
	});

	it('offers Switch now beside Describe again while it is on hold, and asks first', async () => {
		await draw(status({ switch: going({ on_hold: true, running_jobs: 0 }) }));

		pressWithMouse(host.querySelector(`[aria-label="${COPY.switchOver.more}"]`));
		await settle();
		const items = [...document.querySelectorAll<HTMLElement>('[role="menuitem"]')];
		expect(items.map(said)).toEqual([COPY.switchOver.now]);
		pressWithMouse(items[0]);
		await settle();

		expect(mocks.now).not.toHaveBeenCalled();
		await confirm(COPY.switchOver.now);
		expect(mocks.now).toHaveBeenCalledOnce();
	});

	it('calls the one file that holds it back a file where the file has no name', async () => {
		await draw(
			status({
				switch: going({
					waiting: 0,
					running_jobs: 0,
					held_back: 1,
					held_back_file: { id: 'a1', name: null }
				})
			})
		);

		const words = row('semantic.switch')?.textContent?.replace(/\s+/g, ' ');
		expect(words).toContain(`${HELD_BACK_PAGE.aFile} ${HELD_BACK_ONE}`);
		expect(row('semantic.switch')?.querySelector('a')).toBeNull();
	});
});

describe('a link to a row that is not drawn', () => {
	it.each([
		['semantic.switch', 'This library already uses the newest models.'],
		['semantic.download', 'Sift already downloaded the Smart Search models.']
	])('to %s says why there is nothing to do', async (key, sentence) => {
		await draw();

		await expect(revealSetting(key)).resolves.toBe(true);

		expect(mocks.show).toHaveBeenCalledExactlyOnceWith(sentence);
		expect(row('semantic.status')?.dataset.siftFound).toBe('');
	});
});
