/*
 * Choosing a moment of a clip as the picture: the frame shown while the slider moves, the frame
 * handed over, and a clip whose strip of frames has not been built.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

const get = vi.hoisted(() => vi.fn());
vi.mock('$lib/api/client', () => ({
	api: { get, post: vi.fn(), put: vi.fn(), del: vi.fn() },
	ApiError: class extends Error {}
}));

import PickPicture from './PickPicture.svelte';
import { words } from '$lib/design/testing.svelte';

/* Ten frames of a ninety second clip, five to a row, each 320 by 180 in the strip. */
const STRIP = {
	columns: 5,
	rows: 2,
	frames: 10,
	tile_width: 320,
	tile_height: 180,
	interval_ms: 9_000
};
const STILL = '/api/assets/v1/thumb';

let host: HTMLElement;
let mounted: Record<string, unknown> | null = null;
const onpick = vi.fn(async (_id: string, _at: number | null, _frame: unknown) => {});

beforeEach(() => {
	onpick.mockClear();
	// The stage is drawn as wide as its box, which nothing lays out here.
	vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockReturnValue(640);
	host = document.body.appendChild(document.createElement('div'));
});

afterEach(() => {
	if (mounted) void unmount(mounted);
	mounted = null;
	document.body.innerHTML = '';
	vi.restoreAllMocks();
});

async function eventually(check: () => void) {
	await vi.waitFor(() => {
		flushSync();
		check();
	});
}

const one = <T extends Element>(selector: string) => document.querySelector<T>(selector)!;
const button = (label: string) =>
	[...document.querySelectorAll('button')].find(
		(each) => (each.getAttribute('aria-label') ?? words(each)) === label
	)!;

/** Open the chooser on one clip and press it. */
async function pressClip(sprite: object | null) {
	get.mockImplementation(async (path: string) =>
		path === '/assets'
			? { items: [{ id: 'v1', media_type: 'video', duration_ms: 90_000 }] }
			: { sprite, art: 'token' }
	);
	mounted = mount(PickPicture, {
		target: host,
		props: { open: true, name: 'Nadia Vance', query: {}, onpick }
	});
	await eventually(() => expect(button('Use this as the picture')).toBeDefined());
	button('Use this as the picture').click();
	await eventually(() => expect(one('input[type="range"]')).not.toBeNull());
}

function loads(image: HTMLImageElement, width: number, height: number) {
	Object.defineProperty(image, 'naturalWidth', { configurable: true, value: width });
	Object.defineProperty(image, 'naturalHeight', { configurable: true, value: height });
	image.dispatchEvent(new Event('load'));
	flushSync();
}

function slideTo(ms: number) {
	const slider = one<HTMLInputElement>('input[type="range"]');
	slider.value = String(ms);
	slider.dispatchEvent(new Event('input', { bubbles: true }));
	flushSync();
}

const press = (label: string) => {
	button(label).click();
	flushSync();
};

describe('a clip with its strip of frames', () => {
	it("shows the file's own picture until the slider moves, then the frame at that moment", async () => {
		await pressClip(STRIP);
		loads(one('img.strip'), 1600, 360);
		expect(one('img.still').getAttribute('src')).toContain(STILL);
		expect(one('figure.frame')).toBeNull();

		// The seventh frame: the second one of the second row.
		slideTo(60_000);

		const frame = one<HTMLElement>('figure.frame');
		expect(one('img.still')).toBeNull();
		expect(frame.style.backgroundPosition).toBe('-320px -180px');
		expect([frame.style.width, frame.style.height]).toEqual(['320px', '180px']);
		expect(frame.style.backgroundImage).toContain('/api/assets/v1/');
		expect(words(one('.at'))).toBe('1:00 of 1:30');
	});

	it('frames that very moment, and hands it over with the window left as it was', async () => {
		await pressClip(STRIP);
		loads(one('img.strip'), 1600, 360);
		slideTo(60_000);
		press('Choose this frame');

		const tile = one<HTMLElement>('figure.tile');
		const [width, height] = [parseFloat(tile.style.width), parseFloat(tile.style.height)];
		expect(width).toBeGreaterThan(0);
		expect(width / height).toBeCloseTo(16 / 9, 1);
		const [across, down] = tile.style.backgroundPosition.split(' ').map(parseFloat);
		expect([Math.round(-across / width), Math.round(-down / height)]).toEqual([1, 1]);

		press('Choose this picture');
		await eventually(() => expect(onpick).toHaveBeenCalledWith('v1', 60_000, null));
	});

	it('hands over the part framed when the window is moved', async () => {
		await pressClip(STRIP);
		loads(one('img.strip'), 1600, 360);
		slideTo(60_000);
		press('Choose this frame');
		one('[data-grip="e"]').dispatchEvent(
			new KeyboardEvent('keydown', { key: 'ArrowLeft', shiftKey: true, bubbles: true })
		);
		flushSync();
		press('Choose this picture');

		await eventually(() => expect(onpick).toHaveBeenCalledTimes(1));
		const [id, at, frame] = onpick.mock.calls[0] as [string, number, { w: number; h: number }];
		expect([id, at]).toEqual(['v1', 60_000]);
		expect((frame.w * (16 / 9)) / frame.h).toBeCloseTo(3 / 4, 3);
		expect(frame.h).toBeLessThan(1);
	});
});

describe('a clip whose strip has not been built', () => {
	it('says so once the slider moves, and still takes the moment', async () => {
		await pressClip(null);
		expect(one('img.strip')).toBeNull();
		slideTo(30_000);
		expect(words(one('.moment'))).toContain(
			"Sift hasn't generated the pictures along this video yet. You can still choose a moment by its time."
		);

		press('Choose this frame');
		// There is no frame of that moment to draw, so the file's own picture is framed.
		expect(one('img.measure').getAttribute('src')).toContain(STILL);
		loads(one('img.measure'), 1600, 900);
		press('Choose this picture');

		await eventually(() => expect(onpick).toHaveBeenCalledWith('v1', 30_000, null));
	});

	it('does the same while the strip is still arriving', async () => {
		await pressClip(STRIP);
		slideTo(30_000);

		expect(one('figure.frame')).toBeNull();
		press('Choose this frame');
		expect(one('figure.tile')).toBeNull();
		expect(one('img.measure').getAttribute('src')).toContain(STILL);
	});
});
