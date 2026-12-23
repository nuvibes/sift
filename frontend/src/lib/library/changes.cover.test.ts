// SPDX-License-Identifier: AGPL-3.0-or-later
/* A paced read that fails, the files that just left, and the rows a newcomer moves down. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount, type Component } from 'svelte';

import {
	filesGone,
	HeldNewcomers,
	onFilesGone,
	RE_ASKED_EVERY_MS,
	WalkingPace
} from './changes.svelte';

beforeEach(() => {
	vi.useFakeTimers();
});
afterEach(() => {
	vi.useRealTimers();
	document.body.innerHTML = '';
});

it('reads again at the end of the window after a read that failed', async () => {
	const read = vi.fn<() => Promise<void>>().mockRejectedValueOnce(new Error('no'));
	read.mockResolvedValue(undefined);
	const pace = new WalkingPace(read);
	pace.bell();
	await vi.advanceTimersByTimeAsync(0);
	pace.bell();
	await vi.advanceTimersByTimeAsync(RE_ASKED_EVERY_MS - 1);
	expect(read).toHaveBeenCalledTimes(1);
	await vi.advanceTimersByTimeAsync(1);
	expect(read).toHaveBeenCalledTimes(2);
	pace.stop();
});

it('tells a list which files left since it was drawn, and nothing of those before', () => {
	const apply = vi.fn();
	filesGone.left(['old']);
	const list = mount((() => onFilesGone(apply)) as unknown as Component, {
		target: document.body
	});
	flushSync();
	expect(apply).not.toHaveBeenCalled();
	filesGone.left(['a', 'b']);
	flushSync();
	expect(apply.mock.calls).toEqual([[['a', 'b']]]);

	void unmount(list);
	flushSync();
	filesGone.left(['c']);
	flushSync();
	expect(apply).toHaveBeenCalledTimes(1);
});

it('slides the rows a newcomer moved from where they were, and leaves the rest alone', async () => {
	const wall = document.body.appendChild(document.createElement('div'));
	const row = (tops: number[]) => {
		const one = wall.appendChild(document.createElement('div'));
		let at = 0;
		one.getBoundingClientRect = () =>
			new DOMRect(0, tops[Math.min(at++, tops.length - 1)], 300, 100);
		return { one, animate: vi.spyOn(one, 'animate') };
	};
	const moved = row([0, 100]);
	const still = row([200, 200]);
	const removed = row([300, 400]);
	const held = new HeldNewcomers<{ id: string }>();
	const stop = held.watch(wall);
	held.take([{ id: 'a' }], false);
	removed.one.remove();
	await tick();
	expect(moved.animate).toHaveBeenCalledWith(
		[{ transform: 'translate(0px, -100px)' }, { transform: 'none' }],
		expect.objectContaining({ duration: expect.any(Number) })
	);
	expect(still.animate).not.toHaveBeenCalled();
	expect(removed.animate).not.toHaveBeenCalled();
	stop();
});
