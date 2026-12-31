// SPDX-License-Identifier: AGPL-3.0-or-later
/* Tasks and Activity on the screen: the table's rows and their presses, a row's menu, and the four
 * presses over the page, each through the route it is meant to go. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';

import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import { wordsOf } from '$lib/components/common/toast-pieces';
import { words } from '$lib/design/testing.svelte';
import { asTheFeed, jobEnds } from '$lib/library/changes.svelte';
import { imports } from '$lib/library/imports.svelte';
import { toasts } from '$lib/shell/toasts.svelte';
import type { Job, JobsPage } from './family';
import JobsScreen from './JobsScreen.svelte';
import { held, record } from './testing-records';
import { CHORES, FAMILIES, queuePage, taskOf, TASKS, tasksOf } from './testing-tasks';
import { taskList, type TasksView } from './tasks.svelte';

let page: JobsPage;
let tasks: TasksView;
let refuse = false;
let posted: { path: string; body: unknown }[] = [];
let asked: string[] = [];
let answers: Record<string, unknown> = {};
let host: HTMLElement;
let screen: Record<string, unknown> | null = null;

const run = (id: string, over: Partial<Job> = {}): Job => ({
	...{ id, state: 'queued', name: 'Find duplicate files', type: 'dedup_scan', attempts: 0 },
	...{ max_attempts: 3, created_at: 1, updated_at: 1, error: null, note: null, parent_id: null },
	...{ position: null, progress: 0, run_after: null, subject: null, subject_id: null },
	...{
		steps: null,
		names: null,
		ending: null,
		later: null,
		waits_for_password: false,
		pausing: false
	},
	...{ reason: null },
	...over
});

beforeEach(() => {
	history.replaceState(null, '', '/settings/tasks');
	[page, tasks] = [queuePage(), tasksOf(TASKS)];
	[refuse, posted, asked, answers] = [false, [], [], {}];
	Object.assign(imports, { page: null, tasks: null, problem: null, live: false });
	imports.forgetRefusal();
	taskList.view = null;
	Element.prototype.scrollIntoView = () => {};
	vi.spyOn(toasts, 'show').mockImplementation(() => 0 as never);
	vi.stubGlobal(
		'fetch',
		vi.fn(async (address: URL, init?: RequestInit) => {
			const url = new URL(address.toString(), 'http://sift.invalid');
			const path = url.pathname.replace(/^\/api/, '');
			const reply = (body: unknown, status = 200) =>
				({ ok: status < 400, status, json: async () => body }) as Response;
			if (init?.method && init.method !== 'GET') {
				posted.push({ path, body: init.body ? JSON.parse(String(init.body)) : null });
				return refuse ? reply({ detail: 'no' }, 500) : reply(answers[path] ?? {});
			}
			asked.push(`${path}${url.search}`);
			if (path === '/jobs') return reply(answers[`state=${url.searchParams.get('state')}`] ?? page);
			if (path === '/tasks') return reply(tasks);
			if (path === '/assets') return reply(answers.counted ?? { items: [], total: 0 });
			return reply({}, 503);
		})
	);
});

afterEach(async () => {
	if (screen) await unmount(screen, { outro: false });
	screen = null;
	phoneWidth.yes = false;
	document.body.innerHTML = '';
	vi.unstubAllGlobals();
	vi.restoreAllMocks();
});

async function open(): Promise<void> {
	host = document.body.appendChild(document.createElement('div'));
	screen = mount(JobsScreen, { target: host });
	await taskList.load();
	await vi.waitFor(() => {
		flushSync();
		expect(line('Scan')).toBeTruthy();
		expect(line('Scan')!.querySelector('.badge')).not.toBeNull();
	});
}

const table = () => host.querySelector('[role="table"][aria-label="Tasks"]')!;
const line = (title: string) => table()?.querySelector(`[data-task-row="${title}"]`);
const said = () => vi.mocked(toasts.show).mock.calls.map(([message]) => wordsOf(message));
const press = (label: string | RegExp, within: ParentNode = host): HTMLButtonElement => {
	const found = [...within.querySelectorAll<HTMLButtonElement>('button')].find((one) => {
		const name = one.getAttribute('aria-label') ?? words(one);
		return typeof label === 'string' ? name === label : label.test(name);
	});
	expect(found, String(label)).toBeTruthy();
	return found!;
};
/** What stands under an opened row, down to the next row of the table. */
function opened(title: string): string {
	let at = line(title)?.nextElementSibling;
	let text = '';
	while (at && !(at.matches('.task-row:not(.part)') || at.matches('.group'))) {
		text += ` ${words(at)}`;
		at = at.nextElementSibling;
	}
	return text;
}
/** The tasks' own records have been read this often: a pause is read there as it is in the queue. */
const tasksRead = (times: number) =>
	vi.waitFor(() => expect(asked.filter((one) => one === '/tasks')).toHaveLength(times));
const settle = async () => {
	for (let turn = 0; turn < 10; turn += 1) await tick();
	flushSync();
};
async function menu(title: string): Promise<(label: string) => HTMLElement | undefined> {
	const door = press(`More for ${title}`);
	door.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, button: 0 }));
	await vi.waitFor(() => {
		flushSync();
		expect(document.querySelector('[role="menu"]')).not.toBeNull();
	});
	return (label) =>
		[...document.querySelectorAll<HTMLElement>('[role="menu"] [role^="menuitem"]')].find((one) =>
			words(one).startsWith(label)
		);
}
async function confirm(label: string): Promise<void> {
	await vi.waitFor(() => {
		flushSync();
		expect(document.querySelector('[role="alertdialog"] .confirm')).not.toBeNull();
	});
	press(label, document.querySelector('[role="alertdialog"]')!).click();
	await settle();
}

it("reads the queue and the tasks' own records as a run ends, whatever the pace", async () => {
	await open();
	await settle();
	asked = [];
	asTheFeed(() => jobEnds.changed());
	await vi.waitFor(() => {
		flushSync();
		expect(asked.some((one) => one.startsWith('/jobs'))).toBe(true);
		expect(asked).toContain('/tasks');
	});
});

describe('a row of the table', () => {
	it('draws every task once, under the one set of headings', async () => {
		await open();
		const titles = [...table().querySelectorAll('.task-row:not(.part) .words')].map(words);
		expect(titles).toEqual([
			...['Scan', 'Generate', 'Fingerprint', 'Identify', 'Find duplicate files'],
			...['Automatic backup', 'Generate music fingerprints', 'Name Songs with AcoustID'],
			'Downloads'
		]);
		expect([...table().querySelectorAll('[role="columnheader"]')].map(words)).toEqual([
			...['Task', 'Status', 'Progress', 'Time left', 'Last run', 'When to run', 'Actions']
		]);
	});

	it('keeps what a task does behind the mark after its name, held up by a tap', async () => {
		await open();
		expect(words(host)).not.toContain('all about Scan');
		press('About Scan').click();
		await vi.waitFor(() => {
			flushSync();
			expect(words(document.body)).toContain('all about Scan');
		});
	});

	it('opens to why, when it runs, its last run and its parts, and by itself where blocked', async () => {
		await open();
		expect(opened('Generate')).toBe('');
		press('Show more: the details of Generate').click();
		flushSync();
		expect(opened('Generate')).toContain('When to run: As files are imported.');
		expect(opened('Generate')).toContain('Last run: Never.');
		expect(opened('Generate')).toContain('Files with a hover preview');
		expect(opened('Identify')).toContain('Download the models first.');
		press('Show less: the details of Identify').click();
		flushSync();
		expect(opened('Identify')).toBe('');
	});

	it("says where a feature that is off is turned on, and where another pane holds a task's When", async () => {
		await open();
		press('Show more: the details of Name Songs with AcoustID').click();
		press('Show more: the details of Automatic backup').click();
		flushSync();
		expect(opened('Name Songs with AcoustID')).toContain('Turn the feature on under Music');
		expect(opened('Automatic backup')).toContain(
			'Choose when this task runs in Backup and restore'
		);
	});

	it('pauses, resumes and cancels all of what it is', async () => {
		answers = { '/jobs/cancel-work': { stopped: 868, runs: 0, task: null } };
		await open();
		press('Pause: Generate').click();
		await vi.waitFor(() => expect(posted).toHaveLength(2));
		expect(posted).toEqual([
			{ path: '/jobs/pause', body: { family: 'generate' } },
			{ path: '/jobs/pause', body: { type: 'fingerprint_file' } }
		]);
		posted = [];
		press('Cancel: Scan').click();
		await confirm('Cancel task');
		await vi.waitFor(() => expect(said()).toContain('The task \u201cScan\u201d was canceled'));
		expect(posted).toEqual([{ path: '/jobs/cancel-work', body: { family: 'scan' } }]);
	});

	it('resumes a paused row, and says so when it could not', async () => {
		page = queuePage({
			families: { ...FAMILIES, scan: { ...FAMILIES.scan, record: held('paused') } }
		});
		await open();
		refuse = true;
		press('Resume: Scan').click();
		await vi.waitFor(() => expect(said()).toContain("Sift couldn't resume Scan"));
		expect(posted).toEqual([{ path: '/jobs/resume', body: { family: 'scan' } }]);
	});

	it('says of a run the benchmark holds that it is paused and why, and resumes a paused import with its pictures', async () => {
		const steps = {
			...{ count: 9, by_state: { queued: 9 }, state: 'running' as const, subject: null },
			...{ subject_id: null, failure: null, at_least: false, cap: 1000 }
		};
		const walk = run('w1', { type: 'scan', name: 'Scanning folder', state: 'done', steps });
		const scanned = { ...FAMILIES.scan, types: ['scan'] };
		page = queuePage({
			families: { ...FAMILIES, scan: { ...scanned, record: held('benchmark') } },
			...{ jobs: [walk], total: 1 }
		});
		await open();
		const queued = () => host.querySelector('[data-task-row="Scanning folder"]')!;
		expect(words(queued().querySelector('.badge')!)).toBe('Paused');
		press('Show more: the details of Scanning folder').click();
		flushSync();
		expect(words(host)).toContain('Paused while Sift runs the benchmark.');
		const presses = [...queued().querySelectorAll('.presses button')].map(words);
		expect(presses, 'one of many runs of its pass').toEqual(['Cancel']);

		page = queuePage({
			families: { ...FAMILIES, scan: { ...scanned, record: held('paused') } },
			...{ jobs: [{ ...walk, steps: { ...steps, state: 'paused' as const } }], total: 1 }
		});
		asTheFeed(() => jobEnds.changed());
		await vi.waitFor(() => {
			flushSync();
			expect(words(queued())).toContain('Resume');
		});
		press('Resume: Scanning folder').click();
		await vi.waitFor(() =>
			expect(posted).toEqual([{ path: '/jobs/resume', body: { importing: true } }])
		);
	});

	it('resumes a run of a pass by its own id, for what it makes', async () => {
		const steps = {
			...{ count: 9, by_state: { queued: 9 }, state: 'paused' as const, subject: null },
			...{ subject_id: null, failure: null, at_least: false, cap: 1000 }
		};
		const prints = { type: 'generate', name: 'Checking what to generate', steps };
		const generate = { ...FAMILIES.generate, types: ['generate'] };
		page = queuePage({
			families: { ...FAMILIES, generate },
			...{ jobs: [run('g1', prints)], total: 1, paused: true }
		});
		await open();
		press('Resume: Checking what to generate').click();
		await vi.waitFor(() => expect(posted).toEqual([{ path: '/jobs/resume', body: { run: 'g1' } }]));
	});

	it('says how far a delete got under a pause of everything, and resumes it alone', async () => {
		const steps = {
			...{ count: 0, by_state: {}, state: 'paused' as const, subject: null, subject_id: null },
			...{ failure: null, at_least: false, cap: 1000 }
		};
		const gone = { type: 'delete_files', name: 'Delete 90 files from disk', steps };
		const note = 'Deleted 64 files from disk. Stopped with 26 files still to do.';
		page = queuePage({ jobs: [run('d1', { ...gone, note })], total: 1, paused: true });
		await open();
		press('Show more: the details of Delete 90 files from disk').click();
		flushSync();
		expect(words(host)).toContain(note);
		press('Resume: Delete 90 files from disk').click();
		await vi.waitFor(() =>
			expect(posted).toEqual([{ path: '/jobs/resume', body: { type: 'delete_files' } }])
		);
	});

	it('keeps on the row of a phone the one press a stopped row waits for', async () => {
		phoneWidth.yes = true;
		const failed = { type: 'transcode', name: 'Convert dunes', state: 'failed' as const };
		const steps = {
			...{ count: 0, by_state: {}, state: 'paused' as const, subject: null, subject_id: null },
			...{ failure: null, at_least: false, cap: 1000 }
		};
		page = queuePage({
			...{ families: { ...FAMILIES, scan: { ...FAMILIES.scan, record: held('paused') } } },
			jobs: [
				run('d1', { type: 'delete_files', name: 'Delete 90 files from disk', steps }),
				run('t1', failed),
				run('t2', { ...failed, name: 'Convert reeds', state: 'canceled' })
			],
			...{ total: 3, paused: true }
		});
		await open();
		const needed = [...host.querySelectorAll('.needed button')];
		const names = needed.map((one) => one.getAttribute('aria-label'));
		expect(names).toContain('Resume: Scan');
		expect(names).toContain('Resume: Delete 90 files from disk');
		expect(names).toContain('Try again: Convert dunes');
		expect(names).not.toContain('Try again: Convert reeds');
		expect(host.querySelector('.presses')).toBeNull();
	});

	it('runs a task at rest, and offers no press to one that is off', async () => {
		answers = { '/tasks/duplicates/run': { job_ids: ['j1'], starts_at: null } };
		await open();
		press('Run now: Find duplicate files').click();
		await vi.waitFor(() =>
			expect(said()).toEqual(['You started Find duplicate files. Its row shows the progress.'])
		);
		expect(posted).toEqual([{ path: '/tasks/duplicates/run', body: { at: 'now' } }]);
		expect(line('Name Songs with AcoustID')!.querySelector('.presses button')).toBeNull();
	});

	it('opens the row that lacks the recognition models on why, with the way to their download', async () => {
		const problem = "The recognition models haven't been downloaded yet.";
		const identify = {
			...FAMILIES.identify,
			record: record({ state: 'cannot_run', problem, lacks: 'faces' })
		};
		page = queuePage({ families: { ...FAMILIES, identify } });
		await open();
		expect(words(host)).toContain(problem);
		expect(words(host)).toContain('Download the models in Faces.');
		const link = [...host.querySelectorAll('.opened a')].find((one) => words(one) === 'Faces');
		expect(link?.getAttribute('href')).toBe('/settings/faces#faces.download');
	});

	it('offers files that failed again, and opens the list of them', async () => {
		const failed = record({ refused: { thumbnails: 12 }, done: 50, total: 50 });
		page = queuePage({
			families: { ...FAMILIES, generate: { ...FAMILIES.generate, record: failed } }
		});
		await open();
		expect(words(line('Generate')!.querySelector('.state'))).toMatch(
			/^Up to date\s*12 files failed$/
		);
		press('See each one and why');
		press('Try again: Generate').click();
		await vi.waitFor(() => expect(posted).toHaveLength(1));
		expect(posted[0]).toEqual({
			path: '/importing/build/retry',
			body: { products: ['thumbnails'] }
		});
		// The products' names are read for the list, and again after the press.
		await vi.waitFor(() =>
			expect(asked.filter((one) => one === '/importing/build').length).toBeGreaterThan(1)
		);
	});

	it('says how many failed without the word files twice, beside the files left', async () => {
		const left = { coming: 0, queued: 0, on_request: 3 };
		const failed = record({ refused: { thumbnails: 12 }, done: 50, total: 53, left });
		page = queuePage({
			families: { ...FAMILIES, generate: { ...FAMILIES.generate, record: failed } }
		});
		answers = { counted: { items: [], total: 12 } };
		await open();
		await vi.waitFor(() => {
			flushSync();
			expect(words(line('Generate')!.querySelector('.state'))).toMatch(
				/^3 files left\s*12 failed$/
			);
		});
	});

	it('counts a file several products failed on once, and says nothing until it is known', async () => {
		const failed = record({ refused: { thumbnails: 14, previews: 7 }, done: 50, total: 50 });
		page = queuePage({
			families: { ...FAMILIES, generate: { ...FAMILIES.generate, record: failed } }
		});
		answers = { counted: { items: [], total: 15 } };
		await open();
		expect(words(line('Generate')!.querySelector('.state'))).toBe('Up to date');
		await vi.waitFor(() => {
			flushSync();
			expect(words(line('Generate')!.querySelector('.state'))).toContain('15 files failed');
		});
		const [read] = asked.filter((one) => one.startsWith('/assets?'));
		expect(new URLSearchParams(read.split('?')[1]).get('q')).toBe(
			'left_out:thumbnails OR left_out:previews'
		);
		expect(opened('Generate')).toMatch(/Files with a thumbnail\s*5 files left\s*14 failed/);
		expect(opened('Generate')).toMatch(/Files with a hover preview\s*5 files left\s*7 failed/);
	});

	it('keeps what failed in the opened row while the task works again', async () => {
		const again = { ...FAMILIES.generate.record, refused: { thumbnails: 12 } };
		page = queuePage({
			families: { ...FAMILIES, generate: { ...FAMILIES.generate, record: again } }
		});
		await open();
		expect(words(line('Generate')!.querySelector('.state'))).toBe('In progress');
		press('Show more: the details of Generate').click();
		flushSync();
		expect(opened('Generate')).toContain('12 files failed. See each one and why');
	});

	it('leads from a failed run to the failed runs of the queue', async () => {
		const failed = record({ failed: { runs: 1, why: 'The disk is full', retry_helps: true } });
		page = queuePage({ housekeeping: [{ ...CHORES[0], record: failed }, ...CHORES.slice(1)] });
		await open();
		expect(opened('Find duplicate files')).toContain('The disk is full.');
		press('Show the failed runs').click();
		await vi.waitFor(() => expect(asked.some((one) => one.includes('state=failed'))).toBe(true));
	});

	it('puts every press behind the dots on a phone', async () => {
		phoneWidth.yes = true;
		await open();
		expect(line('Scan')!.querySelector('.presses')).toBeNull();
		const item = await menu('Scan');
		expect(['Run now', 'Pause', 'Cancel', 'When to run'].map((one) => Boolean(item(one)))).toEqual([
			...[true, true, true, true]
		]);
		item('Pause')!.click();
		await vi.waitFor(() =>
			expect(posted[0]).toEqual({ path: '/jobs/pause', body: { family: 'scan' } })
		);
		await tasksRead(2);
	});
});

describe("a row's menu", () => {
	it('greys what a task at rest has nothing for, and leads to the pane that holds a schedule', async () => {
		await open();
		const item = await menu('Automatic backup');
		expect(item('Pause')?.getAttribute('aria-disabled')).toBe('true');
		expect(item('Cancel')?.getAttribute('aria-disabled')).toBe('true');
		expect(item('When to run')?.closest('a')?.getAttribute('href')).toContain('backup');
	});

	it('runs a task during quiet hours, and works out what it would do', async () => {
		tasks = tasksOf([...TASKS.slice(0, 8), taskOf('sort', 'Sort files', { dry: true })]);
		answers = { '/tasks/sort/run': { job_ids: ['j'], starts_at: null, dry: true } };
		await open();
		(await menu('Sort files'))('Dry run')!.click();
		await vi.waitFor(() => expect(said()[0]).toContain('Dry run started.'));
		expect(posted[0].body).toEqual({ at: 'now', dry: true });
		await settle();
		(await menu('Sort files'))('Run during quiet hours')!.click();
		await vi.waitFor(() => expect(posted).toHaveLength(2));
		expect(posted[1].body).toEqual({ at: 'quiet' });
	});
});

describe("the lists behind a row's menu", () => {
	const PARTS = [
		{ key: 'thumbnails', label: 'Thumbnails', path: '' },
		{ key: 'previews', label: 'Hover previews', path: '' }
	];
	const FOLDERS = [{ key: 'root-a', label: 'Holidays', path: 'D:/Holidays' }];

	/** A row of an open menu, however deep, by how its words begin. */
	const item = (label: string) =>
		[...document.querySelectorAll<HTMLElement>('[role^="menuitem"]')].find((one) =>
			words(one).startsWith(label)
		);
	async function into(title: string, door: string, first: string): Promise<void> {
		await menu(title);
		// A phone opens a row's list on a tap, as its own sheet.
		item(door)!.click();
		await vi.waitFor(() => {
			flushSync();
			expect(item(first)).toBeTruthy();
		});
	}

	beforeEach(() => {
		phoneWidth.yes = true;
		const generate = { ...TASKS[1], parts: PARTS, locations: true, dry: true };
		tasks = tasksOf([TASKS[0], generate], { folders: FOLDERS });
	});

	it('run the ticked parts and folders alone, or work out what they would do', async () => {
		answers = { '/tasks/generate/run': { job_ids: ['j'], starts_at: null, named: 'Thumbnails' } };
		await open();
		await into('Generate', 'Parts to run', 'Run selected now');
		expect(item('Run selected now')?.getAttribute('aria-disabled')).toBe('true');
		item('Thumbnails')!.click();
		item('Holidays')!.click();
		await settle();
		item('Run selected now')!.click();
		await vi.waitFor(() => expect(posted).toHaveLength(1));
		expect(posted[0].body).toEqual({ at: 'now', parts: ['thumbnails'], locations: ['root-a'] });
	});

	it('narrow by what is typed, and keep the letters from the menu', async () => {
		await open();
		await into('Generate', 'Parts to run', 'Thumbnails');
		const box = document.querySelector<HTMLInputElement>('.narrowing input')!;
		box.value = 'hover';
		box.dispatchEvent(new Event('input', { bubbles: true }));
		await settle();
		expect([Boolean(item('Thumbnails')), Boolean(item('Hover previews'))]).toEqual([false, true]);
		box.value = 'nothing like it';
		box.dispatchEvent(new Event('input', { bubbles: true }));
		await settle();
		expect(words(document.body)).toContain('Nothing matches.');
		const heard: string[] = [];
		const hear = (event: KeyboardEvent) => heard.push(event.key);
		window.addEventListener('keydown', hear);
		for (const key of ['p', 'ArrowDown'])
			box.dispatchEvent(new KeyboardEvent('keydown', { key, bubbles: true, cancelable: true }));
		window.removeEventListener('keydown', hear);
		expect(heard).toEqual(['ArrowDown']);
	});

	it('change when a task runs, and put it back with why where it was refused', async () => {
		await open();
		await into('Scan', 'When to run', 'During quiet hours');
		expect(words(item('During quiet hours')!)).toContain('11 PM to 7 AM');
		expect(item('As files are imported')?.getAttribute('aria-checked')).toBe('true');
		item('During quiet hours')!.click();
		await vi.waitFor(() =>
			expect(posted).toEqual([
				{ path: '/settings', body: { values: { 'tasks.scan.when': 'quiet' } } }
			])
		);
		await settle();
		refuse = true;
		await into('Scan', 'When to run', 'Only on a press');
		item('Only on a press')!.click();
		await vi.waitFor(() => expect(said().length).toBeGreaterThan(0));
	});

	it("open a stage's settings on their own page", async () => {
		await open();
		const { drilldown } = await import('$lib/settings-ui/drilldown.svelte');
		(await menu('Scan'))('Settings')!.click();
		await vi.waitFor(() => expect(drilldown.title).toBe('Scan settings'));
		drilldown.close();
	});
});

describe('the four presses over the page', () => {
	const many = () => [...host.querySelectorAll('.four button')].map((one) => words(one));

	it('say what they reach: tasks for Run all, runs for the others', async () => {
		page = queuePage({ runs: { unfinished: 5, paused: 2, to_pause: 2 }, counts: { queued: 1494 } });
		await open();
		expect(many()).toEqual(['Run all 3', 'Pause all 2', 'Resume all 2', 'Cancel all 5']);
	});

	it("count no timed task's next run, which waits for its moment whatever is pressed", async () => {
		const later = { at: 4_000_000_000, why: 'schedule' as const, said: 'x', folders: [] };
		page = queuePage({
			...{ runs: { unfinished: 1, paused: 0, to_pause: 1 }, counts: { queued: 41 } },
			tallies: { queued: 2, all: 2 }
		});
		answers = { 'state=queued': { ...page, jobs: [run('a'), run('timed', { later })] } };
		await open();
		expect(many().slice(1)).toEqual(['Pause all 1', 'Resume all 0', 'Cancel all 1']);
		expect(words(host.querySelector('.glance'))).toBe(
			'1 run still to finish, 40 with their steps.'
		);
		press(/^Cancel all/).click();
		await vi.waitFor(() => {
			flushSync();
			expect(document.querySelectorAll('.to-cancel li')).toHaveLength(2);
		});
		expect(words(document.querySelector('.to-cancel li.sum'))).toMatch(/^1 run\s*40 steps$/);
	});

	it('are greyed where there is nothing for them, and a pause of an idle queue is not', async () => {
		page = queuePage({ housekeeping: [], families: {} });
		tasks = tasksOf([TASKS[1]]);
		host = document.body.appendChild(document.createElement('div'));
		screen = mount(JobsScreen, { target: host });
		await vi.waitFor(() => {
			flushSync();
			expect(words(host.querySelector('.glance'))).toBe('No tasks are running or waiting.');
		});
		expect(press(/^Pause all/).disabled).toBe(false);
		expect(press(/^Run all/).disabled).toBe(true);
		expect(press(/^Resume all/).disabled).toBe(true);
		expect(press(/^Cancel all/).disabled).toBe(true);
	});

	it('pause the whole queue, and resume whatever was paused', async () => {
		await open();
		page = queuePage({ paused: true, runs: { unfinished: 5, paused: 5, to_pause: 0 } });
		press(/^Pause all/).click();
		await vi.waitFor(() => {
			flushSync();
			expect(many().slice(1, 3)).toEqual(['Pause all 0', 'Resume all 5']);
		});
		expect(words(host)).toContain('All tasks are paused until you resume them.');
		await tasksRead(2);
		press(/^Resume all/).click();
		await vi.waitFor(() => expect(posted).toHaveLength(2));
		await tasksRead(3);
		expect(posted).toEqual([
			{ path: '/jobs/pause', body: {} },
			{ path: '/jobs/resume-all', body: null }
		]);
	});

	it('run every task with work, and say what started and why the rest did not', async () => {
		const ran = (task: string, title: string, outcome: string, why: string | null = null) => ({
			...{ task, title, outcome, said: why }
		});
		answers = {
			'/tasks/run-all': {
				benchmark_first: true,
				tasks: [
					ran('duplicates', 'Find duplicate files', 'started'),
					ran('backup', 'Automatic backup', 'started'),
					ran('music', 'Generate music fingerprints', 'up_to_date'),
					ran('identify', 'Identify', 'refused', 'Download the models first.')
				]
			}
		};
		await open();
		press(/^Run all/).click();
		await vi.waitFor(() => {
			flushSync();
			expect(host.querySelector('.ran')).not.toBeNull();
		});
		expect(posted[0].body).toEqual({ tasks: ['duplicates', 'backup', 'music', 'identify'] });
		const box = words(host.querySelector('.ran'));
		expect(box).toContain("Started 2 tasks. 1 had nothing to do. 2 couldn't start.");
		expect(box).toContain(
			'The benchmark runs first. It only runs once and takes up to 10 minutes.'
		);
		expect(box).toMatch(/Identify\s+Download the models first\./);
		expect(box).toMatch(
			/Name Songs with AcoustID\s+Turned off\. Turn the feature on under\s+Music/
		);
		press('Close').click();
		flushSync();
		expect(host.querySelector('.ran')).toBeNull();
	});

	it('ask before canceling every run, over a list of them and the sum', async () => {
		const steps = { count: 1000, by_state: { queued: 1000 }, at_least: true, cap: 1000 };
		const whole = { ...steps, state: 'queued' as const, subject: null, subject_id: null };
		const big = run('a', { subject: 'made-a', steps: { ...whole, failure: null } });
		page = queuePage({
			...{ runs: { unfinished: 7, paused: 0, to_pause: 7 }, counts: { queued: 2005, done: 9 } },
			tallies: { queued: 7, all: 7 }
		});
		answers = {
			'state=queued': {
				...page,
				jobs: [big, ...['b', 'c', 'd', 'e', 'f', 'g'].map((id) => run(id))]
			},
			'/jobs/cancel-all': { stopped: 2005, runs: 7, task: null }
		};
		await open();
		press(/^Cancel all/).click();
		await vi.waitFor(() => {
			flushSync();
			expect(document.querySelector('.to-cancel li.sum')).not.toBeNull();
		});
		const dialog = document.querySelector('[role="alertdialog"]')!;
		expect(words(dialog)).toContain('Cancel all 7 runs?');
		const lines = [...dialog.querySelectorAll('.to-cancel li')].map(words);
		expect(lines).toHaveLength(6);
		expect(lines[0]).toMatch(/^made-a\s*1,000\+ steps$/);
		expect(lines[5]).toMatch(/^7 runs\s*2,005 steps$/);
		press(/Show 2 more/, dialog);
		expect(posted).toEqual([]);
		await confirm('Cancel all runs');
		await vi.waitFor(() => expect(said()).toContain('7 runs were canceled'));
	});

	it('say so when they could not', async () => {
		page = queuePage({ runs: { unfinished: 1, paused: 1, to_pause: 0 } });
		await open();
		refuse = true;
		press(/^Run all/).click();
		await vi.waitFor(() => expect(said()).toContain("Sift couldn't start the tasks"));
		await settle();
		press(/^Resume all/).click();
		await vi.waitFor(() => expect(said()).toContain("Sift couldn't resume the tasks"));
		await settle();
		press(/^Pause all/).click();
		await vi.waitFor(() => expect(said()).toContain("Sift couldn't pause the tasks"));
	});
});

describe('a run of the queue', () => {
	it('is paused with the task it is all of, and a run that shares its kind is only canceled', async () => {
		page = queuePage({
			jobs: [run('j1'), run('j2', { type: 'scan', name: 'Scan', subject: 'made-a' })],
			...{
				total: 2,
				tallies: { queued: 2, all: 2 },
				runs: { unfinished: 2, paused: 0, to_pause: 2 }
			}
		});
		await open();
		const queue = host.querySelector('[role="table"][aria-label="Task Queue"]')!;
		press('Cancel: made-a', queue);
		expect(queue.querySelector('[aria-label="Pause: made-a"]')).toBeNull();
		press('Pause: Find duplicate files', queue).click();
		await vi.waitFor(() =>
			expect(posted).toEqual([{ path: '/jobs/pause', body: { type: 'dedup_scan' } }])
		);
	});
});
