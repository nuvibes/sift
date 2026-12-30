/* The player's own window past its first file: the pictures and hidden files it holds, its keys,
 * the controls that wake with the pointer, and a file that is gone. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

vi.mock('$lib/player/playback', async () => {
	const real = await vi.importActual<typeof import('$lib/player/playback')>('$lib/player/playback');
	return {
		...real,
		planFor: async () => ({
			route: 'direct',
			reason: 'plays as it is',
			url: '/api/assets/x/stream',
			streamable: true,
			duration_ms: 30_000,
			resume_ms: null
		}),
		attach: () => ({ detach: () => {} }),
		startAt: () => null
	};
});

const get = vi.hoisted(() => vi.fn<(path: string) => Promise<unknown>>());
const post = vi.hoisted(() => vi.fn<(path: string, sent: { body: object }) => Promise<unknown>>());
vi.mock('$lib/api/client', () => ({
	api: { get, post, put: vi.fn(async () => ({})), del: vi.fn(async () => ({})) },
	isMissing: (error: unknown) => (error as { status?: number } | null)?.status === 404
}));

vi.mock('$lib/settings-ui/settings', () => ({
	fetchSettingValues: vi.fn(
		async () =>
			new Map<string, unknown>([
				['playback.loop_mode', 'loop_all'],
				['playback.dwell_pictures', true]
			])
	),
	saveSettings: vi.fn(async () => {}),
	onSettingsSaved: vi.fn()
}));

vi.mock('$lib/bridge', () => ({
	bridge: { closePopout: vi.fn(async () => true), isDesktop: () => true }
}));

const saveToDevice = vi.hoisted(() => vi.fn<(file: { id: string }) => Promise<void>>());
vi.mock('$lib/capture/copy-out', () => ({ saveToDevice, triggerDownload: vi.fn() }));
const takeShot = vi.hoisted(() => vi.fn(async () => {}));
vi.mock('$lib/player/snapshot', () => ({ takeShot }));

/* The window's line to the page, stood in for: what it is told and what the page answers. */
const line = vi.hoisted(() => ({
	shown: [] as string[],
	handedBack: [] as [string, number, boolean][],
	asked: [] as [string, string][],
	to: null as string | null,
	around: { back: true, forward: true, goesOn: true }
}));
vi.mock('$lib/player/popout-window', () => ({
	PageLink: class {
		showing(asset: string) {
			line.shown.push(asset);
		}
		handBack(asset: string, at: number, paused: boolean) {
			line.handedBack.push([asset, at, paused]);
		}
		async ask(what: string, from: string) {
			line.asked.push([what, from]);
			return { to: line.to, around: line.around };
		}
		close() {}
	}
}));

import PopoutWindow from './PopoutWindow.svelte';
import { bridge } from '$lib/bridge';
import { libraryChanges } from '$lib/library/changes.svelte';
import { dwell } from '$lib/player/dwell.svelte';
import { SKIP_SECONDS } from '$lib/player/skip';
import { toasts } from '$lib/shell/toasts.svelte';

const FILE = 'asset-1';
const NEXT = 'asset-2';

let host: HTMLElement;
let mounted: Record<string, unknown> | null = null;
let files: Record<string, { media_type: string; concealed?: boolean }>;

beforeEach(() => {
	line.shown = [];
	line.handedBack = [];
	line.asked = [];
	line.to = null;
	line.around = { back: true, forward: true, goesOn: true };
	files = { [FILE]: { media_type: 'video' }, [NEXT]: { media_type: 'video' } };
	get.mockReset().mockImplementation(async (path) => {
		const id = path.split('/').pop()!;
		return { id, art: null, sprite: null, concealed: false, ...files[id] };
	});
	post.mockReset().mockResolvedValue({});
	saveToDevice.mockReset().mockResolvedValue();
	vi.mocked(bridge.closePopout).mockClear();
	vi.spyOn(toasts, 'show').mockReturnValue(0);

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
});

afterEach(() => {
	if (mounted) void unmount(mounted);
	mounted = null;
	host?.remove();
	dwell.known = false;
	vi.useRealTimers();
	vi.restoreAllMocks();
});

async function open(props: Partial<{ asset: string; at: number; paused: boolean }> = {}) {
	host = document.body.appendChild(document.createElement('div'));
	mounted = mount(PopoutWindow, {
		target: host,
		props: { asset: FILE, at: 0, paused: false, ...props }
	});
	await vi.waitFor(() => expect(line.asked).toContainEqual(['around', props.asset ?? FILE]));
	await vi.waitFor(() => {
		flushSync();
		expect(host.querySelector('video, img, .veiled')).not.toBeNull();
	});
}

const video = () => host.querySelector('video')!;

async function announceLength(seconds: number) {
	await vi.waitFor(() => {
		flushSync();
		expect(video()).not.toBeNull();
	});
	Object.defineProperty(video(), 'duration', { configurable: true, value: seconds });
	video().dispatchEvent(new Event('loadedmetadata'));
	flushSync();
}

function press(key: string, held: KeyboardEventInit = {}) {
	const event = new KeyboardEvent('keydown', { key, bubbles: true, cancelable: true, ...held });
	window.dispatchEvent(event);
	flushSync();
	return event;
}

const echoed = () => host.querySelector('.key-echo')?.getAttribute('aria-label');
const steps = () => line.asked.filter(([what]) => what !== 'around');

describe('a clip in the window', () => {
	it('starts at the second it was handed at, and is handed back where it had got to', async () => {
		await open({ at: 12 });
		await announceLength(30);
		expect(video().currentTime).toBe(12);
		expect(video().paused).toBe(false);

		video().currentTime = 17;
		video().dispatchEvent(new Event('timeupdate'));
		window.dispatchEvent(new Event('pagehide'));

		expect(line.handedBack).toEqual([[FILE, 17, false]]);
	});

	it('stays paused when it was handed over paused, and says so going back', async () => {
		await open({ at: 12, paused: true });
		await announceLength(30);

		expect(video().paused).toBe(true);
		window.dispatchEvent(new Event('pagehide'));
		expect(line.handedBack).toEqual([[FILE, 12, true]]);
	});

	it('draws the length and the place of the clip on its timeline', async () => {
		await open();
		await announceLength(30);
		video().currentTime = 15;
		video().dispatchEvent(new Event('timeupdate'));
		flushSync();

		const timeline = host.querySelector<HTMLInputElement>('.timeline input[type="range"]')!;
		expect(timeline.max).toBe('30');
		expect(timeline.value).toBe('15');
	});

	it('answers Space and the arrows, and says in the corner what each did', async () => {
		await open();
		await announceLength(30);

		press(' ');
		expect(video().paused).toBe(true);
		expect(echoed()).toBe('Paused');
		press(' ');
		expect(video().paused).toBe(false);
		expect(echoed()).toBe('Playing');

		video().currentTime = 10;
		press('ArrowRight');
		expect(video().currentTime).toBe(10 + SKIP_SECONDS);
		expect(steps()).toEqual([]);
	});

	it('goes on to the file the page answers when it ends', async () => {
		await open();
		await announceLength(30);
		line.to = NEXT;

		video().dispatchEvent(new Event('ended'));

		await vi.waitFor(() => expect(line.shown).toEqual([FILE, NEXT]));
		expect(steps()).toEqual([['on', FILE]]);
	});
});

describe('the step keys', () => {
	it('walk the run either way from a clip, with Shift held', async () => {
		await open();

		expect(press('ArrowRight', { shiftKey: true }).defaultPrevented).toBe(true);
		press('ArrowLeft', { shiftKey: true });

		await vi.waitFor(() =>
			expect(steps()).toEqual([
				['forward', FILE],
				['back', FILE]
			])
		);
	});

	it('ask nothing where the run has nowhere to go, or for a key that steps nothing', async () => {
		line.around = { back: false, forward: false, goesOn: false };
		files[FILE] = { media_type: 'image' };
		await open();

		press('ArrowRight');
		press('ArrowLeft');
		expect(press('q').defaultPrevented).toBe(false);

		expect(steps()).toEqual([]);
	});

	it('stay on the file when the page answers with the same one', async () => {
		await open();
		line.to = FILE;
		press('ArrowRight', { shiftKey: true });
		await vi.waitFor(() => expect(steps()).toHaveLength(1));
		await Promise.resolve();

		expect(line.shown).toEqual([FILE]);
	});
});

describe('Ctrl and S', () => {
	it('saves the file the window holds', async () => {
		await open();
		expect(press('s', { ctrlKey: true }).defaultPrevented).toBe(true);

		await vi.waitFor(() =>
			expect(saveToDevice).toHaveBeenCalledWith(expect.objectContaining({ id: FILE }))
		);
		expect(toasts.show).not.toHaveBeenCalled();
	});

	it('says so when the file cannot be saved', async () => {
		await open();
		saveToDevice.mockRejectedValue(new Error('gone'));
		press('s', { ctrlKey: true });

		await vi.waitFor(() =>
			expect(toasts.show).toHaveBeenCalledWith("Sift couldn't save the file. Try again.", {
				tone: 'error',
				failure: expect.anything()
			})
		);
	});
});

describe('a picture in the window', () => {
	it('is drawn as a picture, and the plain arrows step the run from it', async () => {
		files[FILE] = { media_type: 'image' };
		await open();
		expect(host.querySelector('video')).toBeNull();
		expect(host.querySelector('img')?.getAttribute('src')).toBe(`/api/assets/${FILE}/stream`);

		press('ArrowRight');

		await vi.waitFor(() => expect(steps()).toEqual([['forward', FILE]]));
	});

	it('is counted as seen in the corner, until the window lets it go', async () => {
		files[FILE] = { media_type: 'image' };
		await open();
		const views = () => post.mock.calls.filter(([path]) => path === `/assets/${FILE}/view`);

		await vi.waitFor(() => expect(views()).toHaveLength(1));
		expect(views()[0][1].body).toMatchObject({ screen: 'corner', already_reported_ms: null });
		void unmount(mounted!);
		mounted = null;

		expect(views()).toHaveLength(2);
		expect(views()[1][1].body).toMatchObject({ screen: 'corner', already_reported_ms: 0 });
	});
});

describe('a hidden file', () => {
	it('is veiled, counts nothing, and stays when the library changes', async () => {
		files[FILE] = { media_type: 'image', concealed: true };
		await open();
		expect(host.textContent).toContain(
			'This file is hidden. Unlock Hidden with your PIN to see the file.'
		);
		expect(host.querySelector('img, video')).toBeNull();

		get.mockClear().mockRejectedValue({ status: 404 });
		libraryChanges.changed();
		flushSync();

		expect(get).not.toHaveBeenCalled();
		expect(post).not.toHaveBeenCalled();
	});
});

describe('a file that is gone', () => {
	it('is said when the window cannot open it', async () => {
		get.mockRejectedValue(new Error('gone'));
		host = document.body.appendChild(document.createElement('div'));
		mounted = mount(PopoutWindow, {
			target: host,
			props: { asset: FILE, at: 0, paused: false }
		});

		await vi.waitFor(() =>
			expect(toasts.show).toHaveBeenCalledWith("Sift couldn't open the file. Try again.", {
				tone: 'error',
				failure: expect.anything()
			})
		);
		expect(host.querySelector('video, img')).toBeNull();
	});

	it('closes the window once it is deleted, and only then', async () => {
		await open();
		get.mockClear().mockRejectedValue({ status: 500 });
		libraryChanges.changed();
		await vi.waitFor(() => expect(get).toHaveBeenCalledWith(`/assets/${FILE}`));
		await Promise.resolve();
		expect(bridge.closePopout).not.toHaveBeenCalled();

		get.mockRejectedValue({ status: 404 });
		libraryChanges.changed();
		await vi.waitFor(() => expect(bridge.closePopout).toHaveBeenCalledTimes(1));
	});
});

describe('a right-click on the picture', () => {
	const rightClick = (on: Element) => {
		const event = new MouseEvent('contextmenu', { bubbles: true, cancelable: true });
		on.dispatchEvent(event);
		flushSync();
		return event;
	};

	it('copies the frame on screen, with no menu', async () => {
		await open();
		takeShot.mockClear();

		const event = rightClick(video());

		expect(event.defaultPrevented).toBe(true);
		expect(takeShot).toHaveBeenCalledTimes(1);
		expect(takeShot).toHaveBeenCalledWith(
			'frame',
			expect.objectContaining({ video: video(), still: null, copies: true })
		);
	});

	it('copies nothing from a control', async () => {
		await open();
		takeShot.mockClear();

		const event = rightClick(host.querySelector('.tapped button')!);

		expect(event.defaultPrevented).toBe(true);
		expect(takeShot).not.toHaveBeenCalled();
	});
});

describe('the controls', () => {
	it('pause and play the clip from the middle of the picture', async () => {
		await open();
		await announceLength(30);
		const press = (label: string) => {
			host.querySelector(`.tapped [aria-label="${label}"]`)!.closest('button')!.click();
			flushSync();
		};

		press('Pause');
		expect(video().paused).toBe(true);
		press('Play');
		expect(video().paused).toBe(false);
	});

	it('come with the pointer and go a second after it leaves', async () => {
		await open();
		vi.useFakeTimers();
		const popout = host.querySelector('.popout')!;
		const up = () => host.querySelector('.tapped')!.classList.contains('showing');
		const point = (kind: string) => {
			popout.dispatchEvent(new PointerEvent(kind, { bubbles: true }));
			flushSync();
		};
		expect(up()).toBe(false);

		point('pointermove');
		expect(up()).toBe(true);
		point('pointerleave');
		vi.advanceTimersByTime(999);
		flushSync();
		expect(up()).toBe(true);

		point('pointermove');
		vi.advanceTimersByTime(5000);
		flushSync();
		expect(up(), 'went while the pointer was still on it').toBe(true);

		point('pointerleave');
		vi.advanceTimersByTime(1000);
		flushSync();
		expect(up()).toBe(false);
	});

	it('stay down for a skip and for the sound key, which the picture echoes', async () => {
		await open();
		const up = () => host.querySelector('.tapped')!.classList.contains('showing');
		expect(up()).toBe(false);

		press('ArrowRight');
		expect(echoed()).toBeTruthy();
		expect(up(), 'a skip raised the controls').toBe(false);
		press('ArrowLeft');
		expect(up()).toBe(false);
		press('m');
		expect(up(), 'the sound key raised the controls').toBe(false);
	});

	it('come for a second with Space when the pointer is elsewhere', async () => {
		await open();
		vi.useFakeTimers();
		const up = () => host.querySelector('.tapped')!.classList.contains('showing');

		press(' ');
		expect(up()).toBe(true);
		vi.advanceTimersByTime(1000);
		flushSync();
		expect(up()).toBe(false);
	});
});
