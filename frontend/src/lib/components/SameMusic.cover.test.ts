/* The strip of files sharing a song under the pointer: its arrows, there only while there is more
 * that way, and the clip of a video pointed at. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import SameMusic from './SameMusic.svelte';
import type { SameMusicFile } from '$lib/player/music';

const mocks = vi.hoisted(() => ({ sameMusicOf: vi.fn() }));

vi.mock('$lib/player/music', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/player/music')>()),
	sameMusicOf: mocks.sameMusicOf
}));

function file(id: string, media_type: SameMusicFile['media_type'] = 'video'): SameMusicFile {
	return {
		id,
		media_type,
		width: 1920,
		height: 1080,
		unreachable: false,
		duration_ms: 1000,
		art: `${id}-token`,
		name: `${id}.mp4`
	};
}

/* Four tiles of 200 in a strip 300 wide: the end is at 500, three moves away. */
const TILE = 200;
const WIDE = 800;
const BOX = 300;

let asked: string[] = [];
let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

beforeEach(() => {
	asked = [];
	vi.spyOn(Element.prototype, 'scrollWidth', 'get').mockReturnValue(WIDE);
	vi.spyOn(Element.prototype, 'clientWidth', 'get').mockReturnValue(BOX);
	vi.spyOn(HTMLElement.prototype, 'offsetWidth', 'get').mockReturnValue(TILE);
	/* A clip answered "not ok" keeps this out of the blob machinery. */
	vi.stubGlobal('fetch', async (address: RequestInfo | URL) => {
		asked.push(String(address));
		return { ok: false } as Response;
	});
	mocks.sameMusicOf.mockResolvedValue({
		files: [file('a'), file('b'), file('c'), file('still', 'image')],
		count: 4
	});
	host = document.createElement('div');
	document.body.append(host);
});

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	host.remove();
	vi.useRealTimers();
	vi.unstubAllGlobals();
	vi.restoreAllMocks();
	vi.resetAllMocks();
});

async function shown() {
	drawn = mount(SameMusic, { target: host, props: { id: 'asset-1' } }) as Record<string, unknown>;
	flushSync();
	await vi.waitFor(() => {
		flushSync();
		expect(host.querySelectorAll('ul li')).toHaveLength(4);
	});
	flushSync();
}

function arrow(label: string): HTMLButtonElement | null {
	return host.querySelector<HTMLButtonElement>(`button[aria-label="${label}"]`);
}

function strip(): HTMLElement {
	return host.querySelector<HTMLElement>('.strip [data-scroll-area-viewport]')!;
}

function pointer(on: Element | null, type: string) {
	// Entering and leaving do not bubble in a browser; a press does.
	on?.dispatchEvent(
		new PointerEvent(type, { bubbles: type === 'pointerdown' || type === 'pointerup' })
	);
	flushSync();
}

describe('the arrows of the strip', () => {
	it('offers only the way there is more, and brings one tile in on a press', async () => {
		await shown();
		expect(arrow('Earlier files')).toBeNull();

		vi.useFakeTimers();
		pointer(arrow('Later files'), 'pointerdown');
		pointer(arrow('Later files'), 'pointerup');
		await vi.advanceTimersByTimeAsync(5000);
		flushSync();

		expect(strip().scrollLeft).toBe(TILE);
		expect(arrow('Earlier files')).not.toBeNull();
	});

	it('runs on while the pointer rests on it, and stops when the pointer leaves', async () => {
		await shown();
		vi.useFakeTimers();

		pointer(arrow('Later files'), 'pointerenter');
		expect(strip().scrollLeft).toBe(TILE);
		await vi.advanceTimersByTimeAsync(200);
		expect(strip().scrollLeft).toBe(2 * TILE);

		pointer(arrow('Later files'), 'pointerleave');
		await vi.advanceTimersByTimeAsync(5000);
		expect(strip().scrollLeft).toBe(2 * TILE);
	});

	it('moves one tile at once on a click, which is all a keyboard sends', async () => {
		await shown();
		vi.useFakeTimers();

		arrow('Later files')?.click();
		flushSync();

		expect(strip().scrollLeft).toBe(TILE);
	});

	it('takes the arrow away at the end, and the other one leads back to the start', async () => {
		await shown();
		vi.useFakeTimers();

		pointer(arrow('Later files'), 'pointerenter');
		await vi.advanceTimersByTimeAsync(5000);
		flushSync();
		expect(arrow('Later files')).toBeNull();

		pointer(arrow('Earlier files'), 'pointerenter');
		await vi.advanceTimersByTimeAsync(5000);
		flushSync();
		expect(arrow('Earlier files')).toBeNull();
		expect(arrow('Later files')).not.toBeNull();
	});
});

describe('the pointer on a tile', () => {
	function tile(id: string): Element | null {
		return host
			.querySelectorAll('ul li')
			[['a', 'b', 'c', 'still'].indexOf(id)].querySelector('button');
	}

	it('asks for the clip of a video, at the address that names its picture', async () => {
		await shown();

		pointer(tile('b'), 'pointerenter');

		await vi.waitFor(() => expect(asked).toContain('/api/assets/b/preview?v=b-token'));
	});

	it('asks for nothing over a photograph, which has no clip', async () => {
		await shown();

		pointer(tile('still'), 'pointerenter');
		pointer(tile('a'), 'pointerenter');

		await vi.waitFor(() => expect(asked).toEqual(['/api/assets/a/preview?v=a-token']));
	});
});
