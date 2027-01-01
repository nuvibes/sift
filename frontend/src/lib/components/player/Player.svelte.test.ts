import { afterEach, beforeEach, describe, expect, it, onTestFinished, vi } from 'vitest';
import { pressWithMouse } from '../../../test-setup';
import { flushSync, mount, tick, unmount } from 'svelte';
import { abLoop } from '$lib/player/loop.svelte';
import { run } from '$lib/player/run.svelte';
import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import { handover, mini } from '$lib/player/mini.svelte';
import { arrivals } from '$lib/library/changes.svelte';

const detach = vi.fn();
const attach = vi.fn((..._args: unknown[]) => ({ detach }));
const planFor = vi.fn(async (_id: string) => ({
	route: 'direct',
	reason: 'plays as it is',
	url: '/api/assets/asset-1/stream',
	scale_height: null,
	projected_realtime: null,
	streamable: true,
	duration_ms: 30_000 as number | null,
	resume_ms: null
}));

vi.mock('$lib/player/playback', async () => {
	const real = await vi.importActual<typeof import('$lib/player/playback')>('$lib/player/playback');
	return {
		...real,
		planFor: (id: string) => planFor(id),
		attach: (...args: unknown[]) => attach(...(args as [])),
		startAt: () => null
	};
});

let written = { favorite: true, rating: null as number | null };

vi.mock('$lib/api/client', () => ({
	api: {
		post: vi.fn(async () => ({})),
		get: vi.fn(async () => ({})),
		put: vi.fn(async () => written)
	}
}));

vi.mock('$lib/settings-ui/settings', () => ({
	fetchSettingValues: vi.fn(async () => new Map<string, unknown>()),
	saveSettings: vi.fn(async () => {}),
	onSettingsSaved: vi.fn()
}));

import PlayerHarness from './PlayerHarness.svelte';
import TileControls from '$lib/components/TileControls.svelte';
import type { SpriteSheet } from '$lib/player/trickplay';
import type { FileFacts } from '$lib/player/facts';
import { fileFacts } from '$lib/design/testing.svelte';

function layout(overrides: Partial<SpriteSheet> = {}): SpriteSheet {
	return { columns: 6, rows: 3, tile_width: 160, frames: 15, ...overrides };
}

let host: HTMLElement;
let mounted: ReturnType<typeof mount> | null = null;
const everyMount: ReturnType<typeof mount>[] = [];

beforeEach(() => {
	vi.clearAllMocks();
	vi.useFakeTimers({ shouldAdvanceTime: true });
});

afterEach(() => {
	vi.useRealTimers();
	for (const one of everyMount.splice(0)) unmount(one);
	mounted = null;
	host?.remove();
	abLoop.clear();
});

async function render(
	sprite: SpriteSheet | null = null,
	art: string | null = null,
	id = 'asset-1'
) {
	host = document.createElement('div');
	document.body.append(host);
	mounted = mount(PlayerHarness, { target: host, props: { id, sprite, art } });
	everyMount.push(mounted);
	await Promise.resolve();
	await Promise.resolve();
	flushSync();
	return host;
}

async function renderDraggable() {
	host = document.createElement('div');
	document.body.append(host);
	mounted = mount(PlayerHarness, { target: host, props: { id: 'asset-1', draggable: true } });
	everyMount.push(mounted);
	await Promise.resolve();
	await Promise.resolve();
	flushSync();
	return host;
}

async function renderCompact() {
	host = document.createElement('div');
	document.body.append(host);
	mounted = mount(PlayerHarness, { target: host, props: { id: 'asset-1', compact: true } });
	everyMount.push(mounted);
	await Promise.resolve();
	await Promise.resolve();
	flushSync();
	return host;
}

async function renderWith(known: Partial<FileFacts>) {
	const file = fileFacts(known);
	host = document.createElement('div');
	document.body.append(host);
	mounted = mount(PlayerHarness, { target: host, props: { id: 'asset-1', file } });
	everyMount.push(mounted);
	await Promise.resolve();
	await Promise.resolve();
	flushSync();
	return host;
}

function announceLength(seconds: number) {
	const video = host.querySelector('video') as HTMLVideoElement;
	Object.defineProperty(video, 'duration', { configurable: true, value: seconds });
	video.dispatchEvent(new Event('loadedmetadata'));
	flushSync();
}

function openTray(): void {
	const glyph = host.querySelector('[aria-label="More controls"]') as HTMLElement;
	(glyph.closest('button') as HTMLElement).click();
	flushSync();
}

function loopButton(): HTMLElement {
	if (!host.querySelector('[aria-label^="Set the loop"], [aria-label="Clear the loop"]')) {
		openTray();
	}
	const glyph = host.querySelector('[aria-label^="Set the loop"], [aria-label="Clear the loop"]');
	return (glyph as HTMLElement).closest('button') as HTMLElement;
}

function scrubber(): HTMLInputElement {
	return host.querySelector('.timeline input[type="range"]') as HTMLInputElement;
}

function pointAt(across: number) {
	const box = host.querySelector('.timeline') as HTMLElement;
	box.getBoundingClientRect = () =>
		({ left: 0, width: 300, top: 0, height: 4, right: 300, bottom: 4 }) as DOMRect;
	scrubber().dispatchEvent(
		new PointerEvent('pointermove', { bubbles: true, clientX: across, clientY: 0 })
	);
	flushSync();
}

function sheetLoads(width = 960, height = 270) {
	const image = host.querySelector('.strip') as HTMLImageElement;
	Object.defineProperty(image, 'naturalWidth', { configurable: true, value: width });
	Object.defineProperty(image, 'naturalHeight', { configurable: true, value: height });
	image.dispatchEvent(new Event('load'));
	flushSync();
}

describe('the scrub preview', () => {
	it('shows the frame at the moment being pointed at', async () => {
		await render(layout());
		announceLength(30);

		pointAt(150);
		sheetLoads();

		const frame = host.querySelector('.frame') as HTMLElement;
		expect(frame).not.toBeNull();
		expect(frame.style.backgroundPosition).toBe('-160px -90px');
		expect(frame.textContent).toContain('0:15');
	});

	it('cuts the sheet up the way the server said to', async () => {
		await render(layout({ columns: 4, rows: 4 }));
		announceLength(30);

		pointAt(150);
		sheetLoads();

		const frame = host.querySelector('.frame') as HTMLElement;
		expect(frame.style.backgroundPosition).not.toBe('-160px -90px');
	});

	it('asks for the strip at an address a browser may keep', async () => {
		await render(layout(), 'token-9');
		announceLength(30);

		pointAt(30);

		const image = host.querySelector('.strip') as HTMLImageElement;
		expect(image.getAttribute('src')).toBe('/api/assets/asset-1/sprite?v=token-9');
	});

	it('goes away when the pointer leaves the timeline', async () => {
		await render(layout());
		announceLength(30);
		pointAt(150);
		sheetLoads();

		scrubber().dispatchEvent(new PointerEvent('pointerleave', { bubbles: true }));
		flushSync();

		expect(host.querySelector('.frame')).toBeNull();
	});

	it('draws nothing before the clip has said how long it is', async () => {
		await render(layout());

		pointAt(150);

		expect(host.querySelector('.strip')).toBeNull();
	});
});

describe('a file Sift has not read', () => {
	let player: ReturnType<typeof mount> | null = null;

	async function renderWatching() {
		host = document.createElement('div');
		document.body.append(host);
		player = mount(PlayerHarness, {
			target: host,
			props: { id: 'asset-1', sprite: null, art: null }
		});
		await Promise.resolve();
		await Promise.resolve();
		flushSync();
	}

	afterEach(() => {
		if (player) unmount(player);
		player = null;
	});

	const unread = {
		route: 'unread',
		reason: 'Sift has not read this file yet. It will play once it has been read.',
		url: '/api/assets/asset-1/stream',
		scale_height: null,
		projected_realtime: null,
		streamable: true,
		duration_ms: null,
		resume_ms: null
	};

	it('says so, attaches nothing, and offers nothing to overrule', async () => {
		planFor.mockResolvedValueOnce(unread);
		await renderWatching();

		expect(host.textContent).toContain('has not read this file yet');
		expect(host.querySelector('video')).toBeNull();
		expect(attach).not.toHaveBeenCalled();
		expect(host.textContent).not.toContain('Play anyway');
	});

	it('asks again when files move, and plays once the read has landed', async () => {
		planFor.mockResolvedValueOnce(unread);
		await renderWatching();
		expect(planFor).toHaveBeenCalledTimes(1);

		arrivals.changed();
		await Promise.resolve();
		await Promise.resolve();
		flushSync();

		expect(planFor).toHaveBeenCalledTimes(2);
		expect(host.querySelector('video')).not.toBeNull();
		expect(attach).toHaveBeenCalledTimes(1);
	});

	it('does not re-plan a file that is playing when files move', async () => {
		await renderWatching();
		expect(planFor).toHaveBeenCalledTimes(1);

		arrivals.changed();
		await Promise.resolve();
		flushSync();

		expect(planFor).toHaveBeenCalledTimes(1);
	});
});

describe('a file with no strip', () => {
	it('leaves the scrubber exactly as it was', async () => {
		await render(null);
		announceLength(30);

		pointAt(150);

		expect(host.querySelector('.frame')).toBeNull();
		expect(host.querySelector('.strip')).toBeNull();
		expect(scrubber()).not.toBeNull();
	});

	it('and the scrubber still seeks', async () => {
		await render(null);
		announceLength(30);
		const video = host.querySelector('video') as HTMLVideoElement;

		const track = scrubber();
		track.value = '12';
		track.dispatchEvent(new Event('input', { bubbles: true }));

		expect(video.currentTime).toBe(12);
	});

	it('refuses a layout that cannot describe a sheet', async () => {
		await render(layout({ frames: 99 }));
		announceLength(30);

		pointAt(150);

		expect(host.querySelector('.strip')).toBeNull();
	});
});

describe('the keys', () => {
	function press(key: string, modifiers: Partial<KeyboardEventInit> = {}) {
		window.dispatchEvent(new KeyboardEvent('keydown', { key, bubbles: true, ...modifiers }));
		flushSync();
	}

	async function playing() {
		await render();
		announceLength(60);
		const video = host.querySelector('video') as HTMLVideoElement;
		video.currentTime = 20;
		return video;
	}

	it('move five seconds with the arrows', async () => {
		const video = await playing();

		press('ArrowLeft');
		expect(video.currentTime).toBe(15);

		press('ArrowRight');
		expect(video.currentTime).toBe(20);
	});

	it('leave the arrows alone when Shift is held', async () => {
		const video = await playing();

		press('ArrowLeft', { shiftKey: true });

		expect(video.currentTime).toBe(20);
	});

	it('never run off either end', async () => {
		const video = await playing();
		video.currentTime = 2;

		press('ArrowLeft');
		expect(video.currentTime).toBe(0);

		video.currentTime = 58;
		press('ArrowRight');
		expect(video.currentTime).toBe(60);
	});

	function release(key: string, modifiers: Partial<KeyboardEventInit> = {}) {
		window.dispatchEvent(new KeyboardEvent('keyup', { key, bubbles: true, ...modifiers }));
		flushSync();
	}

	it('mute and unmute on M, on the key coming UP', async () => {
		const video = await playing();

		press('m');
		release('m');
		expect(video.muted).toBe(true);

		press('M');
		release('M');
		expect(video.muted).toBe(false);
	});

	it('does not mute when M was held as the modifier', async () => {
		const video = await playing();

		press('m');
		press('ArrowUp');
		release('m');

		expect(video.muted).toBe(false);
	});

	it('changes the volume with the arrows while M is held, ten and two', async () => {
		const video = await playing();
		press('m');

		press('ArrowDown');
		expect(Math.round(video.volume * 100)).toBe(90);

		press('ArrowLeft');
		expect(Math.round(video.volume * 100)).toBe(88);

		press('ArrowRight');
		expect(Math.round(video.volume * 100)).toBe(90);

		press('ArrowUp');
		expect(Math.round(video.volume * 100)).toBe(100);
		release('m');
	});

	it('says where a volume key left the sound, in the corner of the picture', async () => {
		await playing();
		press('m');
		press('ArrowDown');
		const badge = host.querySelector('.key-echoes [role="status"][aria-label^="Volume"]');
		expect(badge?.getAttribute('aria-label')).toBe('Volume -10 (90)');
		release('m');
		press('m');
		release('m');
		expect(host.querySelector('.key-echoes [aria-label="Muted"]')).not.toBeNull();
	});

	it('never takes the volume past either end', async () => {
		const video = await playing();
		press('m');

		press('ArrowUp');
		expect(Math.round(video.volume * 100)).toBe(100);

		for (let n = 0; n < 12; n += 1) press('ArrowDown');
		expect(Math.round(video.volume * 100)).toBe(0);
		release('m');
	});

	it('leaves the arrows seeking once M has been let go', async () => {
		const video = await playing();

		press('m');
		release('m');
		press('ArrowLeft');

		expect(video.currentTime).toBe(15);
	});

	it('steps to the file either side on Ctrl and an arrow', async () => {
		const back = vi.fn();
		const on = vi.fn();
		host = document.createElement('div');
		document.body.append(host);
		mounted = mount(PlayerHarness, {
			target: host,
			props: { id: 'asset-1', onprevious: back, onnext: on }
		});
		everyMount.push(mounted);
		await Promise.resolve();
		await Promise.resolve();
		flushSync();
		announceLength(60);
		const video = host.querySelector('video') as HTMLVideoElement;
		video.currentTime = 20;

		press('ArrowRight', { ctrlKey: true });
		expect(on).toHaveBeenCalledTimes(1);

		press('ArrowLeft', { ctrlKey: true });
		expect(back).toHaveBeenCalledTimes(1);
		expect(video.currentTime).toBe(20);
	});

	it('fills the screen on F, and gives it back', async () => {
		const video = await playing();
		const request = vi.fn();
		const exit = vi.fn();
		const stage = video.closest('.stage') as HTMLElement;
		stage.requestFullscreen = request;
		document.exitFullscreen = exit;

		press('f');
		expect(request).toHaveBeenCalled();

		Object.defineProperty(document, 'fullscreenElement', { configurable: true, value: stage });
		press('F');
		expect(exit).toHaveBeenCalled();
		Object.defineProperty(document, 'fullscreenElement', { configurable: true, value: null });
	});

	it('cycles the repeat mode on R, and marks a loop on L', async () => {
		const video = await playing();

		press('r');
		openTray();
		expect(host.querySelector('[aria-label="Repeat one"]')).not.toBeNull();

		abLoop.clear();
		video.currentTime = 10;
		press('l');
		video.currentTime = 20;
		press('l');
		expect(abLoop.a).toBe(10);
		expect(abLoop.b).toBe(20);
	});

	it('are ignored while somebody is typing', async () => {
		const video = await playing();
		const field = document.createElement('input');
		document.body.append(field);

		field.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowLeft', bubbles: true }));
		flushSync();

		expect(video.currentTime).toBe(20);
		field.remove();
	});
});

describe('the controls that are about the file', () => {
	it('sets a loop between two points, and drops it when a different file is opened', async () => {
		await render();
		announceLength(60);
		const video = host.querySelector('video') as HTMLVideoElement;

		video.currentTime = 10;
		loopButton().click();
		flushSync();
		video.currentTime = 20;
		loopButton().click();
		flushSync();

		expect(host.querySelectorAll('.marker')).toHaveLength(2);

		host.remove();
		await render(null, null, 'asset-2');
		announceLength(60);

		expect(
			host.querySelectorAll('.marker'),
			'the marks from the last clip were carried onto this one'
		).toHaveLength(0);
	});

	it("goes back to the loop's start once the clip reaches its end, and not before", async () => {
		await render();
		announceLength(60);
		const video = host.querySelector('video') as HTMLVideoElement;
		abLoop.arm('asset-1', 10, 20);
		flushSync();

		video.currentTime = 15;
		video.dispatchEvent(new Event('timeupdate'));
		expect(video.currentTime).toBe(15);

		video.currentTime = 20.3;
		video.dispatchEvent(new Event('timeupdate'));
		expect(video.currentTime).toBe(10);
	});

	it('keeps the loop when the same clip is handed to a second player', async () => {
		await render();
		announceLength(60);
		const video = host.querySelector('video') as HTMLVideoElement;

		video.currentTime = 10;
		loopButton().click();
		flushSync();
		video.currentTime = 20;
		loopButton().click();
		flushSync();
		expect(host.querySelectorAll('.marker')).toHaveLength(2);

		host.remove();
		await render();
		announceLength(60);

		expect(
			host.querySelectorAll('.marker'),
			'the loop ended when the clip was handed over'
		).toHaveLength(2);
	});

	it('sends the playhead back to the start of the loop when it reaches the end', async () => {
		await render();
		announceLength(60);
		const video = host.querySelector('video') as HTMLVideoElement;

		video.currentTime = 10;
		loopButton().click();
		flushSync();
		video.currentTime = 20;
		loopButton().click();
		flushSync();

		video.currentTime = 21;
		video.dispatchEvent(new Event('timeupdate'));
		flushSync();

		expect(video.currentTime).toBe(10);
	});

	it('will not let the loop run backwards', async () => {
		await render();
		announceLength(60);
		const video = host.querySelector('video') as HTMLVideoElement;

		video.currentTime = 30;
		loopButton().click();
		flushSync();
		video.currentTime = 5;
		loopButton().click();
		flushSync();

		expect(host.querySelectorAll('.marker'), 'a loop that ends before it starts').toHaveLength(1);
	});
});

describe('the grid of controls behind one button', () => {
	it('draws nothing until it is opened', async () => {
		await render();

		expect(host.querySelector('.panel'), 'the grid is open before anybody asked').toBeNull();
		expect(host.querySelector('[aria-label="Stats for nerds"]')).toBeNull();
	});

	it('opens under the pointer and closes when it leaves', async () => {
		await render();
		const tray = host.querySelector('.tray') as HTMLElement;

		tray.dispatchEvent(new PointerEvent('pointerenter', { bubbles: false }));
		flushSync();
		expect(host.querySelector('.panel'), 'hovering did not open it').not.toBeNull();

		expect(
			host.querySelector('.bridge'),
			'nothing bridges the gap between the button and the grid'
		).not.toBeNull();

		tray.dispatchEvent(new PointerEvent('pointerleave', { bubbles: false }));
		flushSync();
		expect(host.querySelector('.panel'), 'it stayed open after the pointer left').toBeNull();
	});

	it('stays open when pressed after the pointer opened it, and a second press shuts it', async () => {
		await render();
		const tray = host.querySelector('.tray') as HTMLElement;
		const button = host.querySelector('[aria-label="More controls"]') as HTMLElement;

		tray.dispatchEvent(new PointerEvent('pointerenter', { bubbles: false }));
		flushSync();
		button.click();
		flushSync();
		expect(
			host.querySelector('.panel'),
			'the press shut a drawer the pointer opened'
		).not.toBeNull();

		button.click();
		flushSync();
		expect(host.querySelector('.panel'), 'a second press left it open').toBeNull();

		button.click();
		flushSync();
		expect(host.querySelector('.panel'), 'a press on a shut drawer did not open it').not.toBeNull();
	});

	it('holds every control that came off the row', async () => {
		await render();
		openTray();
		const panel = host.querySelector('.panel') as HTMLElement;

		expect(panel.querySelector('[aria-label="Set the loop start"]')).not.toBeNull();
		expect(panel.querySelector('[aria-label="Stats for nerds"]')).not.toBeNull();
		expect(panel.querySelector('[aria-label="Play something else"]')).toBeNull();
	});

	it('keeps Repeat and Shuffle in the drawer beside Randomize, off the row', async () => {
		await render();
		const transport = [...host.querySelectorAll('.player-bar .middle button')].map((one) =>
			one.getAttribute('aria-label')
		);
		expect(transport).toContain('Play');
		expect(transport, 'Repeat is still on the row').not.toContain('Repeat all');
		expect(transport, 'Shuffle is still on the row').not.toContain('Shuffle');

		openTray();
		const panel = host.querySelector('.panel') as HTMLElement;
		const drawer = [...panel.querySelectorAll('button')].map((one) =>
			one.getAttribute('aria-label')
		);
		const randomize = drawer.indexOf("You can't open a random file from here");
		expect(drawer.slice(randomize + 1, randomize + 3)).toEqual(['Repeat all', 'Shuffle']);
	});

	it('leaves the mini player on the row, and the judgement controls off it', async () => {
		await render();

		expect(host.querySelector('.bar [aria-label="Open mini player"]')).not.toBeNull();
		expect(host.querySelector('.bar .heart'), 'the heart is still on the row').toBeNull();
		expect(host.querySelector('.bar .stars'), 'the stars are still on the row').toBeNull();
	});

	it('closes on Escape once, and leaves Escape alone the rest of the time', async () => {
		await render();
		openTray();

		const swallowed = () => {
			const event = new KeyboardEvent('keydown', {
				key: 'Escape',
				bubbles: true,
				cancelable: true
			});
			window.dispatchEvent(event);
			flushSync();
			return event.defaultPrevented;
		};

		expect(swallowed(), 'Escape did not close the grid').toBe(true);
		expect(host.querySelector('.panel')).toBeNull();
		expect(swallowed(), 'Escape was swallowed with nothing open').toBe(false);
	});
});

describe('the drawer keeps one shape', () => {
	it('draws nine controls, the menus first, the ones that cannot act dimmed', async () => {
		await render();
		openTray();
		const buttons = [...(host.querySelector('.panel') as HTMLElement).querySelectorAll('button')];
		const named = (one: HTMLElement) =>
			one.getAttribute('aria-label') ??
			one.querySelector('[aria-label]')?.getAttribute('aria-label') ??
			'';

		expect(buttons).toHaveLength(9);
		expect(buttons.slice(0, 3).map(named)).toEqual([
			'Clip',
			expect.stringMatching(/frame|picture|screenshot/i),
			'This file only has one quality'
		]);
		const dimmed = buttons.filter((one) => (one as HTMLButtonElement).disabled).map(named);
		expect(dimmed).toEqual([
			'This file only has one quality',
			"You can't open a random file from here",
			'Set the start and end of a loop to save it'
		]);
	});
});

describe('keeping the last few seconds', () => {
	it('holds the drawer open while its menu is open', async () => {
		await render();
		openTray();
		const keep = (host.querySelector('[aria-label="Clip"]') as HTMLElement).closest(
			'button'
		) as HTMLElement;
		keep.focus();
		keep.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
		flushSync();
		await tick();
		flushSync();
		expect(document.querySelector('[role="menu"]'), 'the menu never opened').not.toBeNull();

		(host.querySelector('.tray') as HTMLElement).dispatchEvent(
			new PointerEvent('pointerleave', { bubbles: false })
		);
		flushSync();

		expect(
			host.querySelector('[aria-label="Clip"]'),
			'the drawer shut under its menu'
		).not.toBeNull();
		expect(document.querySelector('[role="menu"]'), 'the menu went with the drawer').not.toBeNull();
	});
});

describe('the sizes it can be watched at', () => {
	function withSizes() {
		planFor.mockResolvedValueOnce({
			route: 'direct',
			reason: 'plays as it is',
			url: '/api/assets/asset-1/stream',
			scale_height: null,
			projected_realtime: null,
			streamable: true,
			duration_ms: 30_000,
			resume_ms: null,
			qualities: [
				{ label: 'Original', detail: '2.1 GB', url: '/api/assets/asset-1/stream', smooth: true },
				{ label: '720p', detail: null, url: '/api/assets/asset-1/stream?h=720', smooth: true },
				{ label: '480p', detail: null, url: '/api/assets/asset-1/stream?h=480', smooth: false }
			]
		} as unknown as Awaited<ReturnType<typeof planFor>>);
	}

	function panel(): HTMLElement | null {
		return document.querySelector('[role="menu"][aria-label="Quality"]');
	}

	function openSizes() {
		pressWithMouse(trigger());
		flushSync();
	}

	function trigger(): HTMLElement | null {
		return (host.querySelector('[aria-label="Quality"]') as HTMLElement)?.closest('button') ?? null;
	}

	afterEach(() => {
		for (const stale of document.querySelectorAll('[role="menu"]')) stale.remove();
	});

	it('opens beside the button rather than as a second row under the bar', async () => {
		withSizes();
		await render();
		openTray();

		expect(panel(), 'open before anything was pressed').toBeNull();
		openSizes();

		const open = panel();
		expect(open, 'the sizes never opened').not.toBeNull();
		expect(open?.getAttribute('aria-label')).toBe('Quality');
		expect(host.querySelector('.player-bar .qualities'), 'still under the bar').toBeNull();
	});

	it('holds the drawer open while the sizes are being read', async () => {
		withSizes();
		await render();
		openTray();
		openSizes();

		(host.querySelector('.tray') as HTMLElement).dispatchEvent(
			new PointerEvent('pointerleave', { bubbles: false })
		);
		flushSync();

		expect(panel(), 'the sizes went with the drawer').not.toBeNull();
		expect(host.querySelector('[aria-label="Quality"]'), 'the drawer shut under it').not.toBeNull();
	});

	it('keeps the bar up while the pointer is inside the sizes, which are outside the picture', async () => {
		withSizes();
		await render();
		openTray();
		openSizes();

		const stage = host.querySelector('.stage') as HTMLElement;
		stage.dispatchEvent(new PointerEvent('pointerleave', { bubbles: false }));
		(panel()?.querySelector('.qualities') as HTMLElement).dispatchEvent(
			new PointerEvent('pointerenter', { bubbles: false })
		);
		vi.advanceTimersByTime(2000);
		flushSync();

		expect(stage.classList.contains('pointed'), 'the bar went from under the pointer').toBe(true);
		expect(stage.classList.contains('resting'), 'the controls faded while in use').toBe(false);
		expect(panel(), 'the sizes went with the bar').not.toBeNull();
	});

	it('shuts the sizes when the bar finally does go, rather than leaving them over the picture', async () => {
		withSizes();
		await render();
		openTray();
		openSizes();
		expect(panel(), 'the sizes never opened').not.toBeNull();

		const stage = host.querySelector('.stage') as HTMLElement;
		(panel()?.querySelector('.qualities') as HTMLElement).dispatchEvent(
			new PointerEvent('pointerleave', { bubbles: false })
		);
		stage.dispatchEvent(new PointerEvent('pointerleave', { bubbles: false }));
		vi.advanceTimersByTime(4000);
		flushSync();

		expect(stage.classList.contains('resting'), 'the bar never went').toBe(true);
		expect(
			trigger()?.getAttribute('aria-pressed'),
			'the sizes were left over the picture with no bar under them'
		).toBe('false');
	});

	it('does not wake the bar back up by closing the sizes with it', async () => {
		withSizes();
		await render();
		openTray();
		openSizes();

		const stage = host.querySelector('.stage') as HTMLElement;
		stage.dispatchEvent(new PointerEvent('pointerleave', { bubbles: false }));
		vi.advanceTimersByTime(1500);
		flushSync();
		expect(trigger()?.getAttribute('aria-pressed'), 'the sizes stayed open').toBe('false');

		vi.advanceTimersByTime(500);
		flushSync();
		expect(stage.classList.contains('resting'), 'closing the menu woke the bar again').toBe(true);
	});

	it('marks the size being watched, and moves the mark when another is chosen', async () => {
		withSizes();
		await render();
		openTray();
		openSizes();

		const choices = [
			...(panel()?.querySelectorAll('[role="menuitemradio"]') ?? [])
		] as HTMLElement[];
		const words = (one: HTMLElement) => one.textContent?.replace(/[\uE000-\uF8FF]/g, '').trim();
		expect(choices.map(words)).toEqual(['Original (2.1 GB)', '720p', '480p']);
		expect(choices[0].getAttribute('aria-checked')).toBe('true');
		expect(choices[1].getAttribute('aria-checked')).toBe('false');
	});
});

describe('what happens when the clip ends', () => {
	const endControl = () =>
		host.querySelector(
			'.panel [aria-label^="Stop at"], .panel [aria-label^="Repeat"], ' +
				'.panel [aria-label^="Repeat all"]'
		) as HTMLElement | null;

	const press = () => {
		(endControl()?.closest('button') as HTMLElement).click();
		flushSync();
	};

	it('starts on carrying on to the next file', async () => {
		await render();
		openTray();

		expect(endControl()?.getAttribute('aria-label')).toBe('Repeat all');
	});

	it('is one control with three answers, cycling back round', async () => {
		await render();
		openTray();

		press();
		expect(endControl()?.getAttribute('aria-label')).toBe('Repeat one');
		press();
		expect(endControl()?.getAttribute('aria-label')).toBe('Stop at the end');
		press();
		expect(
			endControl()?.getAttribute('aria-label'),
			'the third press did not come back round to the answer it started on'
		).toBe('Repeat all');
	});

	it('is lit only while something repeats, and never wears a stop glyph', async () => {
		await render();
		openTray();
		const button = () => endControl()?.closest('button') as HTMLElement;

		expect(button().getAttribute('aria-pressed')).toBe('true');
		expect(button().textContent).not.toContain('stop_circle');

		press();
		expect(button().getAttribute('aria-pressed'), 'repeat this is not lit').toBe('true');

		press();
		expect(
			button().getAttribute('aria-pressed'),
			'stop at the end is drawn as a repeat that is ON'
		).toBe('false');
		expect(button().textContent).not.toContain('stop_circle');
	});
});

describe('A, for audio only', () => {
	afterEach(() => mini.close());

	it("hands the clip to the audio-only bar, the press the bar's Open audio player makes", async () => {
		await render();
		const press = new KeyboardEvent('keydown', { key: 'a', bubbles: true, cancelable: true });
		window.dispatchEvent(press);
		flushSync();

		expect(press.defaultPrevented).toBe(true);
		expect(mini.asset?.id).toBe('asset-1');
		expect(mini.bar).toBe(true);
	});
});

describe('handing over to the corner', () => {
	afterEach(() => mini.close());

	function handOver() {
		const press = host.querySelector('.bar [aria-label="Open mini player"]');
		(press?.closest('button') as HTMLElement).click();
		flushSync();
	}

	it('hands over playing before the first frame, since nobody paused it', async () => {
		await render();

		handOver();

		expect(mini.asset?.id).toBe('asset-1');
		expect(mini.asset?.paused).toBe(false);
	});

	it('hands over held once the person has paused it', async () => {
		await render();
		announceLength(30);
		const video = host.querySelector('video') as HTMLVideoElement;
		Object.defineProperty(video, 'paused', { configurable: true, value: true });

		handOver();

		expect(mini.asset?.paused).toBe(true);
	});
});

describe('repeat this, then Shuffle, then the repeat control', () => {
	const endControl = () =>
		host.querySelector(
			'.panel [aria-label^="Stop at"], .panel [aria-label^="Repeat"], ' +
				'.panel [aria-label^="Repeat all"]'
		) as HTMLElement | null;
	const pressRepeat = () => {
		(endControl()?.closest('button') as HTMLElement).click();
		flushSync();
	};

	it('carries the run on at the end of the file once the control reads Repeat all', async () => {
		const onplayedthrough = vi.fn();
		host = document.createElement('div');
		document.body.append(host);
		mounted = mount(PlayerHarness, { target: host, props: { id: 'asset-1', onplayedthrough } });
		everyMount.push(mounted);
		await Promise.resolve();
		await Promise.resolve();
		flushSync();
		openTray();
		const video = host.querySelector('video') as HTMLVideoElement;
		const ended = () => {
			video.dispatchEvent(new Event('ended'));
			flushSync();
		};

		pressRepeat();
		expect(endControl()?.getAttribute('aria-label')).toBe('Repeat one');
		ended();
		expect(onplayedthrough).not.toHaveBeenCalled();

		(host.querySelector('[aria-label="Shuffle"]')?.closest('button') as HTMLElement).click();
		flushSync();
		expect(run.shuffle).toBe(true);

		pressRepeat();
		expect(endControl()?.getAttribute('aria-label')).toBe('Stop at the end');
		expect(endControl()?.closest('button')?.getAttribute('aria-pressed')).toBe('false');
		ended();
		expect(
			onplayedthrough,
			'Stop at the end under Shuffle stopped at the file'
		).toHaveBeenCalledTimes(1);

		pressRepeat();
		expect(endControl()?.getAttribute('aria-label')).toBe('Repeat all');
		ended();
		expect(onplayedthrough).toHaveBeenCalledTimes(2);

		run.toggle();
		pressRepeat();
		pressRepeat();
		expect(endControl()?.getAttribute('aria-label')).toBe('Stop at the end');
		ended();
		expect(
			onplayedthrough,
			'Stop at the end without Shuffle carried the run on'
		).toHaveBeenCalledTimes(2);
	});
});

describe('the facts panel', () => {
	it('says what the file is encoded with, and how many frames a second', async () => {
		await renderWith({ vcodec: 'av1', acodec: 'opus', fps: 29.97 });
		openTray();
		(host.querySelector('[aria-label="Stats for nerds"]') as HTMLElement)
			.closest('button')!
			.click();
		flushSync();

		const facts = host.querySelector('.stats') as HTMLElement;
		expect(facts).not.toBeNull();
		expect(facts.textContent).toContain('AV1 / Opus');
		expect(facts.textContent).toContain('29.97 fps');
	});

	it('names the shape of the picture where the shape has a name', async () => {
		await renderWith({ width: 1920, height: 1080 });
		openTray();
		(host.querySelector('[aria-label="Stats for nerds"]') as HTMLElement)
			.closest('button')!
			.click();
		flushSync();

		expect((host.querySelector('.stats') as HTMLElement).textContent).toContain('16:9');
	});

	it('falls back to a decimal on a shape nobody says out loud', async () => {
		await renderWith({ width: 683, height: 384 });
		openTray();
		(host.querySelector('[aria-label="Stats for nerds"]') as HTMLElement)
			.closest('button')!
			.click();
		flushSync();

		const facts = (host.querySelector('.stats') as HTMLElement).textContent ?? '';
		expect(facts, 'a ratio nobody could read was reported as one').not.toContain('683:384');
		expect(facts).toContain('1.78:1');
	});

	it('says so plainly when a file was never probed', async () => {
		await renderWith({ vcodec: null, acodec: null, fps: null });
		openTray();
		(host.querySelector('[aria-label="Stats for nerds"]') as HTMLElement)
			.closest('button')!
			.click();
		flushSync();

		const facts = host.querySelector('.stats') as HTMLElement;
		expect(facts.textContent).toContain('Unknown');
	});

	it('reports whichever half of the encoding is known', async () => {
		await renderWith({ vcodec: 'h264', acodec: null, fps: 60 });
		openTray();
		(host.querySelector('[aria-label="Stats for nerds"]') as HTMLElement)
			.closest('button')!
			.click();
		flushSync();

		const facts = host.querySelector('.stats') as HTMLElement;
		expect(facts.textContent).toContain('H.264');
		expect(facts.textContent, 'an empty half was drawn as a separator').not.toContain('H.264 /');
		expect(facts.textContent).toContain('60 fps');
	});
});

describe('the order the facts are in', () => {
	it('is alphabetical, so nobody has to know how they were grouped', async () => {
		await renderWith({ vcodec: 'h264', fps: 30, width: 1920, height: 1080 });
		openTray();
		(host.querySelector('[aria-label="Stats for nerds"]') as HTMLElement)
			.closest('button')!
			.click();
		flushSync();

		const names = [...host.querySelectorAll('.stats dt')].map((node) => node.textContent ?? '');

		expect(names.length).toBeGreaterThan(5);
		expect(names).toEqual([...names].sort((a, b) => a.localeCompare(b)));
	});
});

describe('the player in the small panel', () => {
	it('draws no bar', async () => {
		await renderCompact();

		expect(host.querySelector('[aria-label="Playback controls"]')).toBeNull();
	});

	it('leaves nothing off-screen for the keyboard to find', async () => {
		await renderCompact();

		expect(host.querySelector('.timeline input[type="range"]')).toBeNull();
		expect(host.querySelector('[aria-label="Open mini player"]')).toBeNull();
		expect(host.querySelector('[aria-label="More controls"]')).toBeNull();
	});

	it('still says how far through it is', async () => {
		await renderCompact();

		expect(host.querySelector('.player-progress')).not.toBeNull();
	});

	it('draws the bar everywhere else', async () => {
		await render();

		expect(host.querySelector('[aria-label="Playback controls"]')).not.toBeNull();
	});
});

describe('looking closer at a moving picture', () => {
	function goFullscreen() {
		Object.defineProperty(document, 'fullscreenElement', {
			configurable: true,
			value: host.querySelector('.stage')
		});
		document.dispatchEvent(new Event('fullscreenchange'));
		flushSync();
	}

	function screen() {
		return host.querySelector('video') as HTMLVideoElement;
	}

	function wheel(deltaY: number, at = { clientX: 0, clientY: 0 }) {
		screen().dispatchEvent(
			new WheelEvent('wheel', { deltaY, ...at, bubbles: true, cancelable: true })
		);
		flushSync();
	}

	function drag(to: { clientX: number; clientY: number }) {
		screen().dispatchEvent(
			new PointerEvent('pointerdown', { button: 0, clientX: 0, clientY: 0, bubbles: true })
		);
		screen().dispatchEvent(new PointerEvent('pointermove', { ...to, bubbles: true }));
		screen().dispatchEvent(new PointerEvent('pointerup', { ...to, bubbles: true }));
		flushSync();
	}

	afterEach(() => {
		Object.defineProperty(document, 'fullscreenElement', { configurable: true, value: null });
	});

	it('does nothing in a window, where the wheel already scrolls the page', async () => {
		await render();

		wheel(-300);

		expect(screen().style.scale).toBe('');
	});

	it('magnifies once the clip has the screen to itself', async () => {
		await render();
		goFullscreen();

		wheel(-300);

		expect(Number(screen().style.scale)).toBeGreaterThan(1);
	});

	it('pans on a drag, once magnified', async () => {
		await render();
		goFullscreen();
		wheel(-300);

		drag({ clientX: 40, clientY: 25 });

		const [x, y] = screen().style.translate.split(' ').map(parseFloat);
		expect(x).toBe(40);
		expect(y).toBe(25);
	});

	it('does not pause the clip at the end of a pan', async () => {
		await render();
		goFullscreen();
		wheel(-300);
		const video = screen();
		const pause = vi.spyOn(video, 'pause');
		Object.defineProperty(video, 'paused', { configurable: true, value: false });

		drag({ clientX: 40, clientY: 25 });
		video.dispatchEvent(new MouseEvent('click', { bubbles: true }));
		flushSync();

		expect(pause).not.toHaveBeenCalled();
	});

	it('still pauses on a press that did not travel', async () => {
		await render();
		goFullscreen();
		wheel(-300);
		const video = screen();
		const pause = vi.spyOn(video, 'pause');
		Object.defineProperty(video, 'paused', { configurable: true, value: false });

		video.dispatchEvent(new MouseEvent('click', { bubbles: true }));
		flushSync();

		expect(pause).toHaveBeenCalled();
	});

	it('stands the drag-out down while it is magnified', async () => {
		await renderDraggable();
		goFullscreen();

		expect(screen().getAttribute('draggable')).toBe('true');

		wheel(-300);

		expect(screen().getAttribute('draggable')).not.toBe('true');
	});

	it('starts again at fitting when the screen is given back', async () => {
		await render();
		goFullscreen();
		wheel(-300);
		expect(screen().style.scale).not.toBe('');

		Object.defineProperty(document, 'fullscreenElement', { configurable: true, value: null });
		document.dispatchEvent(new Event('fullscreenchange'));
		flushSync();

		expect(screen().style.scale).toBe('');
	});
});

describe('the bar on a surface that has nothing to aim at', () => {
	it('is pointed at without a handler to call, and nothing goes wrong', async () => {
		await render(layout());
		announceLength(30);

		const controls = [...host.querySelectorAll('button')];
		expect(controls.length, 'the bar drew no controls to point at').toBeGreaterThan(3);

		expect(() => {
			for (const one of controls) {
				one.dispatchEvent(new MouseEvent('mouseenter', { bubbles: false }));
				one.dispatchEvent(new FocusEvent('focus', { bubbles: false }));
				one.dispatchEvent(new MouseEvent('mouseleave', { bubbles: false }));
				one.dispatchEvent(new FocusEvent('blur', { bubbles: false }));
			}
			flushSync();
		}, 'a control reported an aim on a surface that passed nowhere to report it').not.toThrow();

		expect(scrubber(), 'the bar came down').not.toBeNull();
	});
});

describe('a finger on the picture', () => {
	function doublePress(video: HTMLVideoElement, pointerType: string) {
		for (let i = 0; i < 2; i++) {
			video.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, pointerType }));
			video.dispatchEvent(new MouseEvent('click', { bubbles: true }));
		}
		video.dispatchEvent(new MouseEvent('dblclick', { bubbles: true }));
	}

	it('skips ten seconds on by a double tap on the right third of a phone, and says so', async () => {
		phoneWidth.yes = true;
		onTestFinished(() => void (phoneWidth.yes = false));
		await render();
		announceLength(60);
		const video = host.querySelector('video') as HTMLVideoElement;
		video.currentTime = 20;
		for (let i = 0; i < 2; i++) {
			video.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, pointerType: 'touch' }));
			video.dispatchEvent(
				new MouseEvent('click', { bubbles: true, clientX: window.innerWidth - 10 })
			);
		}
		flushSync();
		expect(video.currentTime).toBe(30);
		expect(host.querySelector('.key-echoes')?.textContent).toContain('+10s');
	});

	it('does not fill the screen on a double tap, and does on a double click', async () => {
		await render();
		const video = host.querySelector('video') as HTMLVideoElement;
		const stage = video.closest('.stage') as HTMLElement;
		const request = vi.fn(async () => {});
		stage.requestFullscreen = request;

		doublePress(video, 'touch');
		expect(request).not.toHaveBeenCalled();

		doublePress(video, 'mouse');
		expect(request).toHaveBeenCalledOnce();
	});
});

describe('arriving from the corner to fill the screen', () => {
	const had = HTMLElement.prototype.requestFullscreen;
	afterEach(() => {
		HTMLElement.prototype.requestFullscreen = had;
		handover.takeFill('asset-1');
	});

	it('fills the screen once, when the panel asked for it', async () => {
		const request = vi.fn(async () => {});
		HTMLElement.prototype.requestFullscreen = request;
		handover.fillsTheScreen('asset-1');

		await render();

		expect(request).toHaveBeenCalledOnce();
		expect(handover.takeFill('asset-1'), 'the ask is spent on arrival').toBe(false);
	});

	it('does not fill the screen on an ordinary arrival', async () => {
		const request = vi.fn(async () => {});
		HTMLElement.prototype.requestFullscreen = request;

		await render();

		expect(request).not.toHaveBeenCalled();
	});
});
