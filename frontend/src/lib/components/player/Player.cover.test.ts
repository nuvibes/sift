/*
 * The player's answers off the ordinary path: a file the browser refuses, an ask that failed, the
 * sizes, a saved loop, a random file, and the presses made for it by a frame around it.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount, type ComponentProps } from 'svelte';
import type { PlaybackPlan } from '$lib/player/playback';

type Fail = (message: string) => void;

const planFor = vi.fn<(id: string) => Promise<PlaybackPlan>>();
const planForWithout =
	vi.fn<(id: string, codec: string | null | undefined) => Promise<PlaybackPlan>>();
const attach =
	vi.fn<(video: HTMLVideoElement, plan: PlaybackPlan, fail: Fail) => { detach: () => void }>();

vi.mock('$lib/player/playback', async () => {
	const real = await vi.importActual<typeof import('$lib/player/playback')>('$lib/player/playback');
	return {
		...real,
		planFor: (id: string) => planFor(id),
		planForWithout: (id: string, codec: string | null | undefined) => planForWithout(id, codec),
		attach: (video: HTMLVideoElement, plan: PlaybackPlan, fail: Fail) => attach(video, plan, fail)
	};
});

const get = vi.fn<(path: string, options?: unknown) => Promise<unknown>>();
const post = vi.fn<(path: string, options?: unknown) => Promise<unknown>>();

vi.mock('$lib/api/client', () => ({
	ApiError: class ApiError extends Error {},
	api: {
		get: (path: string, options?: unknown) => get(path, options),
		post: (path: string, options?: unknown) => post(path, options),
		put: vi.fn(async () => ({}))
	}
}));

vi.mock('$lib/settings-ui/settings', () => ({
	fetchSettingValues: vi.fn(async () => new Map<string, unknown>()),
	saveSettings: vi.fn(async () => {}),
	onSettingsSaved: vi.fn()
}));

import Player from './Player.svelte';
import PlayerHarness from './PlayerHarness.svelte';
import { saveSettings } from '$lib/settings-ui/settings';
import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import { MUTED_KEY } from '$lib/player/playback';
import { abLoop } from '$lib/player/loop.svelte';
import { loudness } from '$lib/player/loudness.svelte';
import { toasts } from '$lib/shell/toasts.svelte';
import { commanded } from '$lib/shell/shortcuts';
import { fileFacts } from '$lib/design/testing.svelte';

const STREAM = '/api/assets/asset-1/stream';

function plan(over: Partial<PlaybackPlan> = {}): PlaybackPlan {
	return {
		route: 'direct',
		reason: 'plays as it is',
		url: STREAM,
		streamable: true,
		duration_ms: 60_000,
		resume_ms: null,
		...over
	} as PlaybackPlan;
}

const SIZES = [
	{ label: 'Original', detail: null, url: STREAM, route: 'direct', smooth: true },
	{ label: '720p', detail: null, url: `${STREAM}?h=720`, route: 'direct', smooth: true }
] as unknown as PlaybackPlan['qualities'];

let host: HTMLElement;
let player: ReturnType<typeof Player> | null = null;
let level: number;

beforeEach(() => {
	planFor.mockReset().mockImplementation(async () => plan());
	planForWithout.mockReset();
	attach.mockReset().mockImplementation(() => ({ detach: () => {} }));
	get.mockReset().mockImplementation(async () => ({ worth_drawing: false, heat: [] }));
	post.mockReset().mockImplementation(async () => ({}));
	vi.mocked(saveSettings).mockClear();
	level = loudness.level;

	const paused = new WeakMap<HTMLMediaElement, boolean>();
	vi.spyOn(HTMLMediaElement.prototype, 'paused', 'get').mockImplementation(function (
		this: HTMLMediaElement
	) {
		return paused.get(this) ?? true;
	});
	vi.spyOn(HTMLMediaElement.prototype, 'play').mockImplementation(async function (
		this: HTMLMediaElement
	) {
		paused.set(this, false);
		this.dispatchEvent(new Event('play'));
	});
	vi.spyOn(HTMLMediaElement.prototype, 'pause').mockImplementation(function (
		this: HTMLMediaElement
	) {
		paused.set(this, true);
		this.dispatchEvent(new Event('pause'));
	});
	vi.spyOn(HTMLMediaElement.prototype, 'load').mockImplementation(() => {});
});

afterEach(() => {
	if (player) void unmount(player);
	player = null;
	host?.remove();
	for (const stale of document.querySelectorAll('[role="menu"]')) stale.remove();
	for (const toast of toasts.items) toasts.dismiss(toast.id);
	abLoop.clear();
	loudness.set(level);
	loudness.settle();
	vi.restoreAllMocks();
});

/** Every answer already on its way, and what it draws. */
async function settled() {
	for (let turn = 0; turn < 10; turn += 1) await Promise.resolve();
	flushSync();
}

async function open(props: Partial<ComponentProps<typeof Player>> = {}) {
	host = document.body.appendChild(document.createElement('div'));
	player = mount(Player, { target: host, props: { id: 'asset-1', ...props } });
	await settled();
	return player;
}

const video = () => host.querySelector('video') as HTMLVideoElement;
const words = () => (host.textContent ?? '').replace(/\s+/g, ' ');
const button = (label: string) =>
	host.querySelector<HTMLElement>(`[aria-label="${label}"]`)?.closest('button') ?? null;

function press(label: string) {
	const found = button(label);
	expect(found, `no button reads ${label}`).not.toBeNull();
	found!.click();
	flushSync();
}

function announceLength(seconds: number) {
	Object.defineProperty(video(), 'duration', { configurable: true, value: seconds });
	video().dispatchEvent(new Event('loadedmetadata'));
	flushSync();
}

function markedFrom(from: number, to: number) {
	abLoop.arm('asset-1', from, to);
	flushSync();
}

const lastToast = () => {
	const last = toasts.items[toasts.items.length - 1];
	return last ? { text: last.message, tone: last.tone } : null;
};

describe('a file the browser refuses after saying it could play it', () => {
	const REFUSED = "Your browser tried to play this file and couldn't.";

	async function refuse() {
		attach.mock.calls[attach.mock.calls.length - 1][2](REFUSED);
		await settled();
	}

	it('is asked for again without its codec, and the converted plan is played', async () => {
		const onplan = vi.fn();
		const converted = plan({ route: 'transcode', url: '/hls' });
		planForWithout.mockResolvedValue(converted);
		await open({ onplan, file: fileFacts({ vcodec: 'hevc' }) });

		await refuse();

		expect(planForWithout).toHaveBeenCalledWith('asset-1', 'hevc');
		expect(attach.mock.calls[1][1]).toEqual(converted);
		expect(onplan).toHaveBeenLastCalledWith(converted);
		expect(words()).not.toContain(REFUSED);
	});

	it('says why once the converted one stops as well, without asking a third time', async () => {
		planForWithout.mockResolvedValue(plan({ route: 'transcode', url: '/hls' }));
		await open();
		await refuse();

		await refuse();

		expect(words()).toContain(REFUSED);
		expect(planForWithout).toHaveBeenCalledTimes(1);
	});

	it('says why when the server has nothing else to offer', async () => {
		planForWithout.mockResolvedValue(plan());
		await open();
		await refuse();

		expect(words()).toContain(REFUSED);
		expect(attach).toHaveBeenCalledTimes(1);
	});

	it('says why when the second ask fails', async () => {
		planForWithout.mockRejectedValue(new Error('down'));
		await open();
		await refuse();

		expect(words()).toContain(REFUSED);
	});
});

describe('a file that is not playing yet', () => {
	it('is asked for again on Try again, and plays', async () => {
		planFor.mockRejectedValueOnce(new Error('down'));
		await open();
		expect(words()).toContain("Sift couldn't start this file.");
		expect(video()).toBeNull();

		[...host.querySelectorAll('button')]
			.find((one) => one.textContent?.includes('Try again'))!
			.click();
		await settled();

		expect(words()).not.toContain("Sift couldn't start this file.");
		expect(video()).not.toBeNull();
	});

	it('is tried on Play anyway where Sift expects it to stall', async () => {
		planFor.mockResolvedValue(plan({ streamable: false, reason: 'Too slow to convert.' }));
		await open();
		expect(words()).toContain('Too slow to convert.');
		expect(attach).not.toHaveBeenCalled();

		[...host.querySelectorAll('button')]
			.find((one) => one.textContent?.includes('Play anyway'))!
			.click();
		flushSync();

		expect(words()).not.toContain('Too slow to convert.');
		expect(attach).toHaveBeenCalledTimes(1);
	});
});

describe('where a clip opens', () => {
	it('stays paused when opened held, and still asks for the replay curve', async () => {
		await open({ startPaused: true });
		announceLength(60);

		expect(video().paused).toBe(true);
		expect(get).toHaveBeenCalledWith('/assets/asset-1/replays', undefined);
	});

	it.each([
		{ ms: 12_000, lands: 12 },
		{ ms: 900_000, lands: 60 },
		{ ms: -5, lands: 0 }
	])('goes to the moment asked for, inside the clip: $ms ms', async ({ ms, lands }) => {
		await open({ seekTo: { ms } });
		video().currentTime = 5;
		announceLength(60);

		expect(video().currentTime).toBe(lands);
	});
});

describe('a frame drawing its own controls', () => {
	it('plays and pauses, jumps, and turns the sound off and on', async () => {
		const drawn = await open({ startPaused: true });
		announceLength(60);

		drawn.togglePlayback();
		expect(drawn.isPaused()).toBe(false);
		drawn.togglePlayback();
		expect(drawn.isPaused()).toBe(true);

		video().currentTime = 20;
		drawn.jumpBy(15);
		expect(video().currentTime).toBe(35);
		drawn.jumpBy(-100);
		expect(video().currentTime).toBe(0);

		drawn.toggleSound();
		expect(drawn.isMuted()).toBe(true);
		expect(video().muted).toBe(true);
		expect(saveSettings).toHaveBeenLastCalledWith({ [MUTED_KEY]: true });
		drawn.toggleSound();
		expect(drawn.isMuted()).toBe(false);
	});

	it("knows the picture's shape only once its header is read", async () => {
		const drawn = await open();
		expect(drawn.pictureSize()).toBeNull();

		Object.defineProperty(video(), 'videoWidth', { value: 1920 });
		Object.defineProperty(video(), 'videoHeight', { value: 1080 });
		expect(drawn.pictureSize()).toEqual({ width: 1920, height: 1080 });
	});
});

describe('a magnified picture', () => {
	it('stops following a finger the system has taken away', async () => {
		host = document.body.appendChild(document.createElement('div'));
		const drawn = mount(PlayerHarness, { target: host, props: { id: 'asset-1' } });
		try {
			await settled();
			Object.defineProperty(document, 'fullscreenElement', {
				configurable: true,
				value: host.querySelector('.stage')
			});
			document.dispatchEvent(new Event('fullscreenchange'));
			flushSync();
			video().dispatchEvent(
				new WheelEvent('wheel', { deltaY: -300, bubbles: true, cancelable: true })
			);
			const point = (kind: string, clientX: number) => {
				video().dispatchEvent(new PointerEvent(kind, { button: 0, clientX, bubbles: true }));
				flushSync();
			};

			point('pointerdown', 0);
			point('pointermove', 40);
			const held = video().style.translate;
			expect(parseFloat(held)).toBe(40);
			point('pointercancel', 40);
			point('pointermove', 90);

			expect(video().style.translate).toBe(held);
		} finally {
			void unmount(drawn);
			Reflect.deleteProperty(document, 'fullscreenElement');
		}
	});
});

describe("a phone's double tap", () => {
	it('skips ten seconds the way of the side tapped, and says so on the picture', async () => {
		phoneWidth.yes = true;
		host = document.body.appendChild(document.createElement('div'));
		const drawn = mount(PlayerHarness, { target: host, props: { id: 'asset-1' } });
		try {
			await settled();
			announceLength(60);
			video().currentTime = 30;
			const tapTwice = (share: number) => {
				const clientX = window.innerWidth * share;
				for (let tap = 0; tap < 2; tap += 1) {
					video().dispatchEvent(
						new PointerEvent('pointerdown', { pointerType: 'touch', clientX, bubbles: true })
					);
					video().dispatchEvent(new MouseEvent('click', { clientX, bubbles: true }));
				}
				flushSync();
			};
			const said = (words: string) =>
				host.querySelector(`.key-echoes [role="status"][aria-label="${words}"]`);

			tapTwice(0.9);
			expect(video().currentTime).toBe(40);
			expect(said('Forward +10s')).not.toBeNull();

			tapTwice(0.1);
			expect(video().currentTime).toBe(30);
			expect(said('Back -10s')).not.toBeNull();
		} finally {
			void unmount(drawn);
			phoneWidth.yes = false;
		}
	});
});

describe('the bar', () => {
	it('sets the volume from its slider, on the picture as well', async () => {
		await open();
		const slider = host.querySelector<HTMLInputElement>('input[aria-label="Volume"]')!;
		slider.value = '35';
		slider.dispatchEvent(new Event('input', { bubbles: true }));
		flushSync();

		expect(loudness.level).toBe(35);
		expect(video().volume).toBeCloseTo(0.35);
	});

	it("moves a loop's end from its marker, never past the end of the clip", async () => {
		await open();
		announceLength(60);
		markedFrom(10, 59.5);
		const marker = host.querySelector<HTMLElement>('.marker.end')!;
		const arrow = (key: string) => {
			marker.dispatchEvent(new KeyboardEvent('keydown', { key, bubbles: true, cancelable: true }));
			flushSync();
		};

		arrow('ArrowRight');
		expect(abLoop.b).toBe(60);
		arrow('ArrowLeft');
		expect(abLoop.b).toBe(59);
		expect(abLoop.a).toBe(10);
	});
});

describe('the size it is watched at', () => {
	it('is changed from the phone where the picture stands, and reported back', async () => {
		planFor.mockResolvedValue(plan({ qualities: SIZES }));
		const offered = (await open({ startPaused: true })).remote();
		announceLength(60);
		video().currentTime = 20;
		expect(offered.state()).toMatchObject({ qualities: ['Original', '720p'], quality: 0 });

		expect(commanded(offered.actions, 'player.quality', 1)).toBe(true);
		flushSync();

		expect(offered.state().quality).toBe(1);
		expect(video().getAttribute('src')).toBe(`${STREAM}?h=720`);
		video().currentTime = 0;
		announceLength(60);
		expect(video().currentTime).toBe(20);
	});

	it('says why when the chosen size cannot be played', async () => {
		planFor.mockResolvedValue(plan({ qualities: SIZES }));
		const offered = (await open()).remote();
		commanded(offered.actions, 'player.quality', 1);

		video().dispatchEvent(new Event('error'));
		flushSync();

		expect(words()).toContain('This file stopped before it could play.');
	});
});

describe('keeping a piece of the clip', () => {
	const allowed = async (path: string) => (path.endsWith('/preflight') ? { allowed: true } : {});

	it('saves the marked stretch as a Loop, from the drawer', async () => {
		post.mockImplementation(allowed);
		await open();
		announceLength(60);
		markedFrom(10, 14.5);
		press('More controls');

		press('Save as Loop');
		expect(button('Saving the Loop')?.disabled).toBe(true);
		await settled();

		expect(post).toHaveBeenCalledWith('/assets/asset-1/edit', {
			body: {
				steps: [{ operation: 'clip', start_ms: 10_000, duration_ms: 4500 }],
				as_loop: true
			}
		});
		expect(lastToast()).toEqual({
			text: 'Saving the part you marked as a Loop',
			tone: 'success'
		});
		expect(button('Save as Loop')?.disabled).toBe(false);
	});

	it("says the server's own reason when it will not save the loop", async () => {
		post.mockImplementation(async (path) =>
			path.endsWith('/preflight') ? { allowed: false, reason: 'The disk is full.' } : {}
		);
		const offered = (await open()).remote();
		announceLength(60);
		markedFrom(10, 14);

		expect(commanded(offered.actions, 'player.saveLoop', null)).toBe(true);
		await settled();

		expect(lastToast()).toEqual({ text: 'The disk is full', tone: 'error' });
		expect(post).not.toHaveBeenCalledWith('/assets/asset-1/edit', expect.anything());
	});

	it('clips the seconds behind the playhead when the phone asks', async () => {
		post.mockImplementation(allowed);
		const offered = (await open()).remote();
		announceLength(60);
		video().currentTime = 30;

		expect(commanded(offered.actions, 'player.clip', 10)).toBe(true);
		await settled();

		expect(post).toHaveBeenCalledWith('/assets/asset-1/edit', {
			body: {
				steps: [{ operation: 'clip', start_ms: 20_000, duration_ms: 10_000 }],
				as_loop: false
			}
		});
	});
});

describe('Randomize', () => {
	it('opens one other file per answer, however often it is pressed', async () => {
		const onopen = vi.fn();
		let answer: (file: unknown) => void = () => {};
		get.mockImplementation((path) =>
			path === '/assets/random'
				? new Promise((settle) => (answer = settle))
				: Promise.resolve({ worth_drawing: false, heat: [] })
		);
		await open({ onopen });
		press('More controls');

		press('Randomize');
		press('Randomize');
		const asks = () => get.mock.calls.filter(([path]) => path === '/assets/random');
		expect(asks()).toEqual([['/assets/random', { query: { avoiding: 'asset-1' } }]]);
		answer({ id: 'asset-2', media_type: 'gif' });
		await settled();
		expect(onopen).toHaveBeenLastCalledWith('asset-2', true);

		press('Randomize');
		answer({ id: 'asset-3', media_type: 'image' });
		await settled();
		expect(onopen).toHaveBeenLastCalledWith('asset-3', false);
	});

	it('says so when there is nothing else, asked from the phone', async () => {
		get.mockImplementation(async (path) => {
			if (path === '/assets/random') throw new Error('none');
			return { worth_drawing: false, heat: [] };
		});
		const onopen = vi.fn();
		const offered = (await open({ onopen })).remote();

		expect(commanded(offered.actions, 'player.random', null)).toBe(true);
		await settled();

		expect(lastToast()?.text).toBe('There are no other files to show');
		expect(onopen).not.toHaveBeenCalled();
	});
});
