/* Choosing when a task runs where the choice is refused, and the row while the list is missing. */

import { record } from '$lib/jobs/testing-records';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';

import type { TaskView } from '$lib/jobs/tasks.svelte';
import { noServerAt, pressWithMouse } from '../../test-setup';

const mocks = vi.hoisted(() => ({
	show: vi.fn(),
	list: {
		tasks: [] as unknown[],
		view: null,
		pressing: {},
		failed: false,
		row: (id: string): unknown => mocks.list.tasks.find((one) => (one as { id: string }).id === id),
		whenLabel: (_value: string, label: string) => label,
		ensure: async () => {},
		setWhen: vi.fn()
	}
}));

vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: mocks.show } }));
vi.mock('$lib/jobs/tasks.svelte', () => ({ taskList: mocks.list, pressTask: vi.fn() }));

import TaskWhen from './TaskWhen.svelte';
import { ApiError } from '$lib/api/client';
import { COPY } from './ScheduledTasks.search';

noServerAt('/api/jobs');

function task(over: Partial<TaskView> = {}): TaskView {
	return {
		id: 'faces',
		title: 'Recognize faces',
		explain: 'Finds faces in your files.',
		when_help: '',
		unit: 'file',
		units: 'files',
		when: 'work',
		when_key: 'tasks.faces.when',
		whens: [
			{ value: 'work', label: 'As soon as there is work' },
			{ value: 'press', label: 'Only when you press' }
		],
		on: true,
		cadence: 'As soon as there is work',
		setting_keys: [],
		drawn_keys: [],
		set_in: 'faces',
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
		dry_running: false,
		...over
	};
}

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

beforeEach(() => {
	Element.prototype.setPointerCapture = vi.fn();
	Element.prototype.releasePointerCapture = vi.fn();
	Element.prototype.hasPointerCapture = vi.fn(() => false);
	host = document.createElement('div');
	document.body.append(host);
});

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	mocks.list.tasks = [];
	mocks.list.failed = false;
	vi.resetAllMocks();
	document.body.innerHTML = '';
});

async function settle(): Promise<void> {
	for (let turn = 0; turn < 10; turn += 1) await tick();
	flushSync();
}

async function draw(tasks: TaskView[], press: boolean): Promise<void> {
	mocks.list.tasks = tasks;
	drawn = mount(TaskWhen, { target: host, props: { task: 'faces', press } });
	await settle();
}

async function choose(label: string): Promise<void> {
	pressWithMouse(host.querySelector<HTMLElement>('.ui-select')!);
	await settle();
	const item = [...document.body.querySelectorAll<HTMLElement>('.ui-select-item')].find(
		(one) => one.querySelector('.ui-select-item-label')?.textContent?.trim() === label
	);
	pressWithMouse(item!);
	await settle();
}

it('sets when the task runs from the menu its own pane draws', async () => {
	mocks.list.setWhen.mockResolvedValue(undefined);
	await draw([task()], false);
	expect(host.querySelector('.press')).toBeNull();
	await choose('Only when you press');
	expect(mocks.list.setWhen).toHaveBeenCalledExactlyOnceWith('faces', 'press');
	expect(mocks.show).not.toHaveBeenCalled();
});

it("says why in the server's words when the choice is refused", async () => {
	mocks.list.setWhen.mockRejectedValue(new ApiError(403, 'refused', 'Only an admin can.'));
	await draw([task()], false);
	await choose('Only when you press');
	expect(mocks.show).toHaveBeenCalledExactlyOnceWith('Only an admin can.', {
		tone: 'error',
		failure: expect.anything()
	});
});

it('says the task could not be loaded only once the list has failed', async () => {
	await draw([], true);
	expect(host.textContent).not.toContain(COPY.when.cannotLoad);
	unmount(drawn!);

	mocks.list.failed = true;
	await draw([], true);
	expect(host.textContent).toContain(COPY.when.cannotLoad);
	expect(host.querySelector('button')).toBeNull();
});

it('keeps letters typed in the filter to the filter, and lets the arrow keys through', async () => {
	await draw([task({ parts: [{ key: 'one', label: 'Part one', path: '' }] })], true);
	const buttons = host.querySelectorAll<HTMLButtonElement>('.press button');
	buttons[buttons.length - 1].dispatchEvent(
		new PointerEvent('pointerdown', { bubbles: true, button: 0 })
	);
	await settle();
	const menu = await vi.waitFor(() => {
		const found = document.querySelector<HTMLElement>('[role="menu"]');
		expect(found).not.toBeNull();
		return found!;
	});
	const box = menu.querySelector('input')!;
	const heard: string[] = [];
	const hear = (event: KeyboardEvent) => heard.push(event.key);
	window.addEventListener('keydown', hear);
	try {
		for (const key of ['p', 'ArrowDown']) {
			box.focus();
			box.dispatchEvent(new KeyboardEvent('keydown', { key, bubbles: true, cancelable: true }));
			await settle();
		}
	} finally {
		window.removeEventListener('keydown', hear);
	}
	expect(heard).toEqual(['ArrowDown']);
});
