/* When tiles may be put into a wall, for whoever is looking at it. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync } from 'svelte';

const shown = vi.hoisted(() => ({ state: {} as Record<string, unknown> }));
vi.mock('$app/state', () => ({
	page: {
		get state() {
			return shown.state;
		}
	}
}));

import { gridAutoplay } from '$lib/grid/autoplay.svelte';
import { PREVIEW_HOLDS_MS, Reader } from './wall-reader.svelte';

let stop: () => void = () => {};
let box: HTMLElement;
const preview = $state({ hovered: null as string | null, ready: true });
const at = $state({ top: 0, picking: false });

function reader(): Reader {
	const rows = [100, 100, 100].map((height) => ({ height, tiles: [], filled: true }));
	const parts = {
		grid: { rows, above: 0, caption: 0, gutter: 10 },
		shown: {
			box,
			get top() {
				return at.top;
			},
			follow: vi.fn()
		},
		media: () => ({
			hovered: preview.hovered,
			playing: () => true,
			previews: { urlFor: () => (preview.ready ? 'blob:clip' : undefined) }
		}),
		picking: () => at.picking
	};
	let made: Reader | null = null;
	stop = $effect.root(() => {
		made = new Reader(parts as unknown as ConstructorParameters<typeof Reader>[0]);
	});
	flushSync();
	return made as unknown as Reader;
}

beforeEach(() => {
	vi.useFakeTimers();
	box = document.body.appendChild(document.createElement('div'));
});

afterEach(() => {
	stop();
	box.remove();
	Object.assign(preview, { hovered: null, ready: true });
	Object.assign(at, { top: 0, picking: false });
	gridAutoplay.mode = 'hover';
	vi.useRealTimers();
});

const pointer = (type: string, on: EventTarget, buttons = 1) =>
	on.dispatchEvent(new MouseEvent(type, { bubbles: true, buttons }));

describe('a pointer', () => {
	it('holds tiles still from its press until it lets go, wherever that is', () => {
		const one = reader();
		expect(one.still).toBe(true);
		pointer('pointerdown', box);
		expect(one.still).toBe(false);
		pointer('pointermove', window);
		expect(one.still).toBe(false);
		pointer('pointerup', window);
		expect(one.still).toBe(true);

		pointer('pointerdown', box);
		pointer('pointermove', window, 0);
		expect(one.still, 'a press let go outside the window held for good').toBe(true);
	});

	it('holds them through a drag, which ends its press as it begins', () => {
		const one = reader();
		pointer('pointerdown', box);
		pointer('dragstart', box);
		pointer('pointercancel', window);
		expect(one.still).toBe(false);
		pointer('dragend', window);
		expect(one.still).toBe(true);
	});
});

describe('a preview playing under the pointer', () => {
	it('holds what waits for ten seconds at most, and again on the next tile', () => {
		const one = reader();
		preview.hovered = 'a';
		flushSync();
		expect(one.still).toBe(false);
		vi.advanceTimersByTime(60_000);
		expect(one.still, 'the wait ran with nothing waiting').toBe(false);

		one.left(false);
		flushSync();
		vi.advanceTimersByTime(PREVIEW_HOLDS_MS - 1);
		expect(one.still).toBe(false);
		vi.advanceTimersByTime(1);
		expect(one.still, 'a pointer left on a tile kept new files out').toBe(true);

		preview.hovered = 'b';
		flushSync();
		expect(one.still).toBe(false);
		preview.hovered = null;
		flushSync();
		expect(one.still).toBe(true);
	});

	it('holds nothing before its clip has come, nor where every preview on screen plays', () => {
		const one = reader();
		preview.hovered = 'a';
		preview.ready = false;
		expect(one.still).toBe(true);
		preview.ready = true;
		expect(one.still).toBe(false);
		gridAutoplay.mode = 'visible';
		expect(one.still, 'a wall playing everything would never take a file').toBe(true);
	});
});

describe('how far down somebody is', () => {
	it('is the first row on screen, and the top while half of the first row shows', () => {
		const one = reader();
		for (const [top, row] of [
			[-40, 0],
			[49, 0],
			[51, 1],
			[209, 1],
			[211, 2],
			[900, 2]
		]) {
			at.top = top;
			expect([top, one.row()]).toEqual([top, row]);
		}
	});
});

describe('files that would push off what is picked', () => {
	it('wait for the pick to end', () => {
		const one = reader();
		one.left(true);
		expect(one.tooMany, 'nothing was picked').toBe(false);
		at.picking = true;
		one.left(true);
		expect(one.tooMany).toBe(true);
		at.picking = false;
		flushSync();
		expect(one.tooMany).toBe(false);
	});
});
