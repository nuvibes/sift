/* One task's row, and the store both of its doors read. */

import { held, range, record } from '$lib/jobs/testing-records';
import { afterEach, beforeAll, beforeEach, expect, it, vi } from 'vitest';
import { applyStyles, removeStyles } from '$lib/design/testing-styles';
import labelledRowSource from '$lib/components/common/LabelledRow.svelte?raw';
import taskWhenSource from './TaskWhen.svelte?raw';
import contextMenuGroupSource from '$lib/components/common/ContextMenuGroup.svelte?raw';
import { wordsOf } from '$lib/components/common/toast-pieces';

import type { TaskView, TasksView } from '$lib/jobs/tasks.svelte';

/* Svelte itself is imported AFTER each test resets the module registry, beside the component:
   the store is the app's one copy, so every test needs a fresh one, and a component compiled
   against one copy of the runtime cannot be mounted by another (`effect_orphan`). */
let svelte: typeof import('svelte');

const mocks = vi.hoisted(() => ({
	get: vi.fn(),
	post: vi.fn(),
	saveSettings: vi.fn(),
	show: vi.fn()
}));

vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get: mocks.get, post: mocks.post }
}));

vi.mock('$lib/settings-ui/settings', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/settings-ui/settings')>()),
	saveSettings: mocks.saveSettings
}));

vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: mocks.show } }));

const NOW = 1_700_000_000;
const QUEUED = { queued: 1200, coming: 0, on_request: 0 };

function task(over: Partial<TaskView> = {}): TaskView {
	return {
		id: 'faces',
		title: 'Recognize faces',
		explain: 'Finds faces in your files.',
		when_help: '',
		unit: 'file',
		units: 'files',
		when: 'quiet',
		when_key: 'tasks.faces.when',
		whens: [
			{ value: 'work', label: 'As soon as there is work' },
			{ value: 'quiet', label: 'During quiet hours' },
			{ value: 'press', label: 'Only when you press Run now' }
		],
		on: true,
		cadence: 'During quiet hours',
		setting_keys: [],
		drawn_keys: [],
		set_in: 'faces',
		last: null,
		next_run: null,
		rows: [],
		record: record(),
		press: 'Run now',
		types: [],
		reads: [],
		off: null,
		parts: [],
		locations: false,
		dry: false,
		dry_run: null,
		dry_running: false,
		// What one waiting row is, as the route says it (`ScheduledTask.unit`).
		...({ unit: 'file', units: 'files' } as object),
		...over
	};
}

function list(...tasks: TaskView[]): TasksView {
	return {
		quiet_hours: {
			starts: '23:00',
			ends: '07:00',
			open: false,
			opens_at: NOW + 3600,
			closes_at: null
		},
		keep_awake: true,
		awake_now: false,
		tasks,
		folders: [{ key: 'root-a', label: 'Holidays', path: 'D:/Holidays' }]
	};
}

/* The press's trailing half opens its menu the way a pointer does: the library opens on
   pointerdown, not on click. */
async function openMenu(): Promise<void> {
	const buttons = host.querySelectorAll<HTMLButtonElement>('.press button');
	const door = buttons[buttons.length - 1];
	await vi.waitFor(() => expect(door.disabled).toBe(false));
	door.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, button: 0 }));
	svelte.flushSync();
	await vi.waitFor(() => expect(document.querySelector('[role="menu"]')).not.toBeNull());
}

/* A row of the open menu by its words, the glyph's ligature left out. */
function item(named: string): HTMLElement {
	const found = [
		...document.querySelectorAll<HTMLElement>('[role="menuitem"], [role="menuitemcheckbox"]')
	].find(
		(one) =>
			(one.textContent ?? '')
				.replace(/[\uE000-\uF8FF]|check_box\w*|schedule|play_arrow|checklist/g, '')
				.trim() === named
	);
	if (!found) throw new Error(`no menu row "${named}"`);
	return found;
}

async function choose(named: string): Promise<void> {
	await openMenu();
	item(named).click();
	svelte.flushSync();
}

/* The first import of the component compiles its whole graph, which can cost more than one
   test's time limit. */
beforeAll(async () => {
	await import('./TaskWhen.svelte');
}, 60_000);

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

beforeEach(async () => {
	vi.resetModules();
	svelte = await import('svelte');
	vi.clearAllMocks();
	vi.setSystemTime(NOW * 1000);
	mocks.saveSettings.mockResolvedValue(undefined);
	mocks.post.mockResolvedValue({ job_ids: ['j-1'], starts_at: null });
	host = document.createElement('div');
	document.body.append(host);
});

afterEach(() => {
	if (drawn) svelte.unmount(drawn);
	drawn = null;
	host?.remove();
	vi.useRealTimers();
});

/* A fresh store per test: the store is the app's one copy, so a module kept between tests would
   hand the next one the last one's list. */
async function draw(
	answer: TasksView,
	props: { task: string } & Record<string, unknown> = { task: 'faces' }
) {
	mocks.get.mockResolvedValue(answer);
	const { default: TaskWhen } = await import('./TaskWhen.svelte');
	drawn = svelte.mount(TaskWhen, { target: host, props }) as Record<string, unknown>;
	svelte.flushSync();
	await svelte.tick();
	await svelte.tick();
	svelte.flushSync();
}

it('carries the When key as its address, before the list has even come back', async () => {
	/* Activity's "Run in Tasks", a search result and Performance's pointer all ring this id, and
	   a deep link must not race the request, so it is on the row from the first frame. */
	mocks.get.mockReturnValue(new Promise(() => {}));
	const { default: TaskWhen } = await import('./TaskWhen.svelte');
	drawn = svelte.mount(TaskWhen, { target: host, props: { task: 'faces' } }) as Record<
		string,
		unknown
	>;
	svelte.flushSync();

	expect(host.querySelector('[id="tasks.faces.when"]')).not.toBeNull();
});

it('says a failed last run failed, rather than that it ran', async () => {
	await draw(
		list(
			task({
				last: {
					ended_at: NOW - 7200,
					outcome: 'failed',
					seconds: 30,
					said: 'No disk',
					report: null
				}
			})
		)
	);

	const facts = host.querySelector('.facts')?.textContent ?? '';
	expect(facts).toContain('Last run failed 2 hours ago');
	expect(host.querySelector('.facts .failed')).not.toBeNull();
});

it('says work held for quiet hours waits for them, and when the next run is', async () => {
	await draw(
		list(task({ record: { ...held('quiet_hours'), left: QUEUED }, next_run: NOW + 3600 }))
	);

	const facts = host.querySelector('.facts')?.textContent ?? '';
	expect(facts).toContain('Waiting for quiet hours');
	expect(facts).toContain('1,200 files queued');
	expect(facts).toContain('Next in an hour');
});

it('says work that is not held is only queued', async () => {
	await draw(list(task({ record: record({ state: 'due', left: QUEUED }) })));

	const facts = host.querySelector('.facts')?.textContent ?? '';
	expect(facts).toContain('1,200 files queued');
	expect(facts).not.toContain('quiet hours to');
});

/* Never "1 queued": a number with nothing it counts. */
it('says what a queued count counts, one run', async () => {
	await draw(
		list(task({ record: record({ state: 'working', waiting: 1 }), unit: 'run', units: 'runs' }))
	);
	expect(host.querySelector('.facts')?.textContent).toContain('1 run queued');
});

it('says what a queued count counts, several files', async () => {
	await draw(list(task({ record: record({ state: 'due', left: { queued: 3 } }), when: 'work' })));
	expect(host.querySelector('.facts')?.textContent).toContain('3 files queued');
});

it("takes the owning pane's label, and the task's own words where none is given", async () => {
	await draw(list(task()), { task: 'faces', label: 'When to run', help: '' });
	expect(host.textContent).toContain('When to run');
	expect(host.textContent).not.toContain('Finds faces in your files.');
});

const TWO_HELPS = {
	explain: 'Finds faces. Stop is in Settings > Faces.',
	when_help: 'Finds faces.'
};

it("says the When's own help on the pane that owns the task", async () => {
	await draw(list(task(TWO_HELPS)), { task: 'faces', label: 'When to run' });
	expect(host.textContent).toContain('Finds faces.');
	expect(host.textContent).not.toContain('Stop is in Settings');
});

it('changes the When through the ordinary settings write, and puts it back on a refusal', async () => {
	mocks.get.mockResolvedValue(list(task()));
	const { taskList } = await import('$lib/jobs/tasks.svelte');
	await taskList.load();

	await taskList.setWhen('faces', 'work');
	expect(mocks.saveSettings).toHaveBeenCalledWith({ 'tasks.faces.when': 'work' });

	mocks.saveSettings.mockRejectedValue(new Error('refused'));
	await expect(taskList.setWhen('faces', 'press')).rejects.toThrow('refused');
	expect(taskList.row('faces')?.when).not.toBe('press');
});

it('never has two reads of the list in the air, and never drops the last ring', async () => {
	/* The queue rings many times a second while a scan runs. */
	let release: (value: TasksView) => void = () => {};
	mocks.get.mockImplementationOnce(() => new Promise<TasksView>((resolve) => (release = resolve)));
	mocks.get.mockResolvedValue(list(task({ next_run: 7 })));
	const { taskList } = await import('$lib/jobs/tasks.svelte');

	const first = taskList.load();
	void taskList.load();
	void taskList.load();
	expect(mocks.get).toHaveBeenCalledTimes(1);

	release(list(task()));
	await first;
	expect(mocks.get).toHaveBeenCalledTimes(2);
	expect(taskList.row('faces')?.next_run).toBe(7);
});

/* The music task as `/api/tasks` describes it, answering whichever When the server holds. */
function music(when: string): TaskView {
	return task({
		id: 'music',
		title: 'Generate music fingerprints',
		explain: "Reads each file's sound track, so Sift can match files that share a song.",
		when,
		when_key: 'tasks.music.when',
		set_in: 'importing'
	});
}

it("draws the music task's When from the server's answer: press out of the box", async () => {
	/* A fresh install answers "press" for music, and the row says so in the When's own words. */
	await draw(list(music('press')), { task: 'music' });

	expect(host.querySelector('[data-task="music"]')?.textContent).toContain(
		'Only when you press Run now'
	);
});

it("draws the music task's When from the answer, never from a default of the row's own", async () => {
	/* An install somebody moved back to "work" reads that instead: the row has no answer of its
	   own to fall back on, so what the server holds is what it says. */
	await draw(list(music('work')), { task: 'music' });

	const said = host.querySelector('[data-task="music"]')?.textContent ?? '';
	expect(said).toContain('As soon as there is work');
	expect(said).not.toContain('Only when you press Run now');
});

it('says which switch is off and where to turn it on, and offers no press that would be refused', async () => {
	/* A task whose feature is off does nothing, so its row says why: it names the switch and the
	   pane, and the When stays live. */
	await draw(list(task({ off: { key: 'faces.enabled', section: 'Identify' } })));

	const said = host.querySelector('.facts .off')?.textContent?.replace(/\s+/g, ' ').trim();
	expect(said).toBe('Turned off. Turn the feature on under Faces.');
	expect(host.querySelector('.facts .off a')?.getAttribute('href')).toBe(
		'/settings/faces#faces.enabled'
	);
	expect(host.querySelector('.press')).toBeNull();
	expect(host.querySelector('[data-task="faces"] .choice')).not.toBeNull();
});

it('says a run going now on the In progress chip, and not when the run before it ended', async () => {
	/* Not a grey phrase among the facts: Activity's rows and Downloads draw the same state as the
	   blue In progress chip, in that chip's own word. While a run is open, the last
	   one's "Last finished 4 hours ago" is not the news. */
	const last = {
		ended_at: NOW - 4 * 3600,
		outcome: 'done',
		seconds: 3,
		said: null,
		report: null
	} as const;
	await draw(list(task({ record: record({ state: 'working', running: 1 }), last })));
	const chip = host.querySelector('[data-fact="running"] .badge');
	expect(chip, 'the In progress chip').not.toBeNull();
	expect(chip?.textContent?.trim()).toBe('In progress');
	expect(host.querySelector('.facts')?.textContent).not.toContain('Last finished');
});

/* A row with its press (Tasks), one on the pane that owns the task, and one that links there. */
it.each([
	{ task: 'faces' },
	{ task: 'faces' },
	{ task: 'faces', setOn: { section: 'backup', setting: 'tasks.backup.when' } }
])("says Paused by the server's answer, a run open or not: %o", async (props) => {
	await draw(
		list(task({ record: { ...held('paused'), running: 1, left: { ...QUEUED, queued: 495 } } })),
		props
	);
	const facts = host.querySelector('.facts')?.textContent;
	expect(facts).toContain('495 files');
	expect(facts).not.toContain('In progress');
	expect(host.querySelector('[data-fact="paused"] .word')?.textContent?.trim()).toBe('Paused');
	expect(host.querySelector('[data-fact="running"]')).toBeNull();

	const { taskList } = await import('$lib/jobs/tasks.svelte');
	mocks.get.mockResolvedValue(list(task({ record: held('paused') })));
	await taskList.load();
	svelte.flushSync();
	expect(host.querySelector('[data-fact="paused"]')).not.toBeNull();

	mocks.get.mockResolvedValue(list(task({ record: record({ state: 'working', running: 1 }) })));
	await taskList.load();
	svelte.flushSync();
	expect(host.querySelector('[data-fact="paused"]')).toBeNull();
	expect(host.querySelector('[data-fact="running"]')).not.toBeNull();
});

it('says when the last run finished once no run is open', async () => {
	const last = {
		ended_at: NOW - 4 * 3600,
		outcome: 'done',
		seconds: 3,
		said: null,
		report: null
	} as const;
	await draw(list(task({ last })));
	expect(host.querySelector('.facts')?.textContent).toContain('Last finished 4 hours ago');
	expect(host.querySelector('[data-fact="running"]')).toBeNull();
});

it('says how long the last run took on its Last finished line, as Activity does', async () => {
	const last = {
		ended_at: NOW - 4 * 3600,
		outcome: 'done',
		seconds: 420,
		said: null,
		report: null
	} as const;
	await draw(list(task({ last })));
	expect(host.querySelector('.facts')?.textContent).toContain('Last finished 4 hours ago, 7 min');
});

it('holds the room of its choice and of its line while the task is being read', async () => {
	mocks.get.mockReturnValue(new Promise(() => {}));
	const { default: TaskWhen } = await import('./TaskWhen.svelte');
	drawn = svelte.mount(TaskWhen, {
		target: host,
		props: { task: 'faces', label: 'When to run', help: '' }
	}) as Record<string, unknown>;
	svelte.flushSync();

	expect(host.textContent).toContain('When to run');
	expect(host.querySelectorAll('.when .unread')).toHaveLength(1);
	expect(host.querySelectorAll('.facts .line')).toHaveLength(1);
});

it('holds nothing once the task is read', async () => {
	await draw(list(task({})));
	expect(host.querySelector('.unread, .facts .line')).toBeNull();
});
