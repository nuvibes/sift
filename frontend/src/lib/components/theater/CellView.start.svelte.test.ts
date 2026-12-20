/* A cell reports how long its video took to start, with the sitting's first piece, once. */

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
import { api } from '$lib/api/client';
import { Cell, type Playable } from '$lib/theater/cell.svelte';
import { Wall } from '$lib/theater/wall.svelte';

const PLAN = {
	route: 'direct' as const,
	reason: '',
	copy_kind: null,
	url: '/api/assets/a/stream',
	scale_height: null,
	projected_realtime: null,
	streamable: true,
	duration_ms: 1000,
	resume_ms: null,
	view_at_ms: 2000,
	qualities: [],
	unreadable: null,
	scan_queued: false
};

function playable(id: string): Playable {
	return {
		id,
		media_type: 'video',
		duration_ms: 1000,
		thumb: true,
		width: 1920,
		height: 1080,
		art: null,
		original_filename: null,
		favorite: false,
		rating: null,
		concealed: false
	};
}

let now = 0;
let host: HTMLElement;
let running: Record<string, unknown> | undefined;

function show(file: string): { wall: Wall; cell: Cell } {
	const wall = new Wall();
	wall.paused = false;
	const cell = wall.all[0];
	cell.playing = playable(file);
	cell.plan = PLAN;
	cell.state = 'ready';
	mountOn(wall, cell);
	return { wall, cell };
}

function mountOn(wall: Wall, cell: Cell): void {
	host = document.createElement('div');
	document.body.append(host);
	running = mount(CellView, {
		target: host,
		props: {
			wall,
			cell,
			index: 1,
			marksUp: true,
			chromeUp: true,
			numbered: true,
			onpick: () => {},
			onfullscreen: () => {},
			place: '1 / 1 / span 1 / span 1'
		}
	});
	flushSync();
}

function element(): HTMLVideoElement {
	return host.querySelector('video') as HTMLVideoElement;
}

/** Every view report sent, by its body. */
function reports(): Record<string, unknown>[] {
	return vi
		.mocked(api.post)
		.mock.calls.filter(([path]) => String(path).endsWith('/view'))
		.map(([, options]) => (options as { body: Record<string, unknown> }).body);
}

function close(): void {
	if (running) void unmount(running);
	running = undefined;
	flushSync();
}

beforeEach(() => {
	now = 10_000;
	vi.spyOn(performance, 'now').mockImplementation(() => now);
	vi.spyOn(HTMLMediaElement.prototype, 'play').mockResolvedValue(undefined);
	vi.mocked(api.post).mockClear();
});

afterEach(() => {
	close();
	host?.remove();
	Object.defineProperty(document, 'visibilityState', { value: 'visible', configurable: true });
	vi.restoreAllMocks();
});

describe("a cell's start", () => {
	it('is the poster on screen to playing, sent once with the cell, then never again', () => {
		show('a');
		now += 830;
		element().dispatchEvent(new Event('playing'));
		// A stall and a second `playing` is not a second start.
		now += 5_000;
		element().dispatchEvent(new Event('waiting'));
		element().dispatchEvent(new Event('playing'));
		now += 5_000;
		close();
		expect(reports()).toHaveLength(1);
		expect(reports()[0]).toMatchObject({ started_ms: 830, cell: 2, screen: 'theater' });
	});

	it('rides one piece of a sitting only, though the cell is drawn again', () => {
		const { wall, cell } = show('a');
		now += 830;
		element().dispatchEvent(new Event('playing'));
		now += 5_000;
		// A layout change draws the cell afresh; the file, and so the sitting, stay the same.
		close();
		mountOn(wall, cell);
		now += 300;
		element().dispatchEvent(new Event('playing'));
		now += 5_000;
		close();
		const [first, second] = reports();
		expect(second.sitting).toBe(first.sitting);
		expect(first.started_ms).toBe(830);
		expect(second).not.toHaveProperty('started_ms');
	});

	it('is left out when the tab was hidden between the poster and playing', () => {
		show('a');
		Object.defineProperty(document, 'visibilityState', { value: 'hidden', configurable: true });
		document.dispatchEvent(new Event('visibilitychange'));
		now += 830;
		element().dispatchEvent(new Event('playing'));
		now += 5_000;
		close();
		expect(reports()).toHaveLength(1);
		expect(reports()[0]).not.toHaveProperty('started_ms');
	});

	it('is measured from the file put in the cell, not from when it was planned', () => {
		const { cell } = show('a');
		now += 100;
		element().dispatchEvent(new Event('playing'));
		// The next file was found long ago (`Cell.#ahead`); it reaches the screen only now.
		now += 60_000;
		cell.playing = playable('b');
		flushSync();
		now += 470;
		element().dispatchEvent(new Event('playing'));
		now += 5_000;
		close();
		const started = reports().map((body) => body.started_ms);
		expect(started).toEqual([100, 470]);
	});
});
