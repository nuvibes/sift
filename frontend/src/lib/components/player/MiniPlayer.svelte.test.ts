import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

const goto = vi.fn();
vi.mock('$app/navigation', () => ({
	goto: (...args: unknown[]) => goto(...args),
	beforeNavigate: vi.fn(),
	pushState: vi.fn(),
	replaceState: vi.fn()
}));
vi.mock('$app/paths', () => ({ resolve: (path: string) => path }));

const pageState = vi.hoisted(() => ({ current: {} as Record<string, unknown> }));
const pageAt = vi.hoisted(() => ({ path: '/browse' }));
vi.mock('$app/state', () => ({
	page: {
		get state() {
			return pageState.current;
		},
		get url() {
			return new URL(`http://localhost${pageAt.path}`);
		},
		get route() {
			return { id: '/browse' };
		},
		get params() {
			return {};
		}
	}
}));

vi.mock('$lib/player/asset-view', async () => ({
	...(await vi.importActual<typeof import('$lib/player/asset-view')>('$lib/player/asset-view')),
	reopenAsset: vi.fn()
}));

const served = vi.hoisted(() => ({
	detail: {} as Record<string, unknown>,
	plan: {
		route: 'direct',
		reason: 'plays as it is',
		url: '/api/assets/asset-1/stream',
		scale_height: null as number | null,
		projected_realtime: null,
		unreadable: null as 'gone' | null,
		streamable: true,
		duration_ms: 30_000,
		resume_ms: null
	}
}));

vi.mock('$lib/player/playback', async () => {
	const real = await vi.importActual<typeof import('$lib/player/playback')>('$lib/player/playback');
	return {
		...real,
		planFor: async () => served.plan,
		attach: () => ({ detach: vi.fn() }),
		startAt: () => null
	};
});

vi.mock('$lib/api/client', () => ({
	api: {
		get: vi.fn(async () => served.detail),
		post: vi.fn(async () => ({})),
		put: vi.fn(async () => ({})),
		del: vi.fn(async () => ({}))
	},
	isMissing: (error: unknown) => (error as { status?: number } | null)?.status === 404
}));

const saved = vi.hoisted(() => vi.fn(async () => {}));
vi.mock('$lib/capture/copy-out', async () => ({
	...(await vi.importActual<typeof import('$lib/capture/copy-out')>('$lib/capture/copy-out')),
	saveToDevice: saved
}));

vi.mock('$lib/settings-ui/settings', () => ({
	fetchSettingValues: vi.fn(async () => new Map<string, unknown>()),
	saveSettings: vi.fn(async () => {}),
	onSettingsSaved: vi.fn()
}));

import MiniPlayer from './MiniPlayer.svelte';
import { handover, mini } from '$lib/player/mini.svelte';
import { api } from '$lib/api/client';
import { lookAhead, openAsset, reopenAsset, stepBack, stepForward } from '$lib/player/asset-view';
import { run } from '$lib/player/run.svelte';
import { dwell, PICTURE_SECONDS } from '$lib/player/dwell.svelte';
import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import { libraryChanges } from '$lib/library/changes.svelte';
import { toasts } from '$lib/shell/toasts.svelte';
import { beside } from '$lib/theater/beside.svelte';
import { rememberTheaterAudioEnd, theaterAudioEnd } from '$lib/shell/interface-state.svelte';

const panelSource = (): string =>
	['MiniPlayer.svelte', 'MiniBar.svelte', 'MiniOverlay.svelte']
		.map((name) => readFileSync(join(dirname(fileURLToPath(import.meta.url)), name), 'utf8'))
		.join('\n');

const CLIP = (id: string) => ({ id, runs: true });

let host: HTMLElement;
let mounted: Record<string, unknown> | null = null;

function takeDown() {
	if (mounted) unmount(mounted);
	mounted = null;
	host?.remove();
}

beforeEach(() => {
	vi.clearAllMocks();
	pageState.current = {};
	mini.close();
	openAsset('nothing', []);
	run.shuffle = false;
});

afterEach(() => {
	takeDown();
	mini.close();
	served.plan = { ...served.plan, route: 'direct', reason: 'plays as it is', unreadable: null };
	served.detail = {};
});

async function show(asset: { id: string; mediaType?: string; sprite?: null }) {
	takeDown();
	mini.open(asset, { width: 1400, height: 900 });
	host = document.createElement('div');
	document.body.append(host);
	mounted = mount(MiniPlayer, { target: host, props: {} });
	await Promise.resolve();
	await Promise.resolve();
	flushSync();
	return host;
}

function button(label: string): HTMLElement | null {
	const glyph = host.querySelector(`[aria-label="${label}"]`);
	return (glyph as HTMLElement | null)?.closest('button') ?? null;
}

describe('a clip in the panel', () => {
	it('draws the timeline, and it is the one every other surface uses', async () => {
		await show({ id: 'asset-1', mediaType: 'video' });

		expect(host.querySelector('.timeline input[type="range"]')).not.toBeNull();
	});

	it('draws no player bar behind it', async () => {
		await show({ id: 'asset-1', mediaType: 'video' });

		expect(host.querySelector('[aria-label="Playback controls"]')).toBeNull();
	});

	it('keeps the hairline the player itself draws', async () => {
		await show({ id: 'asset-1', mediaType: 'video' });

		expect(host.querySelector('.player-progress')).not.toBeNull();
	});

	it('has a play control in the middle of the picture', async () => {
		await show({ id: 'asset-1', mediaType: 'video' });

		expect(button('Play')).not.toBeNull();
	});

	it('says why a file is being converted, as the mark the file page draws', async () => {
		served.plan = {
			...served.plan,
			route: 'transcode',
			reason: "Your browser can't play VP9, so Sift is converting the file as you watch."
		};
		await show({ id: 'asset-1', mediaType: 'video' });

		expect(button('Why Sift is transcoding this file')).not.toBeNull();
		expect(host.textContent).toContain('converting the file as you watch');
	});

	it('leaves the picture to the sentence on a file Sift cannot reach', async () => {
		served.plan = { ...served.plan, unreadable: 'gone' };
		await show({ id: 'asset-1', mediaType: 'video' });

		expect(host.textContent).toContain("Sift can't find this file");
		expect(button('Play')).toBeNull();
		expect(host.querySelector('.timeline')).toBeNull();
		expect(host.querySelector('.what')?.textContent).toBe('Not playing');

		served.plan = { ...served.plan, unreadable: null };
		await show({ id: 'asset-1', mediaType: 'video' });
		expect(button('Play')).not.toBeNull();
		expect(host.querySelector('.what')?.textContent).toBe('Paused');
	});

	it('draws no mark on a file that plays as it is', async () => {
		await show({ id: 'asset-1', mediaType: 'video' });

		expect(button('Why Sift is transcoding this file')).toBeNull();
	});
});

describe('a file deleted elsewhere', () => {
	it('leaves the corner panel when its re-read says it is gone', async () => {
		await show({ id: 'asset-gone', mediaType: 'video' });
		vi.mocked(api.get).mockRejectedValueOnce({ status: 404 });
		libraryChanges.changed();
		flushSync();
		await vi.waitFor(() => expect(mini.asset).toBeNull());
	});

	it('stays when the re-read answers', async () => {
		await show({ id: 'asset-here', mediaType: 'video' });
		libraryChanges.changed();
		flushSync();
		await Promise.resolve();
		expect(mini.asset?.id).toBe('asset-here');
	});
});

describe('a picture in the panel', () => {
	it('draws the picture itself', async () => {
		await show({ id: 'asset-7', mediaType: 'image' });

		expect(host.querySelector('img')?.getAttribute('src')).toBe('/api/assets/asset-7/stream');
	});

	it('draws a picture for a GIF too', async () => {
		await show({ id: 'asset-8', mediaType: 'gif' });

		expect(host.querySelector('img')).not.toBeNull();
		expect(host.querySelector('video')).toBeNull();
	});

	it('has no timeline and nothing to press', async () => {
		await show({ id: 'asset-7', mediaType: 'image' });

		expect(host.querySelector('.timeline')).toBeNull();
		expect(button('Play')).toBeNull();
	});

	it('writes a view for a picture reached in the corner', async () => {
		await show({ id: 'asset-7', mediaType: 'image' });

		const views = vi
			.mocked(api.post)
			.mock.calls.filter(([path]) => path === '/assets/asset-7/view');
		expect(views).toHaveLength(1);
		expect((views[0][1] as { body: Record<string, unknown> }).body).toMatchObject({
			screen: 'corner',
			watch_ms: 0
		});
	});

	it('carries the panel sitting on for a picture handed over, and reports it on the way out', async () => {
		const handed = {
			asset: 'asset-7',
			id: 'the-panel-sitting',
			from: performance.now(),
			sent: 0,
			place: { screen: 'panel' as const, opened_from: 'library' as const },
			magnified: false,
			filled: 0
		};
		takeDown();
		mini.open({ id: 'asset-7', mediaType: 'image', sitting: handed }, { width: 1400, height: 900 });
		host = document.createElement('div');
		document.body.append(host);
		mounted = mount(MiniPlayer, { target: host, props: {} });
		flushSync();
		expect(vi.mocked(api.post)).not.toHaveBeenCalled();

		takeDown();

		const views = vi
			.mocked(api.post)
			.mock.calls.filter(([path]) => path === '/assets/asset-7/view');
		expect(views).toHaveLength(1);
		expect((views[0][1] as { body: Record<string, unknown> }).body).toMatchObject({
			sitting: 'the-panel-sitting',
			already_reported_ms: 0,
			screen: 'panel'
		});
	});

	it('leaves the space bar alone', async () => {
		await show({ id: 'asset-7', mediaType: 'image' });

		const press = new KeyboardEvent('keydown', { key: ' ', bubbles: true, cancelable: true });
		window.dispatchEvent(press);

		expect(press.defaultPrevented).toBe(false);
	});

	it('answers the key that takes it back to full size', async () => {
		await show({ id: 'asset-7', mediaType: 'image' });

		const press = new KeyboardEvent('keydown', { key: 'i', bubbles: true, cancelable: true });
		window.dispatchEvent(press);
		flushSync();

		expect(press.defaultPrevented).toBe(true);
	});
});

describe('the panel-s own chrome', () => {
	it('puts the way back at the far end from the way out', async () => {
		await show({ id: 'asset-1', mediaType: 'video' });
		const labels = [...host.querySelectorAll('.grip button')].map((one) =>
			one.getAttribute('aria-label')
		);

		expect(labels[0]).toBe('Back to full size');
		expect(labels.at(-1)).toBe('Close');
	});

	it('says what it is holding rather than saying every file is playing', async () => {
		await show({ id: 'asset-1', mediaType: 'video' });
		const video = host.querySelector('video');
		video?.dispatchEvent(new Event('play'));
		flushSync();
		expect(host.querySelector('.what')?.textContent).toBe('Playing');
		video?.dispatchEvent(new Event('pause'));
		flushSync();
		expect(host.querySelector('.what')?.textContent).toBe('Paused');

		await show({ id: 'asset-7', mediaType: 'image' });
		expect(host.querySelector('.what')?.textContent).toBe('Showing');
	});

	it('carries these controls and no others', async () => {
		await show({ id: 'asset-1', mediaType: 'video' });

		const labels = [...host.querySelectorAll('.grip button')].map((one) =>
			one.getAttribute('aria-label')
		);

		expect(labels).toEqual(['Back to full size', 'Open audio player', 'Close']);
	});

	it('offers Keep on top only in the Sift app, and hands the clip to that window', async () => {
		const openPopout = vi.fn(async () => true);
		window.sift = { openPopout };
		try {
			await show({ id: 'asset-1', mediaType: 'video' });
			const labels = [...host.querySelectorAll('.grip button')].map((one) =>
				one.getAttribute('aria-label')
			);
			expect(labels).toEqual(['Back to full size', 'Open audio player', 'Keep on top', 'Close']);

			button('Keep on top')?.click();
			await vi.waitFor(() => expect(mini.asset).toBeNull());
			expect(openPopout).toHaveBeenCalledWith({
				asset: 'asset-1',
				at: 0,
				paused: expect.any(Boolean),
				shape: null
			});
		} finally {
			delete window.sift;
		}
	});
});

describe('the audio-only bar', () => {
	it('is offered for a clip and not for a picture', async () => {
		await show({ id: 'asset-1', mediaType: 'video' });
		expect(button('Open audio player')).not.toBeNull();

		await show({ id: 'asset-7', mediaType: 'image' });
		expect(button('Open audio player')).toBeNull();
	});

	it('keeps the same player when the panel becomes the bar and back', async () => {
		await show({ id: 'asset-1', mediaType: 'video' });
		const video = host.querySelector('video');

		button('Open audio player')?.click();
		flushSync();

		expect(host.querySelector('section.mini')?.classList.contains('bar')).toBe(true);
		expect(host.querySelector('video'), 'the sound stopped with the picture').toBe(video);
		expect(button('Open mini player')).not.toBeNull();
		expect(button('Pause') ?? button('Play')).not.toBeNull();

		button('Open mini player')?.click();
		flushSync();

		expect(host.querySelector('section.mini')?.classList.contains('bar')).toBe(false);
		expect(host.querySelector('video')).toBe(video);
	});

	it('goes down to the bar on A and back up to the panel on the next A', async () => {
		await show({ id: 'asset-1', mediaType: 'video' });
		const video = host.querySelector('video');

		const down = new KeyboardEvent('keydown', { key: 'a', bubbles: true, cancelable: true });
		window.dispatchEvent(down);
		flushSync();
		expect(down.defaultPrevented).toBe(true);
		expect(mini.bar).toBe(true);
		expect(host.querySelector('video'), 'the sound stopped with the picture').toBe(video);

		window.dispatchEvent(new KeyboardEvent('keydown', { key: 'A', bubbles: true }));
		flushSync();
		expect(mini.bar).toBe(false);
		expect(mini.asset?.id).toBe('asset-1');
	});

	it('says what the mute key did in the corner, on the panel and on the Audio player', async () => {
		await show({ id: 'asset-1', mediaType: 'video' });
		window.dispatchEvent(new KeyboardEvent('keydown', { key: 'm', bubbles: true }));
		flushSync();
		expect(host.querySelector('.key-echoes [aria-label="Muted"]')).not.toBeNull();

		mini.toBar();
		flushSync();
		window.dispatchEvent(new KeyboardEvent('keydown', { key: 'm', bubbles: true }));
		flushSync();
		expect(host.querySelector('.key-echoes [aria-label="Sound on"]')).not.toBeNull();
	});

	it('leaves A alone on a picture, and with Ctrl held (that picks everything)', async () => {
		await show({ id: 'asset-7', mediaType: 'image' });
		const press = new KeyboardEvent('keydown', { key: 'a', bubbles: true, cancelable: true });
		window.dispatchEvent(press);
		expect(press.defaultPrevented).toBe(false);

		await show({ id: 'asset-1', mediaType: 'video' });
		window.dispatchEvent(new KeyboardEvent('keydown', { key: 'a', ctrlKey: true, bubbles: true }));
		flushSync();
		expect(mini.bar).toBe(false);
	});

	it('does not hold a picture as a bar', () => {
		mini.open({ id: 'asset-7', mediaType: 'image' }, { width: 1400, height: 900 }, { bar: true });
		expect(mini.bar).toBe(false);
	});
});

describe('the key badge on the audio-only bar', () => {
	it('stands on the strip-s small picture, never over the transport', () => {
		const source = panelSource();
		const picture = /\.mini\.bar \.screen \{\s*grid-area: (\w+);/.exec(source);
		const badge = /\.mini\.bar \.key-echoes \{\s*grid-area: (\w+);/.exec(source);
		const transport = /\.transport \{\s*grid-area: (\w+);/.exec(source);
		expect(picture).not.toBeNull();
		expect(transport).not.toBeNull();
		expect(badge?.[1]).toBe(picture?.[1]);
		expect(badge?.[1]).not.toBe(transport?.[1]);
	});
});

describe('docked above the tabs at a phone width', () => {
	afterEach(() => {
		phoneWidth.yes = false;
	});

	it('is the strip, not the panel, with play and the two ways out a finger can hit', async () => {
		phoneWidth.yes = true;
		openAsset('asset-1', ['asset-0', 'asset-1', 'asset-2'].map(CLIP));
		await show({ id: 'asset-1', mediaType: 'video' });

		const panel = host.querySelector('section.mini');
		expect(panel?.classList.contains('docked')).toBe(true);
		expect(panel?.classList.contains('bar')).toBe(true);
		const strip = (label: string) =>
			host.querySelector(`.transport [aria-label="${label}"], .ends [aria-label="${label}"]`);
		expect(strip('Pause') ?? strip('Play')).not.toBeNull();
		expect(strip('Back to full size')).not.toBeNull();
		expect(strip('Close')).not.toBeNull();
		expect(strip('Previous')).toBeNull();
		expect(strip('Next')).toBeNull();
		expect(host.querySelectorAll('.transport button'), 'Play alone').toHaveLength(1);
		expect(strip('Open mini player')).toBeNull();
	});

	it('stands at the foot while it is there, so the selection bar rises above it', async () => {
		phoneWidth.yes = true;
		const height = Object.getOwnPropertyDescriptor(HTMLElement.prototype, 'offsetHeight');
		Object.defineProperty(HTMLElement.prototype, 'offsetHeight', {
			configurable: true,
			get(this: HTMLElement) {
				return this.matches('section.mini') ? 96 : 0;
			}
		});
		try {
			await show({ id: 'asset-1', mediaType: 'video' });
			const root = document.documentElement;
			expect(root.style.getPropertyValue('--foot-under-selection')).toBe(
				'calc(96px + 1 * var(--space-2))'
			);

			takeDown();
			expect(root.style.getPropertyValue('--foot-under-selection')).toBe('0px');
		} finally {
			if (height) Object.defineProperty(HTMLElement.prototype, 'offsetHeight', height);
		}
	});

	it('has no play for a picture', async () => {
		phoneWidth.yes = true;
		await show({ id: 'asset-7', mediaType: 'image' });

		expect(host.querySelector('section.mini')?.classList.contains('docked')).toBe(true);
		expect(button('Pause') ?? button('Play')).toBeNull();
	});

	it("starts a picture's strip at the picture, with no empty column before it", async () => {
		phoneWidth.yes = true;
		await show({ id: 'asset-7', mediaType: 'image' });

		const panel = host.querySelector('section.mini')!;
		expect(panel.querySelector('.transport'), 'an empty transport is still drawn').toBeNull();
		expect(panel.classList.contains('bare')).toBe(true);
	});

	it("keeps a clip's Play on its strip", async () => {
		phoneWidth.yes = true;
		await show({ id: 'asset-1', mediaType: 'video' });

		const panel = host.querySelector('section.mini')!;
		expect(panel.querySelector('.transport')).not.toBeNull();
		expect(panel.classList.contains('bare')).toBe(false);
	});

	it('lays the docked strip out in the bar order, the picture first and the name taking what is left', () => {
		const source = panelSource().replace(/\s+/g, ' ');
		expect(source).toContain(
			"grid-template-columns: auto minmax(0, 1fr) auto auto; grid-template-areas: 'line line line line' 'picture title transport ends'; }"
		);
		expect(source).toContain(
			".mini.docked.bare { grid-template-columns: auto minmax(0, 1fr) auto; grid-template-areas: 'line line line' 'picture title ends'; }"
		);
	});

	it('stays the panel on a wide window', async () => {
		await show({ id: 'asset-1', mediaType: 'video' });

		expect(host.querySelector('section.mini')?.classList.contains('docked')).toBe(false);
		expect(document.documentElement.style.getPropertyValue('--foot-under-selection')).not.toContain(
			'calc('
		);
	});

	it('stands at the foot as the Audio player on a wide window, and not as the corner panel', async () => {
		const height = Object.getOwnPropertyDescriptor(HTMLElement.prototype, 'offsetHeight');
		Object.defineProperty(HTMLElement.prototype, 'offsetHeight', {
			configurable: true,
			get(this: HTMLElement) {
				return this.matches('section.mini') ? 72 : 0;
			}
		});
		try {
			await show({ id: 'asset-1', mediaType: 'video' });
			const under = () => document.documentElement.style.getPropertyValue('--foot-under-selection');
			expect(under()).not.toContain('calc(');

			mini.toBar();
			flushSync();
			expect(under()).toBe('calc(72px + 1 * var(--space-2))');
		} finally {
			if (height) Object.defineProperty(HTMLElement.prototype, 'offsetHeight', height);
		}
	});

	it('stands on the tab bar by the one height the tab bar is drawn at', () => {
		const source = panelSource();
		const docked = source.slice(source.indexOf('.mini.docked {'));
		expect(docked).toMatch(
			/^\.mini\.docked \{\s*inset-block-end: calc\(\s*var\(--tab-bar-height\) \+ var\(--safe-bottom\) \+ var\(--space-2\)/
		);
		expect(source).not.toMatch(/52px|53px/);
	});
});

describe('resizing the panel', () => {
	function drag(grip: string, byX: number, byY: number) {
		const corner = host.querySelector(`.corner.${grip}`) as HTMLElement;
		corner.setPointerCapture = () => {};
		corner.releasePointerCapture = () => {};
		corner.dispatchEvent(
			new PointerEvent('pointerdown', { button: 0, clientX: 0, clientY: 0, bubbles: true })
		);
		flushSync();
		corner.dispatchEvent(
			new PointerEvent('pointermove', { clientX: byX, clientY: byY, bubbles: true })
		);
		flushSync();
	}

	it('resizes freely while the shape of what it holds is not known', async () => {
		await show({ id: 'asset-1', mediaType: 'video' });
		const before = { ...mini.place };

		drag('e', -40, 30);

		expect(mini.place.width).toBe(before.width - 40);
		expect(mini.place.height).toBe(before.height);
	});

	it('keeps the shape once the browser has read it', async () => {
		await show({ id: 'asset-1', mediaType: 'video' });
		mini.shape = 2;
		const before = { ...mini.place };

		drag('e', -40, 0);

		expect(mini.place.width).toBe(before.width - 40);
		expect(mini.place.height).toBe((before.width - 40) / 2);
	});
});

describe('the panel under a pointer, and on its way out', () => {
	const at = (kind: string, x = 0, y = 0) =>
		new PointerEvent(kind, { bubbles: true, button: 0, pointerId: 1, clientX: x, clientY: y });

	beforeEach(() => {
		for (const name of ['setPointerCapture', 'releasePointerCapture'] as const)
			Object.defineProperty(Element.prototype, name, {
				value: () => {},
				writable: true,
				configurable: true
			});
	});

	it('is moved by its bar, and stays where it is let go', async () => {
		await show({ id: 'asset-1', mediaType: 'video' });
		mini.place = { ...mini.place, x: 400, y: 300 };
		flushSync();
		const bar = host.querySelector('[aria-label="Move the mini player"]')!;

		bar.dispatchEvent(at('pointerdown', 500, 310));
		bar.dispatchEvent(at('pointermove', 460, 290));
		bar.dispatchEvent(at('pointerup', 460, 290));
		const left = { x: mini.place.x, y: mini.place.y };
		expect(left).toEqual({ x: 360, y: 280 });

		bar.dispatchEvent(at('pointermove', 100, 100));
		expect({ x: mini.place.x, y: mini.place.y }).toEqual(left);
	});

	it('keeps its controls for a second after the pointer leaves', async () => {
		await show({ id: 'asset-1', mediaType: 'video' });
		vi.useFakeTimers();
		try {
			const panel = host.querySelector('section')!;
			panel.dispatchEvent(at('pointerenter'));
			panel.dispatchEvent(at('pointermove'));
			expect(mini.chromeUp).toBe(true);
			panel.dispatchEvent(at('pointerleave'));
			vi.advanceTimersByTime(900);
			expect(mini.chromeUp).toBe(true);
			vi.advanceTimersByTime(200);
			expect(mini.chromeUp).toBe(false);
		} finally {
			vi.useRealTimers();
		}
	});

	it('goes back to full size on a double-click', async () => {
		await show({ id: 'asset-1', mediaType: 'video' });
		host.querySelector('.screen')!.dispatchEvent(new MouseEvent('dblclick', { bubbles: true }));
		await vi.waitFor(() => expect(mini.showing).toBe(false));
	});

	it('takes the shape of a picture once it is read, and keeps its middle size', async () => {
		await show({ id: 'asset-7', mediaType: 'image' });
		const picture = host.querySelector<HTMLImageElement>('.screen img')!;
		Object.defineProperty(picture, 'naturalWidth', { value: 3000 });
		Object.defineProperty(picture, 'naturalHeight', { value: 1000 });
		picture.dispatchEvent(new Event('load'));
		flushSync();
		await vi.waitFor(() => expect(mini.shape).toBe(3));
		expect(mini.place.width / mini.place.height).toBeCloseTo(3, 1);
	});

	const saving = () =>
		window.dispatchEvent(
			new KeyboardEvent('keydown', { key: 's', ctrlKey: true, bubbles: true, cancelable: true })
		);

	it('saves what it holds on Ctrl and S', async () => {
		served.detail = { id: 'asset-1', original_filename: 'harbour.mp4' };
		await show({ id: 'asset-1', mediaType: 'video' });
		saving();
		await vi.waitFor(() =>
			expect(saved).toHaveBeenCalledWith(expect.objectContaining({ id: 'asset-1' }))
		);
	});

	it('says so when the file could not be read to be saved', async () => {
		await show({ id: 'asset-1', mediaType: 'video' });
		const said = vi.spyOn(toasts, 'show');
		vi.mocked(api.get).mockRejectedValueOnce(new Error('gone'));
		saving();
		await vi.waitFor(() =>
			expect(said).toHaveBeenCalledWith(
				"Sift couldn't save the file. Try again.",
				expect.objectContaining({ tone: 'error' })
			)
		);
		expect(saved).not.toHaveBeenCalled();
	});

	it('takes a wall back to Theater, and hands it over', async () => {
		takeDown();
		mini.openWall({ width: 1400, height: 900 });
		host = document.createElement('div');
		document.body.append(host);
		mounted = mount(MiniPlayer, { target: host, props: {} });
		flushSync();
		button('Back to full size')!.click();
		expect(goto).toHaveBeenCalledWith('/theater');
		expect(mini.showing).toBe(false);
	});
});

describe('stepping onto a file that is hidden', () => {
	async function stepToHidden(): Promise<void> {
		openAsset('asset-1', ['asset-0', 'asset-1', 'asset-9', 'asset-10'].map(CLIP));
		served.detail = { id: 'asset-9', media_type: '', concealed: true, added_at: 0 };
		await show({ id: 'asset-1', mediaType: 'video' });

		button('Next')?.click();
		await Promise.resolve();
		await Promise.resolve();
		await Promise.resolve();
		flushSync();
	}

	it('says so where the picture would be, rather than pointing a picture at bytes it cannot have', async () => {
		await stepToHidden();

		expect(host.textContent).toContain(
			'This file is hidden. Unlock Hidden with your PIN to see it.'
		);
		expect(host.querySelector('img')).toBeNull();
		expect(host.querySelector('video')).toBeNull();
	});

	it('keeps the panel, its strip and its size', async () => {
		const before = { ...mini.place };

		await stepToHidden();

		expect(host.querySelector('.mini')).not.toBeNull();
		expect(
			[...host.querySelectorAll('.grip button')].map((one) => one.getAttribute('aria-label'))
		).toEqual(['Back to full size', 'Close']);
		expect(host.querySelectorAll('.corner').length).toBe(8);
		expect(mini.place.width).toBe(before.width);
		expect(mini.place.height).toBe(before.height);
	});

	it('keeps the way on, which is the only way back off a hidden file', async () => {
		await stepToHidden();

		expect(button('Previous')).not.toBeNull();
		expect(button('Next')).not.toBeNull();
	});

	it('says Hidden rather than claiming to be showing something', async () => {
		await stepToHidden();

		expect(host.querySelector('.what')?.textContent).toBe('Hidden');
	});

	it('reads again a file the library changed under after the panel looked ahead to it', async () => {
		openAsset('asset-1', ['asset-0', 'asset-1', 'asset-9', 'asset-10'].map(CLIP));
		served.detail = { id: 'asset-9', media_type: 'video', concealed: false, added_at: 0 };
		await show({ id: 'asset-1', mediaType: 'video' });
		lookAhead('asset-1');
		await vi.waitFor(() =>
			expect(vi.mocked(api.get).mock.calls.map(([path]) => path)).toContain('/assets/asset-9')
		);
		for (let turn = 0; turn < 5; turn += 1) await Promise.resolve();

		served.detail = { id: 'asset-9', media_type: '', concealed: true, added_at: 0 };
		libraryChanges.changed();
		button('Next')?.click();

		await vi.waitFor(() => {
			flushSync();
			expect(host.querySelector('.what')?.textContent).toBe('Hidden');
		});
		expect(host.querySelector('video')).toBeNull();
	});
});

describe('stepping past a file the server will not give', () => {
	const said = vi.spyOn(toasts, 'show');
	const reads = () => vi.mocked(api.get).mock.calls.map(([path]) => path);

	async function among(status: number | undefined, ...refused: string[]): Promise<void> {
		openAsset('asset-2', ['asset-0', 'asset-1', 'asset-2', 'asset-3', 'asset-4'].map(CLIP));
		vi.mocked(api.get).mockImplementation(async (path: string) => {
			const id = path.split('/').pop() ?? '';
			if (refused.includes(id)) throw Object.assign(new Error('no'), { status });
			return { id, media_type: 'video', concealed: false, added_at: 0 };
		});
		await show({ id: 'asset-2', mediaType: 'video' });
		vi.mocked(api.get).mockClear();
		said.mockClear();
	}

	afterEach(() => {
		vi.mocked(api.get).mockImplementation(async () => served.detail);
		run.shuffle = false;
		run.reset();
	});

	it.each([
		['Next', 'asset-3', 'asset-4', 404],
		['Next', 'asset-3', 'asset-4', 403],
		['Previous', 'asset-1', 'asset-0', 404]
	])('%s goes past %s to %s on a %i, in silence', async (label, refused, to, status) => {
		await among(status, refused);

		button(label)?.click();

		await vi.waitFor(() => expect(mini.asset?.id).toBe(to));
		expect(said).not.toHaveBeenCalled();
		expect(label === 'Next' ? stepBack(to) : await stepForward(to)).toBe('asset-2');
	});

	it('stays on the file it has where nothing further is given, and takes the way on away', async () => {
		await among(404, 'asset-3', 'asset-4');

		button('Next')?.click();
		await vi.waitFor(() => {
			flushSync();
			expect(button('Next')).toBeNull();
		});

		expect(mini.asset?.id).toBe('asset-2');
		expect(reads()).toEqual(['/assets/asset-3', '/assets/asset-4']);
		expect(said).not.toHaveBeenCalled();
	});

	it('ends with Shuffle on too, once every file has been refused', async () => {
		run.shuffle = true;
		await among(404, 'asset-0', 'asset-1', 'asset-3', 'asset-4');

		button('Next')?.click();

		await vi.waitFor(() => expect(new Set(reads()).size).toBe(4));
		for (let turn = 0; turn < 9; turn += 1) await Promise.resolve();
		expect(reads()).toHaveLength(4);
		expect(mini.asset?.id).toBe('asset-2');
	});

	it('goes past one in the Audio player, met after a picture', async () => {
		await among(404, 'asset-3');
		mini.toBar();
		flushSync();

		window.dispatchEvent(
			new KeyboardEvent('keydown', { key: 'ArrowRight', ctrlKey: true, cancelable: true })
		);

		await vi.waitFor(() => expect(mini.asset?.id).toBe('asset-4'));
		expect(said).not.toHaveBeenCalled();
	});

	it('passes the refused one alone, where a picture stood before it', async () => {
		await among(404, 'asset-4');
		const given = vi.mocked(api.get).getMockImplementation();
		vi.mocked(api.get).mockImplementation(async (path: string) => ({
			...((await given?.(path as never)) as object),
			...(path === '/assets/asset-3' ? { media_type: 'image' } : {})
		}));
		mini.toBar();
		flushSync();

		window.dispatchEvent(
			new KeyboardEvent('keydown', { key: 'ArrowRight', ctrlKey: true, cancelable: true })
		);

		await vi.waitFor(() => expect(reads()).toContain('/assets/asset-4'));
		for (let turn = 0; turn < 9; turn += 1) await Promise.resolve();
		expect(reads().filter((path) => path === '/assets/asset-4')).toHaveLength(1);
		expect(await stepForward('asset-2')).toBe('asset-3');
	});

	it.each([
		['Next', 'next'],
		['Previous', 'previous']
	])(
		'says a failed %s without claiming the file is gone, and keeps it in the run',
		async (label, which) => {
			await among(undefined, 'asset-1', 'asset-3');

			button(label)?.click();

			await vi.waitFor(() =>
				expect(said).toHaveBeenCalledWith(`Sift couldn't open the ${which} file. Try again.`, {
					tone: 'error',
					failure: expect.anything()
				})
			);
			expect(mini.asset?.id).toBe('asset-2');
			expect(await stepForward('asset-2')).toBe('asset-3');
		}
	);
});

it('leaves the sentence on a hidden file clear of the arrows', () => {
	const read = (name: string) =>
		readFileSync(join(dirname(fileURLToPath(import.meta.url)), name), 'utf8');
	const overlay = read('MiniOverlay.svelte');
	const inset = overlay.match(/\.edge\.back\) \{\s*inset-inline-start: (var\(--[\w-]+\));/)?.[1];
	const button = read('../common/Button.svelte');
	const size = button.match(/\.btn\.icon-only\.medium \{\s*inline-size: (var\(--[\w-]+\));/)?.[1];
	expect(overlay).not.toMatch(/tap\) \{[^}]*(inline|block)-size/);
	expect(inset && size).toBeTruthy();
	for (const name of ['MiniPlayer.svelte', 'PopoutWindow.svelte', 'FileUnreachable.svelte']) {
		const veiled = read(name).match(/\.(?:veiled|small) \{[^}]*\}/)?.[0];
		expect(veiled, name).toContain(`calc(${inset} + ${size} + `);
	}
});

describe('Ctrl and an arrow in the corner panel', () => {
	it.each(['image', 'video'])('walks the list either way on a %s', async (mediaType) => {
		const asked = () => vi.mocked(api.get).mock.calls.map(([path]) => path);
		for (const [key, to] of [
			['ArrowRight', 'asset-2'],
			['ArrowLeft', 'asset-0']
		]) {
			openAsset('asset-1', ['asset-0', 'asset-1', 'asset-2'].map(CLIP));
			served.detail = { id: to, media_type: mediaType, concealed: false, added_at: 0 };
			await show({ id: 'asset-1', mediaType });
			vi.mocked(api.get).mockClear();

			window.dispatchEvent(new KeyboardEvent('keydown', { key, ctrlKey: true, cancelable: true }));
			await vi.waitFor(() => expect(asked()).toContain(`/assets/${to}`));
		}
	});
});

describe('the Audio player walking onto a picture', () => {
	it('passes it by to the next clip, and stays the Audio player', async () => {
		openAsset('asset-1', ['asset-0', 'asset-1', 'asset-2', 'asset-3'].map(CLIP));
		const kinds: Record<string, string> = { 'asset-2': 'image', 'asset-3': 'video' };
		vi.mocked(api.get).mockImplementation(async (path: string) => {
			const id = path.split('/').pop() ?? '';
			return { id, media_type: kinds[id] ?? 'video', concealed: false, added_at: 0 };
		});
		await show({ id: 'asset-1', mediaType: 'video' });
		mini.toBar();
		flushSync();

		window.dispatchEvent(
			new KeyboardEvent('keydown', { key: 'ArrowRight', ctrlKey: true, cancelable: true })
		);
		await vi.waitFor(() => expect(mini.asset?.id).toBe('asset-3'));
		expect(mini.bar, 'the picture turned it back into the panel').toBe(true);
	});
});

describe('Hidden shut on the file in the Audio player', () => {
	const position = () =>
		host.querySelector('.bar-timeline input[type="range"]') as HTMLInputElement | null;

	async function veiledMidway(): Promise<void> {
		await show({ id: 'asset-1', mediaType: 'video' });
		mini.toBar();
		flushSync();
		const video = host.querySelector('video')!;
		Object.defineProperty(video, 'duration', { configurable: true, value: 10 });
		video.dispatchEvent(new Event('loadedmetadata'));
		video.currentTime = 8;
		video.dispatchEvent(new Event('play'));
		video.dispatchEvent(new Event('timeupdate'));
		flushSync();
		expect(position()?.value).toBe('8');
		mini.veil('asset-1');
		flushSync();
	}

	it('stops the clip and takes its picture, its poster and its clock away immediately', async () => {
		await veiledMidway();

		expect(host.querySelector('video')).toBeNull();
		expect(host.querySelector('img')).toBeNull();
		expect(host.querySelector('.screen .withheld [aria-label="Hidden"]')).not.toBeNull();
		expect(position()?.value).toBe('0');
		expect(host.querySelector('.bar-timeline .time')).toBeNull();
		expect(host.querySelector('[aria-label="Pause"]')).toBeNull();
	});

	it('goes back to full size from the start, not from where the hidden clip had got to', async () => {
		await veiledMidway();

		button('Back to full size')?.click();

		expect(reopenAsset).toHaveBeenCalledWith('asset-1', undefined);
	});

	it('stays the Audio player, named Hidden, every control dimmed for the reason', async () => {
		await veiledMidway();

		expect(host.querySelector('.mini')?.getAttribute('aria-label')).toBe('Audio player');
		expect(host.querySelector('.what')?.textContent).toBe('Hidden');
		expect(button('This file is hidden')?.hasAttribute('disabled')).toBe(true);
	});

	it('brings the clip back when Hidden is opened again', async () => {
		await veiledMidway();

		mini.unveil({ id: 'asset-1', mediaType: 'video' });
		await Promise.resolve();
		await Promise.resolve();
		flushSync();

		expect(host.querySelector('video')).not.toBeNull();
		expect(host.querySelector('.withheld')).toBeNull();
	});
});

describe('the mark over the picture', () => {
	const source = panelSource();

	it('starts below the header strip rather than inside it', () => {
		const at = source.indexOf('\t.notice {\n');
		expect(at).toBeGreaterThan(-1);
		const rule = source.slice(at, source.indexOf('\n\t}', at));
		expect(rule).toContain('inset-block-start: calc(var(--grip-band, 28px) + var(--space-2));');
	});

	it('measures that strip in one place, which both rules read', () => {
		expect(source).toContain('--grip-band: 28px;');
		expect(source).toContain('block-size: var(--grip-band);');
	});
});

describe('the progress line along the bottom', () => {
	const read = (...parts: string[]) =>
		readFileSync(join(dirname(fileURLToPath(import.meta.url)), ...parts), 'utf8');
	const panel = panelSource();
	const stage = read('MediaStage.svelte');

	const rule = (source: string, selector: string): string => {
		const start = source.indexOf(`\t${selector} {\n`);
		expect(start, `no rule for ${selector}`).toBeGreaterThanOrEqual(0);
		return source.slice(start, source.indexOf('\n\t}', start));
	};

	it.each([
		['the corner panel', panel, '.screen.screen :global(.player-progress)'],
		['the full-size stage', stage, '.stage :global(.player-progress)']
	])('%s puts the line ON the edge and leaves its ends to the line', (_name, source, selector) => {
		const body = rule(source, selector);
		expect(body).toContain('inset-block-end: 0;');
		expect(body).not.toContain('inset-inline');
		expect(body).not.toContain('var(--space-2)');
		expect(body).not.toMatch(/\binset:/);
		expect(body).not.toContain('border-radius');
	});

	it('works out its ends from the corner and its own thickness, where the top row meets the curve', () => {
		const line = rule(read('Player.svelte'), '.player-progress');
		expect(line).toContain('--corner: calc(var(--frame-corner, 0px) / 1px);');
		expect(line).toContain('--thickness: calc(var(--progress-line) / 1px);');
		expect(line.match(/inset-inline/g)).toHaveLength(1);
		const ends = line.slice(line.indexOf('inset-inline')).replace(/\s+/g, ' ');
		expect(ends).toContain('var(--corner) - sqrt(');
		expect(ends).toContain(
			'max( 0, var(--corner) * var(--corner) - (var(--corner) - var(--thickness))'
		);
	});

	it('has each frame publish the corner its rounding reads', () => {
		expect(rule(panel, '.mini')).toContain('--frame-corner: var(--radius-md);');
		expect(rule(panel, '.mini')).toContain('border-radius: var(--frame-corner);');
		expect(rule(stage, '.stage')).toContain(
			'--frame-corner: var(--stage-radius, var(--radius-xl));'
		);
		expect(rule(stage, '.stage')).toContain('border-radius: var(--frame-corner);');
	});

	it('keeps the corner panel timeline clear of the curves by that same corner', () => {
		expect(rule(panel, '.timeline-slot')).toContain(
			'inset-inline: var(--frame-corner, var(--radius-md));'
		);
	});

	it('draws the corner panel hairline as a ring inside the box, so the line can be the edge', () => {
		expect(rule(panel, '.mini')).not.toMatch(/\bborder:/);
		const ring = rule(panel, '.mini::after');
		expect(ring).toContain('border: 1px solid var(--sift-line);');
		expect(ring).toContain('pointer-events: none;');
	});

	it('draws the line at one thickness in the player and on a tile', () => {
		expect(rule(read('Player.svelte'), '.player-progress')).toContain(
			'block-size: var(--progress-line);'
		);
		expect(rule(read('..', 'Tile.svelte'), '.progress')).toContain(
			'block-size: var(--progress-line);'
		);
	});
});

describe('handing a clip over from the full-size view', () => {
	async function handOver(state: Record<string, unknown>) {
		pageState.current = { asset: 'asset-1', ...state };
		takeDown();
		mini.open(
			{ id: 'asset-1', mediaType: 'video' },
			{ width: 1400, height: 900 },
			{ handover: true }
		);
		host = document.createElement('div');
		document.body.append(host);
		mounted = mount(MiniPlayer, { target: host, props: {} });
		await Promise.resolve();
		await Promise.resolve();
		flushSync();
	}

	it('leaves a page opened cold for the library rather than stepping back out of Sift', async () => {
		const back = vi.spyOn(window.history, 'back').mockImplementation(() => {});
		await handOver({ direct: true });
		expect(goto).toHaveBeenCalledWith('/browse');
		expect(back).not.toHaveBeenCalled();
		back.mockRestore();
	});

	it('steps back to the wall a dialog was opened over', async () => {
		const back = vi.spyOn(window.history, 'back').mockImplementation(() => {});
		await handOver({ direct: false });
		expect(back).toHaveBeenCalledTimes(1);
		expect(goto).not.toHaveBeenCalledWith('/browse');
		back.mockRestore();
	});
});

describe('the panel with Shuffle on', () => {
	async function press(label: 'Next' | 'Previous'): Promise<string> {
		const asked = vi.mocked(api.get);
		asked.mockClear();
		button(label)?.click();
		for (let turn = 0; turn < 4; turn += 1) await Promise.resolve();
		flushSync();
		const path = String(asked.mock.calls.at(-1)?.[0] ?? '');
		return path.replace('/assets/', '');
	}

	let draw: { mockRestore(): void } | null = null;
	function drawAlways(value: number): void {
		draw = vi.spyOn(Math, 'random').mockReturnValue(value);
	}

	afterEach(() => {
		draw?.mockRestore();
		draw = null;
		run.shuffle = false;
		run.reset();
	});

	it('steps to the file the shuffled walk names, and Back to the one just watched', async () => {
		drawAlways(0.99);
		const list = ['asset-0', 'asset-1', 'asset-2', 'asset-3', 'asset-4'].map(CLIP);
		openAsset('asset-1', list);
		run.shuffle = true;
		const first = (await stepForward('asset-1')) as string;
		const second = (await stepForward(first)) as string;
		expect(stepBack(second)).toBe(first);
		served.detail = { id: first, media_type: 'video', added_at: 0 };
		await show({ id: first, mediaType: 'video' });

		expect(second).toBe('asset-2');
		expect(await press('Next')).toBe(second);
	});

	it('goes Back to the file the walk started on, not to the list neighbour', async () => {
		drawAlways(0);
		const list = ['asset-0', 'asset-1', 'asset-2', 'asset-3', 'asset-4'].map(CLIP);
		openAsset('asset-3', list);
		run.shuffle = true;
		const first = (await stepForward('asset-3')) as string;
		served.detail = { id: first, media_type: 'video', added_at: 0 };
		await show({ id: first, mediaType: 'video' });

		expect(first).toBe('asset-1');
		expect(button('Previous')).not.toBeNull();
		expect(await press('Previous')).toBe('asset-3');
	});

	it('draws no Back on the file a shuffled walk starts from', async () => {
		openAsset('asset-1', ['asset-0', 'asset-1', 'asset-2'].map(CLIP));
		run.shuffle = true;
		await show({ id: 'asset-1', mediaType: 'video' });

		expect(button('Previous')).toBeNull();
		expect(button('Next')).not.toBeNull();
	});
});

describe("the Audio player's timeline", () => {
	const source = panelSource();
	const rule = (selector: string): string => {
		const start = source.indexOf(`\t${selector} {\n`);
		expect(start, `no rule for ${selector}`).toBeGreaterThanOrEqual(0);
		return source.slice(start, source.indexOf('\n\t}', start));
	};

	async function bar(seconds = 60): Promise<HTMLVideoElement> {
		await show({ id: 'asset-1', mediaType: 'video' });
		button('Open audio player')?.click();
		flushSync();
		const video = host.querySelector('video') as HTMLVideoElement;
		Object.defineProperty(video, 'duration', { configurable: true, value: seconds });
		video.dispatchEvent(new Event('loadedmetadata'));
		flushSync();
		return video;
	}

	afterEach(() => {
		phoneWidth.yes = false;
	});

	const timeline = () =>
		host.querySelector('.bar-timeline .timeline input[type="range"]') as HTMLInputElement | null;

	it('draws the scrubber every player draws, and no line of its own', async () => {
		await bar();

		expect(timeline(), 'the bar has no timeline to press').not.toBeNull();
		expect(host.querySelector('.played')).toBeNull();
		expect(host.querySelectorAll('input[type="range"][aria-label="Position"]')).toHaveLength(1);
	});

	it('moves the clip to where it is pressed or dragged', async () => {
		const video = await bar();

		const track = timeline()!;
		track.value = '12';
		track.dispatchEvent(new Event('input', { bubbles: true }));
		flushSync();

		expect(video.currentTime).toBe(12);
	});

	it('takes the arrow keys, five seconds a press and once', async () => {
		const video = await bar();
		video.currentTime = 20;
		video.dispatchEvent(new Event('timeupdate'));
		flushSync();

		const track = timeline()!;
		track.focus();
		track.dispatchEvent(
			new KeyboardEvent('keydown', { key: 'ArrowLeft', bubbles: true, cancelable: true })
		);
		flushSync();

		expect(video.currentTime).toBe(15);
	});

	it('says where the clip is at the scrub line-s start and its length at its end', async () => {
		const video = await bar(125);
		video.currentTime = 62;
		video.dispatchEvent(new Event('timeupdate'));
		flushSync();

		expect(host.querySelector('.bar-timeline .time.start')?.textContent).toBe('1:02');
		expect(host.querySelector('.bar-timeline .time.end')?.textContent).toBe('2:05');
		expect(host.querySelector('.named .time'), 'the clock is still under the name').toBeNull();
	});

	it('is drawn and dimmed on a picture, which has no playhead', async () => {
		phoneWidth.yes = true;
		await show({ id: 'asset-7', mediaType: 'image' });

		expect(timeline()?.disabled).toBe(true);
		expect(host.querySelector('.bar-timeline .time')).toBeNull();
	});

	it("lies along the top, in Theater's bar's shell, tall by its content", () => {
		const floating = rule('.mini.bar').replace(/\s+/g, ' ');
		expect(floating).toContain('block-size: auto;');
		expect(floating).toContain('padding: var(--space-2) var(--space-3);');
		expect(floating).toContain('grid-template-rows: auto auto;');
		expect(floating).toContain('grid-template-columns: auto auto auto minmax(0, 1fr) auto;');
		expect(floating).toContain(
			"grid-template-areas: 'line line line line line' '. start transport ends .';"
		);
		expect(floating).toContain('border: 1px solid var(--sift-line);');
		expect(floating).toContain('background: var(--sift-scrim);');
		expect(floating).toContain('box-shadow: none;');
		expect(rule('.bar-timeline')).toContain('grid-area: line;');
	});

	it('is a finger high on the docked strip, which grows by it', () => {
		const strip = rule('.mini.docked');
		expect(strip).toContain('block-size: var(--docked-strip);');
		expect(strip).toContain('grid-template-rows: var(--touch-target) minmax(0, 1fr);');
	});

	it('shows the frame under the pointer above the bar, clear of the name, with no lift', () => {
		expect(panelSource()).not.toContain('--scrub-preview-lift');
		const preview = readFileSync(
			join(dirname(fileURLToPath(import.meta.url)), 'ScrubPreview.svelte'),
			'utf8'
		);
		expect(preview).toContain('inset-block-end: calc(100% + var(--space-2));');
		expect(preview).not.toContain('--scrub-preview-lift');
	});
});

describe('the audio-only bar keeps one shape', () => {
	async function bar(): Promise<void> {
		openAsset('asset-1', ['asset-0', 'asset-1', 'asset-2'].map(CLIP));
		await show({ id: 'asset-1', mediaType: 'video' });
		button('Open audio player')?.click();
		flushSync();
	}

	function presses(): string[] {
		return [...host.querySelectorAll('.transport button, .ends button')].map(
			(one) =>
				`${one.getAttribute('aria-label')}${(one as HTMLButtonElement).disabled ? ' (dimmed)' : ''}`
		);
	}

	afterEach(() => {
		run.shuffle = false;
		run.reset();
	});

	it('draws the same presses before and after Shuffle, dimming the one that cannot act', async () => {
		await bar();
		const before = presses();

		button('Shuffle')?.click();
		flushSync();
		const after = presses();

		expect(after.length).toBe(before.length);
		expect(before.slice(0, 2)).toEqual(['Repeat all', 'Previous']);
		expect(after[1]).toBe('This is the first file (dimmed)');
		expect([after[0], ...after.slice(2)]).toEqual([before[0], ...before.slice(2)]);
	});

	it('presses what happens at the end into the one answer every player reads', async () => {
		await bar();
		const control = button('Repeat all') as HTMLButtonElement;
		expect(control.disabled).toBe(false);

		control.click();
		flushSync();

		expect(dwell.mode).toBe('loop_one');
		expect(button('Repeat one')).not.toBeNull();
		dwell.mode = 'loop_all';
	});

	it('mutes and unmutes on M', async () => {
		await bar();
		expect(button('Mute')).not.toBeNull();

		const down = new KeyboardEvent('keydown', { key: 'm', bubbles: true, cancelable: true });
		window.dispatchEvent(down);
		flushSync();
		expect(down.defaultPrevented).toBe(true);
		expect(button('Unmute')).not.toBeNull();

		window.dispatchEvent(new KeyboardEvent('keydown', { key: 'm', bubbles: true }));
		flushSync();
		expect(button('Mute')).not.toBeNull();
	});

	it('goes up to the panel on I, and the panel to full size on the next I', async () => {
		await bar();

		window.dispatchEvent(new KeyboardEvent('keydown', { key: 'i', bubbles: true }));
		flushSync();
		expect(mini.bar).toBe(false);
		expect(mini.asset?.id).toBe('asset-1');
		expect(reopenAsset).not.toHaveBeenCalled();

		window.dispatchEvent(new KeyboardEvent('keydown', { key: 'i', bubbles: true }));
		flushSync();
		expect(reopenAsset).toHaveBeenCalledWith('asset-1', undefined);
	});

	it('goes to full size filling the screen on F, from the bar and from the panel', async () => {
		await bar();

		window.dispatchEvent(new KeyboardEvent('keydown', { key: 'f', bubbles: true }));
		flushSync();
		expect(reopenAsset).toHaveBeenCalledWith('asset-1', undefined);
		expect(handover.takeFill('asset-1')).toBe(true);

		vi.mocked(reopenAsset).mockClear();
		await show({ id: 'asset-1', mediaType: 'video' });
		window.dispatchEvent(new KeyboardEvent('keydown', { key: 'F', bubbles: true }));
		flushSync();
		expect(reopenAsset).toHaveBeenCalledWith('asset-1', undefined);
		expect(handover.takeFill('asset-1')).toBe(true);
	});

	it('leaves F to the page when the panel holds a picture', async () => {
		await show({ id: 'asset-7', mediaType: 'image' });

		const press = new KeyboardEvent('keydown', { key: 'f', bubbles: true, cancelable: true });
		window.dispatchEvent(press);

		expect(press.defaultPrevented).toBe(false);
		expect(handover.takeFill('asset-7')).toBe(false);
	});
});

describe('the corner at the end of a clip', () => {
	afterEach(() => run.reset());

	it('moves the run on to the next file, as the popout does', async () => {
		openAsset('asset-1', ['asset-0', 'asset-1', 'asset-2'].map(CLIP));
		served.detail = { id: 'asset-2', media_type: 'video', added_at: 0 };
		await show({ id: 'asset-1', mediaType: 'video' });
		const asked = vi.mocked(api.get);
		asked.mockClear();

		host.querySelector('video')!.dispatchEvent(new Event('ended'));
		for (let turn = 0; turn < 6; turn += 1) await Promise.resolve();
		flushSync();

		expect(asked.mock.calls.map(([path]) => String(path))).toContain('/assets/asset-2');
		expect(mini.asset?.id).toBe('asset-2');
	});
	it('finds the next file while this one plays, and steps to it without asking again', async () => {
		openAsset('asset-1', ['asset-0', 'asset-1', 'asset-2'].map(CLIP));
		served.detail = { id: 'asset-2', media_type: 'video', added_at: 0 };
		await show({ id: 'asset-1', mediaType: 'video' });
		const asked = vi.mocked(api.get);
		asked.mockClear();
		const video = host.querySelector('video')!;

		video.dispatchEvent(new Event('playing'));
		for (let turn = 0; turn < 6; turn += 1) await Promise.resolve();
		expect(asked).toHaveBeenCalledWith('/assets/asset-2');

		video.dispatchEvent(new Event('ended'));
		for (let turn = 0; turn < 6; turn += 1) await Promise.resolve();
		flushSync();
		expect(mini.asset?.id).toBe('asset-2');
		const records = asked.mock.calls.filter(([path]) => path === '/assets/asset-2');
		expect(records).toHaveLength(1);
	});
});

describe('a picture in the corner under Repeat all', () => {
	const PICTURE = (id: string) => ({ id, runs: false });

	beforeEach(() => {
		vi.useFakeTimers();
		dwell.known = true;
		dwell.pictures = true;
		dwell.mode = 'loop_all';
		openAsset('asset-1', [CLIP('asset-1'), PICTURE('asset-2'), CLIP('asset-3')]);
	});

	afterEach(() => {
		vi.useRealTimers();
		dwell.pictures = false;
		run.reset();
	});

	async function turns(count = 6) {
		for (let turn = 0; turn < count; turn += 1) await Promise.resolve();
		flushSync();
	}

	it('rests on a picture the run reached and moves on, as the popout does', async () => {
		served.detail = { id: 'asset-2', media_type: 'image', added_at: 0 };
		await show({ id: 'asset-1', mediaType: 'video' });

		host.querySelector('video')!.dispatchEvent(new Event('ended'));
		await turns();
		expect(mini.asset?.id).toBe('asset-2');

		served.detail = { id: 'asset-3', media_type: 'video', added_at: 0 };
		await vi.advanceTimersByTimeAsync(PICTURE_SECONDS * 1000 + 50);
		await turns();
		expect(mini.asset?.id, 'the run stopped on the picture it reached').toBe('asset-3');
	});

	it('waits on a picture pressed into the panel', async () => {
		served.detail = { id: 'asset-3', media_type: 'video', added_at: 0 };
		await show({ id: 'asset-2', mediaType: 'image' });

		await vi.advanceTimersByTimeAsync(PICTURE_SECONDS * 1000 * 3);
		await turns();
		expect(mini.asset?.id, 'a pressed picture moved on by itself').toBe('asset-2');
	});

	it('waits on a picture Next stepped onto', async () => {
		served.detail = { id: 'asset-2', media_type: 'image', added_at: 0 };
		await show({ id: 'asset-1', mediaType: 'video' });
		button('Next')?.click();
		await turns();
		expect(mini.asset?.id).toBe('asset-2');

		served.detail = { id: 'asset-3', media_type: 'video', added_at: 0 };
		await vi.advanceTimersByTimeAsync(PICTURE_SECONDS * 1000 * 3);
		await turns();
		expect(mini.asset?.id, 'a picture stepped to by a press moved on by itself').toBe('asset-2');
	});
});

describe('the Audio player on Theater', () => {
	const FOOT = { centre: 1000, below: 40, barWide: 600, barTall: 64, spare: 900 };

	async function onTheBar() {
		await show({ id: 'asset-1', mediaType: 'video' });
		const video = host.querySelector('video');
		button('Open audio player')?.click();
		flushSync();
		return { video, section: () => host.querySelector('section.mini') as HTMLElement };
	}

	beforeEach(() => {
		pageAt.path = '/theater';
		beside.foot = FOOT;
	});

	afterEach(() => {
		pageAt.path = '/browse';
		beside.foot = null;
		rememberTheaterAudioEnd('left');
	});

	it('stands condensed at the left end of the bar, the same player still playing', async () => {
		const { video, section } = await onTheBar();
		expect(section().classList.contains('beside')).toBe(true);
		expect(section().hasAttribute('data-beside-bar')).toBe(true);
		expect(section().querySelector('.bar-timeline'), 'the full strip is drawn too').toBeNull();
		expect(button('Move to the right end')).not.toBeNull();
		expect(button('Pause') ?? button('Play')).not.toBeNull();
		expect(button('Close')).not.toBeNull();
		expect(host.querySelector('video'), 'the sound stopped with the picture').toBe(video);
		expect(beside.wide, 'the bar was not told the room it takes').toBe(section().offsetWidth);
	});

	it('goes to the other end on a press, and that end is remembered', async () => {
		const { section } = await onTheBar();
		button('Move to the right end')?.click();
		flushSync();
		expect(theaterAudioEnd()).toBe('right');
		expect(vi.mocked(api.put)).toHaveBeenCalledWith('/settings/interface', {
			body: { state: { 'theater.audio_side': 'right' } }
		});
		expect(section().style.getPropertyValue('--side')).toBe('1');
		expect(button('Move to the left end')).not.toBeNull();
	});

	it('leaves its picture and the ways up out where the wall cannot spare the room', async () => {
		beside.foot = { ...FOOT, spare: 300 };
		const { video, section } = await onTheBar();
		expect(section().classList.contains('tight')).toBe(true);
		const parts = section().querySelector('.beside-parts') as HTMLElement;
		expect(parts.querySelector('[aria-label="Open mini player"]')).toBeNull();
		expect(parts.querySelector('[aria-label="Back to full size"]')).toBeNull();
		expect(button('Close')).not.toBeNull();
		expect(host.querySelector('video'), 'the sound stopped with the picture').toBe(video);
	});

	it('is back in its own place off Theater', async () => {
		pageAt.path = '/browse';
		const { section } = await onTheBar();
		expect(section().classList.contains('beside')).toBe(false);
		expect(section().querySelector('.bar-timeline')).not.toBeNull();
		expect(button('Move to the right end')).toBeNull();
	});

	it('is back in its own place where the wall draws no bar', async () => {
		beside.foot = { ...FOOT, barWide: 0 };
		const { section } = await onTheBar();
		expect(section().classList.contains('beside')).toBe(false);
		expect(beside.wide, 'the bar keeps room for nothing').toBe(0);
	});

	it('is placed beside the bar by its ends, never over it, and fades with the bar', () => {
		const source = panelSource();
		expect(source).toMatch(
			/var\(--wall-centre, 50%\) \+ var\(--side, -1\) \* \(var\(--bar-wide, 0px\) \+ var\(--space-3\)\) \/ 2 -\s+var\(--beside-wide, 0px\) \/ 2/
		);
		expect(source).toMatch(/\.mini\.bar\.beside\.quiet \{\s*opacity: 0;/);
		expect(source).toMatch(
			/:global\(:root\[data-motion='reduce'\]\) \.mini\.bar\.beside,[^{]*\{\s*transition: none;/
		);
	});
});
