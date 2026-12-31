/* Removed files picked to be brought back, and one let go again before the press. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import { words } from '$lib/design/testing.svelte';
import { taskList } from '$lib/jobs/tasks.svelte';
import { toasts } from '$lib/shell/toasts.svelte';
import SkippedPanel from './SkippedPanel.svelte';

const mocks = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));

vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get: mocks.get, post: mocks.post }
}));

let drawn: Record<string, unknown> | null = null;

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	document.body.innerHTML = '';
	vi.resetAllMocks();
});

async function settle() {
	for (let turn = 0; turn < 10; turn += 1) await tick();
	flushSync();
}

const file = (name: string) => ({
	rel_path: name,
	reason: 'removed_from_sift',
	detected: null,
	size_bytes: 1000,
	last_seen_at: 1_757_000_000
});
const box = (name: string) => document.querySelector<HTMLElement>(`[aria-label="Select ${name}"]`)!;

it('brings back only the ones still picked', async () => {
	mocks.get.mockResolvedValue({
		moved: [],
		keep_days: 30,
		left_alone: [
			{
				root_id: 'r1',
				root_name: 'beach',
				rejections: [file('reed.mp4'), file('dune.mp4')],
				rejections_total: 2,
				removed_total: 2
			}
		]
	});
	mocks.post.mockResolvedValue({});
	drawn = mount(SkippedPanel, { target: document.body }) as Record<string, unknown>;
	await settle();

	for (const name of ['reed.mp4', 'dune.mp4', 'reed.mp4']) {
		box(name).click();
		await settle();
	}
	[...document.querySelectorAll<HTMLButtonElement>('button:not([aria-label])')]
		.find((one) => words(one) === 'Try again')!
		.click();
	await settle();

	expect(mocks.post.mock.calls).toEqual([
		[
			'/library/rejections/bring-back',
			{ body: { files: [{ root_id: 'r1', rel_path: 'dune.mp4' }], every_removed: false } }
		]
	]);
});

const listed = (...names: string[]) => ({
	moved: [],
	keep_days: 30,
	left_alone: [
		{
			root_id: 'r1',
			root_name: 'beach',
			rejections: names.map(file),
			rejections_total: names.length,
			removed_total: names.length
		}
	]
});
const again = (label: string) =>
	[...document.querySelectorAll<HTMLButtonElement>('button')].find(
		(one) => (one.getAttribute('aria-label') ?? words(one)) === label
	)!;

describe('what Try again says', () => {
	beforeEach(() => {
		toasts.clear();
		vi.spyOn(taskList, 'ensure').mockResolvedValue();
		mocks.get.mockResolvedValue(listed('sea/reed.mp4', 'sea/dune.mp4'));
		mocks.post.mockResolvedValue({ job_ids: ['j1'] });
	});
	afterEach(() => {
		taskList.view = null;
		vi.restoreAllMocks();
	});
	const scanning = (when: string) => {
		taskList.view = { tasks: [{ id: 'scan', when }] } as never;
		drawn = mount(SkippedPanel, { target: document.body }) as Record<string, unknown>;
		return settle();
	};

	it('names the one file, and says the next scan reads it', async () => {
		await scanning('work');
		again('Try again with sea/reed.mp4 in the next scan').click();
		await settle();
		expect(toasts.items.map((one) => one.message)).toEqual([
			'Sift tries reed.mp4 again during the next scan'
		]);
		expect(toasts.items[0].action).toBeUndefined();
	});

	it('counts several, and offers the scan where none starts by itself', async () => {
		await scanning('press');
		for (const name of ['sea/reed.mp4', 'sea/dune.mp4']) box(name).click();
		await settle();
		again('Try again').click();
		await settle();
		const [said] = toasts.items;
		expect(said.message).toBe(
			'Sift tries 2 files again during the next scan, which starts when you click Scan now'
		);
		expect(said.action?.label).toBe('Scan now');
		said.action!.run();
		await settle();
		expect(mocks.post).toHaveBeenLastCalledWith('/tasks/scan/run', { body: { at: 'now' } });
	});

	it('says nothing of a scan where the press was refused', async () => {
		await scanning('press');
		mocks.post.mockRejectedValue(new Error('no'));
		again('Try again with sea/reed.mp4 in the next scan').click();
		await settle();
		expect(toasts.items).toEqual([]);
	});
});

/* Without a PIN, or with Hidden open, the server leaves nothing out and answers false. */
it.each([
	['a list', 1],
	['an empty list', 0]
])('says under %s that files you removed it from Sift are left out', async (_, listed) => {
	const answer = (hidden_left_out: boolean) => ({
		moved: [],
		keep_days: 30,
		left_alone: [
			{
				root_id: 'r1',
				root_name: 'beach',
				rejections: listed ? [{ ...file('reed.mp4'), reason: 'unreadable' }] : [],
				rejections_total: listed,
				removed_total: 0
			}
		],
		hidden_left_out
	});
	const said = () => document.querySelector('.left-out')?.textContent;

	mocks.get.mockResolvedValue(answer(true));
	drawn = mount(SkippedPanel, { target: document.body }) as Record<string, unknown>;
	await settle();
	expect(said()).toBe('Unlock Hidden to include hidden files you removed from Sift.');

	void unmount(drawn);
	mocks.get.mockResolvedValue(answer(false));
	drawn = mount(SkippedPanel, { target: document.body }) as Record<string, unknown>;
	await settle();
	expect(said()).toBeUndefined();
});
