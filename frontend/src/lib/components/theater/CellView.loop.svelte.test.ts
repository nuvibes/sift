/* A cell's element inside a loop: it goes back to the start at the end, and starting again is from
 * the start of the stretch, not the top of the file. */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

vi.mock('$lib/player/playback', async () => {
	const real = await vi.importActual<typeof import('$lib/player/playback')>('$lib/player/playback');
	return { ...real, attach: () => ({ detach: () => {} }) };
});

vi.mock('$lib/api/client', () => ({
	api: { get: vi.fn(async () => ({ items: [], total: 0 })), post: vi.fn(async () => ({})) }
}));

import CellView from './CellView.svelte';
import type { Cell, Playable } from '$lib/theater/cell.svelte';
import { Wall } from '$lib/theater/wall.svelte';

const PLAN = {
	route: 'direct' as const,
	reason: '',
	copy_kind: null,
	url: '/api/assets/a/stream',
	scale_height: null,
	projected_realtime: null,
	streamable: true,
	duration_ms: 60_000,
	resume_ms: null,
	view_at_ms: 2000,
	qualities: [],
	unreadable: null,
	scan_queued: false
};

let host: HTMLElement;
let running: Record<string, unknown>;
let play: ReturnType<typeof vi.spyOn>;

function show(): { cell: Cell; video: HTMLVideoElement } {
	const wall = new Wall();
	const cell = wall.all[0];
	cell.playing = { id: 'a', media_type: 'video', duration_ms: 60_000 } as Playable;
	cell.plan = PLAN;
	cell.state = 'ready';
	host = document.createElement('div');
	document.body.append(host);
	running = mount(CellView, {
		target: host,
		props: {
			wall,
			cell,
			index: 0,
			marksUp: true,
			chromeUp: true,
			numbered: true,
			onpick: () => {},
			onfullscreen: () => {},
			place: '1 / 1 / span 1 / span 1'
		}
	});
	flushSync();
	return { cell, video: host.querySelector('video') as HTMLVideoElement };
}

beforeEach(() => {
	play = vi.spyOn(HTMLMediaElement.prototype, 'play').mockResolvedValue(undefined);
});

afterEach(() => {
	if (running) void unmount(running);
	host?.remove();
	vi.restoreAllMocks();
});

describe('a cell inside a loop', () => {
	it("goes back to the loop's start once the element reaches its end", () => {
		const { cell, video } = show();
		cell.loop.arm('a', 5, 9);

		video.currentTime = 8;
		video.dispatchEvent(new Event('timeupdate'));
		expect(video.currentTime, 'it went back before the end').toBe(8);

		video.currentTime = 9.2;
		video.dispatchEvent(new Event('timeupdate'));
		expect(video.currentTime).toBe(5);
	});

	it('is left alone by a loop marked on another file', () => {
		const { cell, video } = show();
		cell.loop.arm('another', 5, 9);

		video.currentTime = 30;
		video.dispatchEvent(new Event('timeupdate'));

		expect(video.currentTime).toBe(30);
	});

	it("starts again at the loop's start, and at the top with no loop", () => {
		const { cell, video } = show();
		play.mockClear();

		video.currentTime = 40;
		cell.replay?.();
		expect(video.currentTime).toBe(0);

		cell.loop.arm('a', 5, 9);
		video.currentTime = 60;
		cell.replay?.();
		expect(video.currentTime).toBe(5);
		expect(cell.position).toBe(5);
		expect(play, 'an ended element is paused, so it has to be started').toHaveBeenCalledTimes(2);
	});
});
