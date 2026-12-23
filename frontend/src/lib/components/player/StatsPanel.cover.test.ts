/* Stats that did not reach the clipboard are never said to be copied. */
import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import StatsPanel from './StatsPanel.svelte';

const mocks = vi.hoisted(() => ({ copy: vi.fn(), show: vi.fn() }));

vi.mock('$lib/shell/clipboard', () => ({ copyText: mocks.copy }));
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: mocks.show } }));

let drawn: Record<string, unknown> | null = null;

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	document.body.innerHTML = '';
	vi.resetAllMocks();
});

it('says so, and leaves the press as it was', async () => {
	mocks.copy.mockResolvedValue(false);
	drawn = mount(StatsPanel, {
		target: document.body,
		props: { position: 3, duration: 9 }
	}) as Record<string, unknown>;
	flushSync();
	const press = document.querySelector<HTMLButtonElement>('[aria-label="Copy these stats"]')!;
	const before = press.innerHTML;

	press.click();
	for (let turn = 0; turn < 6; turn += 1) await tick();
	flushSync();

	expect(mocks.show.mock.calls).toEqual([["Sift couldn't copy the stats", { tone: 'error' }]]);
	expect(press.innerHTML).toBe(before);
});
