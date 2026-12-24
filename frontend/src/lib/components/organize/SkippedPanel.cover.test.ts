/* Removed files picked to be brought back, and one let go again before the press. */
import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import { words } from '$lib/design/testing.svelte';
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

/* Without a PIN, or with Hidden open, the server leaves nothing out and answers false. */
it.each([
	['a list', 1],
	['an empty list', 0]
])('says under %s that files removed from Sift are left out', async (_, listed) => {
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
	expect(said()).toBe('Unlock Hidden to include files removed from Sift.');

	void unmount(drawn);
	mocks.get.mockResolvedValue(answer(false));
	drawn = mount(SkippedPanel, { target: document.body }) as Record<string, unknown>;
	await settle();
	expect(said()).toBeUndefined();
});
