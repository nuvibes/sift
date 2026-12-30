/* What a change on the Tasks pane sends, and a link to a setting its task's answer hides. */

import { record } from '$lib/jobs/testing-records';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';

import type { TaskView, TasksView } from '$lib/jobs/tasks.svelte';
import type { SettingEntry } from '$lib/settings-ui/settings';

const mocks = vi.hoisted(() => ({
	get: vi.fn(),
	fetchSettings: vi.fn(),
	saveSettings: vi.fn(),
	show: vi.fn()
}));

vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get: mocks.get, post: vi.fn() }
}));
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: mocks.show } }));
/* The import stages' counts and folders are proved beside `Importing`; here they never answer. */
vi.mock('$lib/library/importing', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/library/importing')>()),
	fetchBuildSheet: () => new Promise(() => {}),
	fetchFolderAnswers: () => new Promise(() => {})
}));
vi.mock('$lib/settings-ui/settings', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/settings-ui/settings')>()),
	fetchSettings: mocks.fetchSettings,
	saveSettings: mocks.saveSettings
}));

import DrilldownPage from './DrilldownPage.svelte';
import ScheduledTasks from './ScheduledTasks.svelte';
import { drilldown } from './drilldown.svelte';
import { hiddenWhile, revealSetting } from './settings-anchor.svelte';

const AWAKE = 'tasks.keep_awake';
const DRAWN = 'tidy.empty_folders';
const HIDDEN = 'tidy.at';
const LOOSE = 'tasks.something_else';

function entry(key: string, label: string, value: unknown = false): SettingEntry {
	return { key, label, value, default: value };
}

const TIDY: TaskView = {
	id: 'tidy',
	title: 'Tidy up',
	explain: 'Clears what is left over.',
	when_help: '',
	unit: 'run',
	units: 'runs',
	when: 'press',
	when_key: 'tasks.tidy.when',
	whens: [
		{ value: 'work', label: 'Each day' },
		{ value: 'press', label: 'Only when you press' }
	],
	on: true,
	cadence: 'Only when you press',
	setting_keys: [DRAWN, HIDDEN],
	drawn_keys: [DRAWN],
	set_in: '',
	last: null,
	next_run: null,
	rows: [],
	record: record(),
	press: 'Run now',
	reads: [],
	off: null,
	parts: [],
	locations: false,
	dry: false,
	dry_run: null,
	dry_running: false
};

const VIEW: TasksView = {
	folders: [],
	quiet_hours: { starts: '23:00', ends: '07:00', open: false, opens_at: 0, closes_at: null },
	keep_awake: false,
	awake_now: false,
	tasks: [TIDY]
};

let host: HTMLElement;
const drawn: Record<string, unknown>[] = [];

beforeEach(async () => {
	Element.prototype.scrollIntoView = vi.fn();
	mocks.get.mockResolvedValue(VIEW);
	mocks.saveSettings.mockResolvedValue(undefined);
	mocks.fetchSettings.mockResolvedValue([
		{
			name: 'Scheduled tasks',
			settings: [
				entry(AWAKE, 'Keep the computer awake'),
				entry(DRAWN, 'Delete empty folders'),
				entry(HIDDEN, 'Time of day', '03:00'),
				entry(LOOSE, 'Something else')
			]
		}
	]);
	host = document.createElement('div');
	host.className = 'section-body';
	document.body.append(host);
	drawn.push(mount(ScheduledTasks, { target: host }));
	drawn.push(mount(DrilldownPage, { target: host, props: { behind: 'Tasks' } }));
	await settle();
	await vi.waitFor(() => {
		flushSync();
		expect(row(LOOSE)).not.toBeNull();
	});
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

const row = (key: string) => host.querySelector<HTMLElement>(`[id="${key}"]`);
const control = (key: string) =>
	host.querySelector<HTMLButtonElement>(`[id="${key}-control"][role="switch"]`);

async function flip(key: string): Promise<void> {
	expect(control(key)?.getAttribute('aria-checked')).toBe('false');
	control(key)?.click();
	await settle();
}

it.each([
	["a task's own setting under its row", DRAWN],
	['a setting no task claims', LOOSE]
])('saves %s when it is changed', async (_what, key) => {
	await flip(key);
	expect(mocks.saveSettings).toHaveBeenCalledExactlyOnceWith({ [key]: true });
	expect(control(key)?.getAttribute('aria-checked')).toBe('true');
});

it('saves whether the computer stays awake, from the page behind quiet hours', async () => {
	expect(control(AWAKE)).toBeNull();
	row('tasks.quiet-hours')?.querySelector('button')?.click();
	await settle();
	await flip(AWAKE);
	expect(mocks.saveSettings).toHaveBeenCalledExactlyOnceWith({ [AWAKE]: true });
});

it("answers a link to a setting the task's answer hides by ringing that answer", async () => {
	expect(row(HIDDEN)).toBeNull();
	await expect(revealSetting(HIDDEN)).resolves.toBe(true);

	expect(mocks.show).toHaveBeenCalledExactlyOnceWith(
		hiddenWhile('Time of day', 'Tidy up', 'Only when you press')
	);
	await vi.waitFor(() => expect(row('tasks.tidy.when')?.dataset.siftFound).toBe(''));
});
