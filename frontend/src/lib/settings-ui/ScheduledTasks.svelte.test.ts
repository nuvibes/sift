/* The Tasks pane: quiet hours as one row at the top, Import tasks, every other task folded under
 * them, Activity under that, and every setting filed here drawn. */

import { record } from '$lib/jobs/testing-records';
import { afterEach, beforeAll, beforeEach, expect, it, vi } from 'vitest';

import type { SettingEntry, SettingSection } from '$lib/settings-ui/settings';
import type { TaskView, TasksView } from '$lib/jobs/tasks.svelte';

/* Svelte itself is imported AFTER each test resets the module registry, beside the component:
   the store is the app's one copy, so every test needs a fresh one, and a component compiled
   against one copy of the runtime cannot be mounted by another (`effect_orphan`). */
let svelte: typeof import('svelte');

const mocks = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), fetchSettings: vi.fn() }));

vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get: mocks.get, post: mocks.post }
}));

/* Import tasks' counts and folders are proved beside `Importing`; here they answer nothing. */
vi.mock('$lib/library/importing', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/library/importing')>()),
	fetchBuildSheet: vi.fn(() => new Promise(() => {})),
	fetchFolderAnswers: vi.fn(() => new Promise(() => {}))
}));

vi.mock('$lib/settings-ui/settings', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/settings-ui/settings')>()),
	fetchSettings: mocks.fetchSettings,
	saveSettings: vi.fn()
}));

const NOW = 1_700_000_000;

function task(id: string, over: Partial<TaskView> = {}): TaskView {
	return {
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
		when: 'work',
		when_key: `tasks.${id}.when`,
		whens: [
			{ value: 'work', label: 'As soon as there is work' },
			{ value: 'quiet', label: 'During quiet hours' },
			{ value: 'press', label: 'Only when you click Run now' }
		],
		on: true,
		cadence: 'As soon as there is work',
		setting_keys: [],
		drawn_keys: [],
		set_in: '',
		last: null,
		next_run: null,
		rows: [],
		record: record(),
		press: 'Run now',
		types: [],
		reads: [],
		off: null,
		...over
	};
}

function tasks(...rows: TaskView[]): TasksView {
	return {
		folders: [],
		quiet_hours: {
			starts: '23:00',
			ends: '07:00',
			open: true,
			opens_at: NOW,
			closes_at: NOW + 3600
		},
		keep_awake: true,
		awake_now: true,
		tasks: rows
	};
}

function entry(key: string, over: Partial<SettingEntry> = {}): SettingEntry {
	return { key, value: true, default: true, label: `Label of ${key}`, ...over };
}

/* The first import of the component compiles its whole graph, which can cost more than one
   test's time limit. */
beforeAll(async () => {
	await import('./ScheduledTasks.svelte');
}, 60_000);

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

beforeEach(async () => {
	vi.resetModules();
	svelte = await import('svelte');
	vi.clearAllMocks();
	vi.setSystemTime(NOW * 1000);
	host = document.createElement('div');
	document.body.append(host);
});

afterEach(() => {
	if (drawn) svelte.unmount(drawn);
	drawn = null;
	host?.remove();
	vi.useRealTimers();
});

async function draw(
	answer: TasksView,
	sections: SettingSection[],
	props: Record<string, unknown> = {}
): Promise<void> {
	mocks.get.mockResolvedValue(answer);
	mocks.fetchSettings.mockResolvedValue(sections);
	const { default: ScheduledTasks } = await import('./ScheduledTasks.svelte');
	drawn = svelte.mount(ScheduledTasks, { target: host, props }) as Record<string, unknown>;
	svelte.flushSync();
	await svelte.tick();
	await svelte.tick();
	await svelte.tick();
	svelte.flushSync();
}

const SECTION = 'Scheduled tasks';

const QUIET = [
	entry('tasks.quiet_from', { value: '23:00', default: '23:00' }),
	entry('tasks.quiet_until', { value: '07:00', default: '07:00' }),
	entry('tasks.keep_awake')
];

it('draws the table it is handed, then quiet hours as one row saying the range', async () => {
	const activity = svelte.createRawSnippet(() => ({
		render: () => '<div data-probe="table">the table</div>'
	}));
	await draw(tasks(task('scan')), [{ name: SECTION, settings: QUIET }], { activity });

	const quiet = host.querySelector<HTMLElement>('[id="tasks.quiet-hours"]');
	const table = host.querySelector('[data-probe="table"]');
	// The words every "During quiet hours" on a task row carries after it.
	expect(quiet?.textContent).toContain('11 PM to 7 AM');
	expect(quiet!.compareDocumentPosition(table!) & Node.DOCUMENT_POSITION_PRECEDING).toBeTruthy();
	expect(quiet?.textContent).toContain('Quiet hours are on now');
	expect(quiet?.textContent).toContain(
		'Sift is keeping the computer running it awake for tasks during quiet hours'
	);
	// The two times are the row's page, not rows on the pane.
	expect(host.querySelector('[id="tasks.quiet_from"]')).toBeNull();
});

it("opens the two times and the keep-awake switch on the row's page, for a link to either", async () => {
	/* A link naming `tasks.quiet_from` (a search result, an old bookmark, the budget page on
	   Importing) has to land: the row's page claims both times, so the hunt opens it first. */
	await draw(tasks(task('scan')), [{ name: SECTION, settings: QUIET }]);
	const { drilldown } = await import('./drilldown.svelte');
	const { default: DrilldownPage } = await import('./DrilldownPage.svelte');
	svelte.mount(DrilldownPage, { target: host, props: { behind: 'Tasks' } });

	expect(drilldown.reveal('tasks.quiet_from')).toBe(true);
	svelte.flushSync();
	await svelte.tick();
	svelte.flushSync();
	for (const key of ['tasks.quiet_from', 'tasks.quiet_until', 'tasks.keep_awake']) {
		expect(host.querySelector(`[id="${key}"]`), key).not.toBeNull();
	}
	drilldown.close();
});

it('leaves the settings of a task another pane schedules to that pane', async () => {
	await draw(
		tasks(
			task('backup', {
				setting_keys: ['backup.every_days', 'backup.at'],
				drawn_keys: ['backup.every_days', 'backup.at']
			})
		),
		[
			{
				name: SECTION,
				settings: [
					entry('backup.every_days', { value: 1, default: 1 }),
					entry('backup.at', { value: '03:00', default: '03:00' }),
					entry('tasks.backup.when', { value: 'work', default: 'press' })
				]
			}
		]
	);

	expect(host.querySelector('[id="backup.every_days"]')).toBeNull();
	expect(host.querySelector('[id="backup.at"]')).toBeNull();
	// Claimed by the task all the same: neither falls through to "Other settings".
	expect(host.textContent).not.toContain('Other settings');
});

it('still draws a setting filed here that no task claims', async () => {
	/* Registered, stored, acted on, and on no screen anybody can open, unless this draws it. */
	await draw(tasks(task('scan')), [
		{ name: SECTION, settings: [entry('tasks.something_new', { label: 'Something new' })] }
	]);

	expect(host.textContent).toContain('Other settings');
	expect(host.querySelector('[id="tasks.something_new"]')).not.toBeNull();
});

it('says it could not read the tasks rather than that nothing runs', async () => {
	mocks.fetchSettings.mockResolvedValue([]);
	mocks.get.mockRejectedValue(new Error('unreachable'));
	const { default: ScheduledTasks } = await import('./ScheduledTasks.svelte');
	drawn = svelte.mount(ScheduledTasks, { target: host }) as Record<string, unknown>;
	svelte.flushSync();
	await vi.waitFor(() => expect(host.textContent).toContain("Sift couldn't load the tasks"));
});

it("never draws a task's When as a plain row, for upkeep the list leaves out", async () => {
	/* The server leaves the prunes and the update check out of the list and keeps their Whens
	   filed here. */
	await draw(tasks(task('scan')), [
		{
			name: SECTION,
			settings: [
				entry('tasks.update-check.when', { value: 'work', default: 'work' }),
				entry('tasks.quarantine-prune.when', { value: 'quiet', default: 'quiet' })
			]
		}
	]);

	expect(host.querySelector('[id="tasks.update-check.when"]')).toBeNull();
	expect(host.querySelector('[id="tasks.quarantine-prune.when"]')).toBeNull();
	expect(host.textContent).not.toContain('Other settings');
});

it('draws nothing under Other settings until the list of tasks has come back', async () => {
	mocks.fetchSettings.mockResolvedValue([
		{ name: SECTION, settings: [entry('backup.every_days', { value: 1, default: 1 })] }
	]);
	mocks.get.mockReturnValue(new Promise(() => {}));
	const { default: ScheduledTasks } = await import('./ScheduledTasks.svelte');
	drawn = svelte.mount(ScheduledTasks, { target: host }) as Record<string, unknown>;
	await vi.waitFor(() => expect(mocks.fetchSettings).toHaveBeenCalled());
	await svelte.tick();
	svelte.flushSync();

	// The backup task claims it once the list is here; until then it is nobody's to draw.
	expect(host.querySelector('[id="backup.every_days"]')).toBeNull();
	expect(host.textContent).not.toContain('Other settings');
});

it('says the start of quiet hours once, in the range, while they are not on', async () => {
	const closed = tasks(task('scan'));
	closed.quiet_hours = { ...closed.quiet_hours, open: false, opens_at: NOW + 7200 };
	closed.awake_now = false;
	await draw(closed, [{ name: SECTION, settings: QUIET }]);

	const quiet = host.querySelector<HTMLElement>('[id="tasks.quiet-hours"]');
	const said = quiet?.textContent ?? '';
	expect(said).toContain('11 PM to 7 AM');
	expect(said.split('11 PM').length - 1, 'the start said twice').toBe(1);
	expect(said, 'a foot under the range while quiet hours are off').not.toMatch(
		/Quiet hours (start|are on)/
	);
});

it('says when open quiet hours end in the same shape as the range', async () => {
	await draw(tasks(task('scan')), [{ name: SECTION, settings: QUIET }]);
	const quiet = host.querySelector<HTMLElement>('[id="tasks.quiet-hours"]');
	expect(quiet?.textContent).toContain('Quiet hours are on now, until 7 AM.');
});
