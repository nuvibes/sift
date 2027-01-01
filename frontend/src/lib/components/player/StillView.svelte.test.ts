import { readFileSync } from 'node:fs';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import StillHarness from './StillHarness.svelte';
import { forgetHeic } from './heic';
import { mini } from '$lib/player/mini.svelte';
import { TAP_AGAIN_MS } from './taps';
import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import { noServerAt } from '../../../test-setup';

noServerAt('/api/settings');

const driven: { held: boolean; played: number; paused: number; closed: number }[] = [];
vi.mock('$lib/player/animation', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/player/animation')>()),
	canDriveAnimations: () =>
		typeof (globalThis as { ImageDecoder?: unknown }).ImageDecoder !== 'undefined',
	driveAnimation: async (_url: string, _canvas: HTMLCanvasElement, options: { held?: boolean }) => {
		const record = { held: options.held ?? false, played: 0, paused: 0, closed: 0 };
		driven.push(record);
		return {
			play: () => (record.played += 1),
			pause: () => (record.paused += 1),
			close: () => (record.closed += 1)
		};
	}
}));

let host: HTMLElement;
let mounted: Record<string, unknown> | null = null;

function takeDown() {
	if (mounted) unmount(mounted);
	mounted = null;
	host?.remove();
}

afterEach(() => {
	takeDown();
	mini.close();
	vi.restoreAllMocks();
	Object.defineProperty(document, 'fullscreenElement', { configurable: true, value: null });
});

function render(
	id = 'asset-1',
	props: {
		mediaType?: string;
		compact?: boolean;
		onprevious?: () => void;
		onnext?: () => void;
		held?: boolean;
		mayNotDraw?: boolean;
	} = {}
) {
	takeDown();
	host = document.createElement('div');
	document.body.append(host);
	mounted = mount(StillHarness, { target: host, props: { id, ...props } });
	flushSync();
	return host;
}

function serverSays(status: number): string[] {
	const asked: string[] = [];
	vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
		asked.push(`${init?.method ?? 'GET'} ${String(input)}`);
		return new Response(null, { status });
	});
	return asked;
}

function fullscreenSpies() {
	const request = vi.fn();
	const exit = vi.fn();
	(host.querySelector('.stage') as HTMLElement).requestFullscreen = request;
	document.exitFullscreen = exit;
	return { request, exit };
}

describe('the picture', () => {
	it('is the file itself, not the tile-sized still', () => {
		render('asset-9');

		expect(host.querySelector('img')?.getAttribute('src')).toBe('/api/assets/asset-9/stream');
	});

	it('goes full screen on a double-click, the same gesture the video takes', () => {
		render();
		const { request } = fullscreenSpies();

		host.querySelector('img')?.dispatchEvent(new MouseEvent('dblclick', { bubbles: true }));

		expect(request).toHaveBeenCalled();
	});

	it('and comes back out of it on a second double-click', () => {
		render();
		const { request, exit } = fullscreenSpies();
		Object.defineProperty(document, 'fullscreenElement', {
			configurable: true,
			value: host.querySelector('.stage')
		});

		host.querySelector('img')?.dispatchEvent(new MouseEvent('dblclick', { bubbles: true }));

		expect(exit).toHaveBeenCalled();
		expect(request).not.toHaveBeenCalled();
	});
});

describe('the control', () => {
	it('carries a fullscreen button, so the gesture is not the only way in', () => {
		render();

		expect(host.querySelector('[aria-label="Full screen"]')).not.toBeNull();
	});

	it('wears the player-s bar, placed and faded by the stage', () => {
		render();

		const bar = host.querySelector('.player-bar');
		expect(bar).not.toBeNull();
		expect(bar?.closest('.stage')).not.toBeNull();
		expect(
			host.querySelector('.still-control'),
			'a still is drawing a strip of its own'
		).toBeNull();
	});

	it('steps the list from the bar, exactly as a clip does', () => {
		const back = vi.fn();
		const on = vi.fn();
		render('asset-1', { onprevious: back, onnext: on });

		(host.querySelector('[aria-label="Previous"]') as HTMLElement).closest('button')!.click();
		(host.querySelector('[aria-label="Next"]') as HTMLElement).closest('button')!.click();

		expect(back).toHaveBeenCalledTimes(1);
		expect(on).toHaveBeenCalledTimes(1);

		render('asset-1');
		expect(host.querySelector('[aria-label="Previous"]')).toBeNull();
		expect(host.querySelector('[aria-label="Next"]')).toBeNull();
	});

	it('draws no clock, because a picture has no playhead and no length', () => {
		render();

		expect(host.querySelector('.player-bar .time')).toBeNull();
	});

	it('keeps the sound control, dimmed, because a file with sound would light it', () => {
		render();

		const mute = host.querySelector('[aria-label="This file doesn\'t have sound"]') as HTMLElement;
		expect((mute.closest('button') as HTMLButtonElement).disabled).toBe(true);
	});

	it('takes the button through the stage, so it survives being stepped onto in full screen', () => {
		render();
		const { request } = fullscreenSpies();

		(host.querySelector('.player-bar [aria-label*="screen" i]') as HTMLElement)
			.closest('button')!
			.click();

		expect(request).toHaveBeenCalled();
	});
});

describe('looking closer, while fullscreen', () => {
	beforeEach(() => {
		vi.useFakeTimers();
	});

	afterEach(() => {
		vi.useRealTimers();
	});

	function goFullscreen() {
		Object.defineProperty(document, 'fullscreenElement', {
			configurable: true,
			value: host.querySelector('.stage')
		});
		document.dispatchEvent(new Event('fullscreenchange'));
		flushSync();
	}

	function picture() {
		return host.querySelector('img') as HTMLImageElement;
	}

	function wheel(deltaY: number, at = { clientX: 0, clientY: 0 }) {
		picture().dispatchEvent(
			new WheelEvent('wheel', { deltaY, ...at, bubbles: true, cancelable: true })
		);
		flushSync();
	}

	function press(at = { clientX: 0, clientY: 0 }) {
		picture().dispatchEvent(new MouseEvent('click', { ...at, bubbles: true }));
		vi.advanceTimersByTime(400);
		flushSync();
	}

	it('does nothing to a picture in the window, where a wheel already scrolls the page', () => {
		render();

		wheel(-300);

		expect(picture().style.scale).toBe('');
	});

	it('zooms in on a wheel once the picture has the screen to itself', () => {
		render();
		goFullscreen();

		wheel(-300);

		expect(Number(picture().style.scale)).toBeGreaterThan(1);
	});

	it('and will not zoom out past fitting the screen', () => {
		render();
		goFullscreen();

		wheel(2000);

		expect(picture().style.scale).toBe('');
		expect(picture().style.translate).toBe('');
	});

	it('keeps the point under the pointer under the pointer', () => {
		render();
		goFullscreen();
		wheel(-300, { clientX: 100, clientY: 50 });

		const [x, y] = picture().style.translate.split(' ').map(parseFloat);
		expect(x).toBeLessThan(0);
		expect(y).toBeLessThan(0);
	});

	it('pans on a drag once zoomed, and not before', () => {
		render();
		goFullscreen();

		picture().dispatchEvent(
			new PointerEvent('pointerdown', { button: 0, clientX: 0, clientY: 0, bubbles: true })
		);
		picture().dispatchEvent(
			new PointerEvent('pointermove', { clientX: 40, clientY: 0, bubbles: true })
		);
		flushSync();
		expect(picture().style.translate).toBe('');

		wheel(-300);
		const before = picture().style.translate;

		picture().dispatchEvent(
			new PointerEvent('pointerdown', { button: 0, clientX: 0, clientY: 0, bubbles: true })
		);
		picture().dispatchEvent(
			new PointerEvent('pointermove', { clientX: 40, clientY: 25, bubbles: true })
		);
		flushSync();

		expect(picture().style.translate).not.toBe(before);
	});

	it('says with the pointer what can be done to it', () => {
		render();

		expect(picture().style.cursor).toBe('');

		goFullscreen();

		expect(picture().style.cursor).toBe('zoom-in');

		wheel(-300);
		expect(picture().style.cursor).toBe('zoom-out');

		picture().dispatchEvent(
			new PointerEvent('pointerdown', { button: 0, clientX: 0, clientY: 0, bubbles: true })
		);
		flushSync();
		expect(picture().style.cursor).toBe('grabbing');

		picture().dispatchEvent(new PointerEvent('pointerup', { bubbles: true }));
		flushSync();
		expect(picture().style.cursor).toBe('zoom-out');
	});

	it('takes one press in, and the next one all the way back out', () => {
		render();
		goFullscreen();
		expect(picture().style.scale).toBe('');

		press();
		expect(picture().style.scale).toBe('2');

		press();
		expect(picture().style.scale).toBe('');
	});

	it('holds the press back for a real wait, not merely for a turn of the clock', () => {
		render();
		goFullscreen();

		picture().dispatchEvent(new MouseEvent('click', { clientX: 0, clientY: 0, bubbles: true }));
		vi.advanceTimersByTime(200);
		flushSync();
		expect(picture().style.scale, 'the step ran before the double-click window closed').toBe('');

		vi.advanceTimersByTime(200);
		flushSync();
		expect(picture().style.scale).toBe('2');
	});

	it('comes back to whole from any magnification, not only from the top', () => {
		render();
		goFullscreen();
		wheel(-300);
		const magnified = picture().style.scale;
		expect(magnified).not.toBe('');
		expect(magnified).not.toBe('2');

		press();
		expect(picture().style.scale).toBe('');
	});

	it('starts again at fitting when the next picture arrives', () => {
		render('asset-1');
		goFullscreen();
		wheel(-300);
		expect(picture().style.scale).not.toBe('');

		render('asset-2');
		goFullscreen();

		expect(picture().style.scale).toBe('');
	});

	it('and will not be panned off into empty space', () => {
		render();
		goFullscreen();
		picture().getBoundingClientRect = () =>
			({ left: 0, top: 0, width: 400, height: 300 }) as DOMRect;

		wheel(-300);
		picture().dispatchEvent(
			new PointerEvent('pointerdown', { button: 0, clientX: 0, clientY: 0, bubbles: true })
		);
		picture().dispatchEvent(
			new PointerEvent('pointermove', { clientX: 5000, clientY: 5000, bubbles: true })
		);
		flushSync();

		const [x, y] = picture().style.translate.split(' ').map(parseFloat);
		expect(x).toBeLessThanOrEqual(200);
		expect(y).toBeLessThanOrEqual(150);
	});

	it('and moves further per pixel the more it is magnified', () => {
		render();
		goFullscreen();
		picture().getBoundingClientRect = () => {
			const scale = Number(picture().style.scale || 1);
			return { left: 0, top: 0, width: 400 * scale, height: 300 * scale } as DOMRect;
		};

		const at = () => {
			const written = parseFloat(picture().style.translate.split(' ')[0] || '0');
			return written * Number(picture().style.scale || 1);
		};

		const moved = (by: number) => {
			const before = at();
			picture().dispatchEvent(
				new PointerEvent('pointerdown', { button: 0, clientX: 0, clientY: 0, bubbles: true })
			);
			picture().dispatchEvent(
				new PointerEvent('pointermove', { clientX: by, clientY: 0, bubbles: true })
			);
			picture().dispatchEvent(new PointerEvent('pointerup', { bubbles: true }));
			flushSync();
			return at() - before;
		};

		wheel(-300);
		const gentle = moved(10);

		wheel(-2000);
		const hard = moved(10);

		expect(hard).toBeGreaterThan(gentle * 1.5);
	});
	describe('and getting back out', () => {
		function doubleClick(at = { clientX: 0, clientY: 0 }) {
			picture().dispatchEvent(new MouseEvent('click', { ...at, detail: 1, bubbles: true }));
			picture().dispatchEvent(new MouseEvent('click', { ...at, detail: 2, bubbles: true }));
			picture().dispatchEvent(new MouseEvent('dblclick', { ...at, detail: 2, bubbles: true }));
			flushSync();
		}

		it('leaves the filled screen, whatever the picture was doing', () => {
			render();
			goFullscreen();
			const { exit } = fullscreenSpies();

			doubleClick();

			expect(exit).toHaveBeenCalled();
		});

		it('and leaves the magnification where it was, rather than stepping it on the way', () => {
			render();
			goFullscreen();
			fullscreenSpies();
			wheel(-300);
			const chosen = picture().style.scale;
			expect(chosen).not.toBe('');

			doubleClick();

			expect(picture().style.scale).toBe(chosen);
		});

		it('never zooms at all on a QUICK double-click, so nothing flashes', () => {
			render();
			goFullscreen();
			fullscreenSpies();

			picture().dispatchEvent(new MouseEvent('click', { detail: 1, bubbles: true }));
			flushSync();
			expect(picture().style.scale, 'it zoomed before it knew the click was single').toBe('');

			picture().dispatchEvent(new MouseEvent('click', { detail: 2, bubbles: true }));
			picture().dispatchEvent(new MouseEvent('dblclick', { detail: 2, bubbles: true }));
			vi.advanceTimersByTime(1000);
			flushSync();

			expect(picture().style.scale).toBe('');
		});

		it('and a picture that was whole is still whole', () => {
			render();
			goFullscreen();
			fullscreenSpies();

			doubleClick();

			expect(picture().style.scale).toBe('');
		});
	});
});

describe('carrying on with it in the corner', () => {
	it('offers the same control a clip does', () => {
		render();

		expect(host.querySelector('[aria-label="Open mini player"]')).not.toBeNull();
	});

	it('puts the picture in the panel', () => {
		render('asset-9', { mediaType: 'gif' });

		(host.querySelector('[aria-label="Open mini player"]') as HTMLElement).click();
		flushSync();

		expect(mini.asset?.id).toBe('asset-9');
		expect(mini.asset?.mediaType).toBe('gif');
	});

	it('leaves the full-size view behind, the way a clip does', () => {
		render();

		(host.querySelector('[aria-label="Open mini player"]') as HTMLElement).click();
		flushSync();

		expect(mini.handover).toBe(true);
	});

	it('answers the same key', () => {
		render('asset-4');

		window.dispatchEvent(new KeyboardEvent('keydown', { key: 'i', bubbles: true }));
		flushSync();

		expect(mini.asset?.id).toBe('asset-4');
	});

	it('draws nothing over the picture once it IS the panel', () => {
		render('asset-1', { compact: true });

		expect(host.querySelector('[aria-label="Picture controls"]')).toBeNull();
		expect(host.querySelector('[aria-label="Open mini player"]')).toBeNull();
	});

	it('does not take the key back off the panel', () => {
		render('asset-1', { compact: true });

		const press = new KeyboardEvent('keydown', { key: 'i', bubbles: true, cancelable: true });
		window.dispatchEvent(press);
		flushSync();

		expect(mini.asset).toBeNull();
		expect(press.defaultPrevented).toBe(false);
	});
});

describe('a GIF', () => {
	beforeEach(() => {
		driven.length = 0;
	});

	afterEach(() => {
		vi.unstubAllGlobals();
	});

	it('is driven onto a canvas where the browser can decode frames, and can be paused', async () => {
		vi.stubGlobal('ImageDecoder', class {});
		render('asset-9', { mediaType: 'gif' });
		await vi.waitFor(() => expect(driven).toHaveLength(1));

		expect(host.querySelector('canvas.picture')).not.toBeNull();
		expect(host.querySelector('img')).toBeNull();
		const pause = host.querySelector('[aria-label="Pause"]') as HTMLButtonElement;
		expect(pause).not.toBeNull();
		expect(pause.disabled).toBe(false);

		pause.click();
		flushSync();
		expect(driven[0].paused).toBe(1);
		expect(host.querySelector('[aria-label="Play"]')).not.toBeNull();

		(host.querySelector('[aria-label="Play"]') as HTMLButtonElement).click();
		flushSync();
		expect(driven[0].played).toBeGreaterThanOrEqual(1);
	});

	it('is paused by the same key that pauses a clip', async () => {
		vi.stubGlobal('ImageDecoder', class {});
		render('asset-9', { mediaType: 'gif' });
		await vi.waitFor(() => expect(driven).toHaveLength(1));

		const press = new KeyboardEvent('keydown', { key: ' ', bubbles: true, cancelable: true });
		window.dispatchEvent(press);
		flushSync();

		expect(press.defaultPrevented).toBe(true);
		expect(driven[0].paused).toBe(1);
	});

	it('stays an ordinary picture where frames cannot be decoded, with no Play at all', () => {
		render('asset-9', { mediaType: 'gif' });

		expect(host.querySelector('img')).not.toBeNull();
		expect(host.querySelector('canvas.picture')).toBeNull();
		expect(host.querySelector('[aria-label="Play"]')).toBeNull();
		expect(driven).toHaveLength(0);
	});

	it('is not offered for a photograph, which has nothing to pause', () => {
		vi.stubGlobal('ImageDecoder', class {});
		render('asset-9', { mediaType: 'image' });

		expect(host.querySelector('[aria-label="Play"]')).toBeNull();
		expect(driven).toHaveLength(0);
	});
});

describe('a still held from outside', () => {
	afterEach(() => {
		driven.length = 0;
		delete (globalThis as { ImageDecoder?: unknown }).ImageDecoder;
	});

	function held(id = 'gif-1', mediaType = 'gif') {
		takeDown();
		host = document.body.appendChild(document.createElement('div'));
		const props = $state({ id, mediaType, compact: true, held: true });
		mounted = mount(StillHarness, { target: host, props });
		flushSync();
		return props;
	}

	function arrives() {
		const image = host.querySelector('img') as HTMLImageElement;
		Object.defineProperty(image, 'naturalWidth', { value: 600, configurable: true });
		Object.defineProperty(image, 'naturalHeight', { value: 800, configurable: true });
		image.dispatchEvent(new Event('load'));
		flushSync();
		return image;
	}

	it('opens a driven GIF stopped, plays it when let go, and stops it again', async () => {
		driven.length = 0;
		(globalThis as { ImageDecoder?: unknown }).ImageDecoder = class {};
		const props = held();
		await vi.waitFor(() => expect(driven).toHaveLength(1));
		await new Promise((done) => setTimeout(done));
		expect(driven[0].held).toBe(true);

		props.held = false;
		flushSync();
		expect(driven[0].played).toBe(1);
		props.held = true;
		flushSync();
		expect(driven[0].paused).toBe(1);
	});

	it('takes a hold that changed while the file was being read', async () => {
		driven.length = 0;
		(globalThis as { ImageDecoder?: unknown }).ImageDecoder = class {};
		const props = held();
		props.held = false;
		flushSync();
		await vi.waitFor(() => expect(driven[0]?.played).toBe(1));
	});

	it('shows a copy of the frame in place of a GIF it cannot drive, for the next one too', () => {
		const props = held();
		const copy = host.querySelector('canvas') as HTMLCanvasElement;
		expect(copy.classList.contains('hidden'), 'a copy of nothing is shown').toBe(true);
		const image = arrives();
		expect(image.classList.contains('hidden'), 'the moving picture is still shown').toBe(true);
		expect(copy.classList.contains('hidden')).toBe(false);
		expect([copy.width, copy.height]).toEqual([600, 800]);

		props.id = 'gif-2';
		flushSync();
		copy.width = 1;
		arrives();
		expect(copy.width, 'the next one was never copied').toBe(600);

		props.held = false;
		flushSync();
		expect(image.classList.contains('hidden')).toBe(false);
		expect(host.querySelector('canvas')).toBeNull();
	});

	it('draws no copy of a photograph, or of a GIF nobody holds', () => {
		held('photo-1', 'image');
		arrives();
		expect(host.querySelector('canvas')).toBeNull();
		render('gif-1', { mediaType: 'gif', compact: true });
		expect(arrives().classList.contains('hidden')).toBe(false);
		expect(host.querySelector('canvas')).toBeNull();
	});
});

describe('filling the screen with it from the keyboard', () => {
	it('answers F, through the same call the button makes', () => {
		render('asset-4');
		const { request } = fullscreenSpies();

		window.dispatchEvent(new KeyboardEvent('keydown', { key: 'f', bubbles: true }));
		flushSync();

		expect(request).toHaveBeenCalled();
	});

	it('gives the screen back on a second press', () => {
		render('asset-4');
		const { exit } = fullscreenSpies();
		Object.defineProperty(document, 'fullscreenElement', {
			configurable: true,
			value: host.querySelector('.stage')
		});
		document.dispatchEvent(new Event('fullscreenchange'));
		flushSync();

		window.dispatchEvent(new KeyboardEvent('keydown', { key: 'f', bubbles: true }));
		flushSync();

		expect(exit).toHaveBeenCalled();
	});

	it('does not take the key while it IS the panel in the corner', () => {
		render('asset-1', { compact: true });
		const { request } = fullscreenSpies();

		const press = new KeyboardEvent('keydown', { key: 'f', bubbles: true, cancelable: true });
		window.dispatchEvent(press);
		flushSync();

		expect(request).not.toHaveBeenCalled();
		expect(press.defaultPrevented).toBe(false);
	});
});

describe('the drawer, in the same nine places as a clip', () => {
	it('draws the clip drawer, dimming what a picture cannot do, with the reason', () => {
		render('asset-1', { mediaType: 'image' });
		(host.querySelector('[aria-label="More controls"]') as HTMLElement).click();
		flushSync();
		const buttons = [...(host.querySelector('.panel') as HTMLElement).querySelectorAll('button')];
		const named = (one: Element) => one.getAttribute('aria-label') ?? '';

		expect(buttons.map(named)).toEqual([
			"You can't clip a picture",
			'Screenshot',
			'A picture has one size',
			"You can't open a random file from here",
			'Repeat all',
			'Shuffle',
			"You can't loop a picture",
			'A picture has no loop to save',
			'Stats for nerds'
		]);
		const dimmed = buttons.filter((one) => (one as HTMLButtonElement).disabled).map(named);
		expect(dimmed).toHaveLength(5);
		expect(dimmed).not.toContain('Screenshot');
		const end = host.querySelector('.panel [aria-label="Repeat all"]') as HTMLButtonElement;
		expect(end?.disabled).toBe(false);
		expect(host.querySelector('.panel [aria-label="Shuffle"]')).not.toBeNull();
	});
});

describe('a picture this browser cannot draw', () => {
	async function failsToDraw(): Promise<void> {
		host.querySelector('img')?.dispatchEvent(new Event('error'));
		await vi.waitFor(() => expect(globalThis.fetch).toHaveBeenCalled());
		await Promise.resolve();
		flushSync();
	}

	it('is drawn from the copy Sift made of it, when the file is there', async () => {
		const asked = serverSays(200);
		render('asset-7');

		await failsToDraw();

		expect(asked).toEqual(['HEAD /api/assets/asset-7/stream']);
		expect(host.querySelector('img')?.getAttribute('src')).toBe('/api/assets/asset-7/rendition');
		expect(host.textContent).not.toContain("Sift can't find this file");
	});

	it('says the browser cannot show it when there is no copy either, never that it is gone', async () => {
		serverSays(200);
		render('asset-7');
		await failsToDraw();

		host.querySelector('img')?.dispatchEvent(new Event('error'));
		flushSync();

		expect(host.textContent).toContain("Your browser doesn't support this picture format");
		expect(host.textContent).toContain(
			'Click Save to device to download the original, then open it in an app that supports it'
		);
		expect(host.textContent).not.toContain("Sift can't find this file");
		expect(host.querySelector('img')).toBeNull();
	});

	describe('that the file says only some browsers draw', () => {
		afterEach(() => {
			vi.unstubAllGlobals();
			forgetHeic();
		});

		function browserSays(draws: boolean | undefined): void {
			forgetHeic();
			vi.stubGlobal(
				'ImageDecoder',
				draws === undefined ? undefined : { isTypeSupported: async () => draws }
			);
			if (draws === undefined) vi.stubGlobal('Image', undefined);
		}

		async function settled(): Promise<void> {
			await vi.waitFor(() => {
				flushSync();
				if (!host.querySelector('img')?.getAttribute('src')) throw new Error('still holding');
			});
		}

		it('is drawn from the copy immediately where the browser says it cannot draw it', async () => {
			const asked = serverSays(200);
			browserSays(false);
			render('asset-7', { mayNotDraw: true });
			await settled();

			expect(host.querySelector('img')?.getAttribute('src')).toBe('/api/assets/asset-7/rendition');
			expect(asked.filter((one) => one.includes('/stream'))).toEqual([]);
		});

		it('is drawn from the original where the browser says it can', async () => {
			serverSays(200);
			browserSays(true);
			render('asset-7', { mayNotDraw: true });
			await settled();

			expect(host.querySelector('img')?.getAttribute('src')).toBe('/api/assets/asset-7/stream');
		});

		it('goes to the copy after one refusal, asking nothing more, where the browser cannot say', async () => {
			const asked = serverSays(200);
			browserSays(undefined);
			render('asset-7', { mayNotDraw: true });
			await settled();
			expect(host.querySelector('img')?.getAttribute('src')).toBe('/api/assets/asset-7/stream');

			host.querySelector('img')?.dispatchEvent(new Event('error'));
			flushSync();

			expect(host.querySelector('img')?.getAttribute('src')).toBe('/api/assets/asset-7/rendition');
			expect(asked.filter((one) => one.includes('/stream'))).toEqual([]);
		});

		it('says the browser cannot show it when the copy it went to first is missing', async () => {
			serverSays(200);
			browserSays(false);
			render('asset-7', { mayNotDraw: true });
			await settled();

			await failsToDraw();

			expect(host.textContent).toContain("Your browser doesn't support this picture format");
			expect(host.textContent).not.toContain("Sift can't find this file");
		});
	});

	it('stands the words in the middle of the stage, as a video does', () => {
		for (const [name, box] of [
			['StillView.svelte', '.gone'],
			['PlayerState.svelte', '.over']
		]) {
			const source = readFileSync(`src/lib/components/player/${name}`, 'utf8');
			const start = source.indexOf(`\t${box} {\n`);
			expect(start, `no rule for ${box}`).toBeGreaterThanOrEqual(0);
			expect(source.slice(start, source.indexOf('\n\t}', start))).toContain(
				'align-content: center;'
			);
		}
	});

	it('is still a file Sift cannot reach when the server has nothing there', async () => {
		serverSays(404);
		render('asset-7');

		await failsToDraw();

		expect(host.textContent).toContain("Sift can't find this file");
		expect(host.textContent).not.toContain("Your browser doesn't support this picture format");
	});
});

describe('a picture on a phone', () => {
	beforeEach(() => {
		phoneWidth.yes = true;
	});
	afterEach(() => {
		phoneWidth.yes = false;
		delete (globalThis as { ImageDecoder?: unknown }).ImageDecoder;
	});

	function drawn(): HTMLElement {
		const picture = render().querySelector('img')!;
		picture.parentElement!.getBoundingClientRect = () => new DOMRect(0, 0, 400, 800);
		return picture;
	}

	function send(on: Element, type: string, x: number, more: PointerEventInit = {}) {
		on.dispatchEvent(
			new PointerEvent(type, {
				bubbles: true,
				pointerType: 'touch',
				pointerId: 1,
				clientX: x,
				clientY: 400,
				...more
			})
		);
		flushSync();
	}

	function tap(on: Element, x = 200) {
		for (const type of ['pointerdown', 'pointerup', 'click']) send(on, type, x);
	}

	const names = (within: ParentNode) =>
		[...within.querySelectorAll('button')].map((one) => one.ariaLabel);

	it('keeps every press on one row, without the track and the sound it can never have', () => {
		const wide = render().querySelector('.player-bar')!;
		expect(wide.querySelector('.scrub-line')).toBeNull();
		expect(wide.querySelector('.volume')).toBeNull();
		expect(wide.querySelector('.row')!.classList.contains('phone')).toBe(false);
		expect(names(wide)).toEqual(
			expect.arrayContaining([
				'More controls',
				"A picture doesn't have sound",
				'Open mini player',
				'Full screen'
			])
		);
	});

	it('opens the same drawer as a wide window, each control with its name and its reason', () => {
		const drawer = () => {
			render();
			host.querySelector<HTMLButtonElement>('[aria-label="More controls"]')!.click();
			flushSync();
			return [...host.querySelectorAll<HTMLButtonElement>('.bridge button')].map((one) => [
				one.ariaLabel,
				one.disabled
			]);
		};
		const here = drawer();
		phoneWidth.yes = false;
		expect(here).toEqual(drawer());
		expect(here).toHaveLength(9);
		expect(here.map(([name]) => name)).toEqual(
			expect.arrayContaining(['Screenshot', 'Shuffle', 'Stats for nerds'])
		);
	});

	it('keeps the whole bar for a GIF, which plays', () => {
		(globalThis as { ImageDecoder?: unknown }).ImageDecoder = class {};
		render('g-1', { mediaType: 'gif' });
		expect(host.querySelector('.player-bar .scrub-line')).not.toBeNull();
	});

	describe('tapped once', () => {
		beforeEach(() => vi.useFakeTimers());
		afterEach(() => vi.useRealTimers());
		const alone = () => host.querySelector('.stage')!.hasAttribute('data-alone');
		const resting = () => host.querySelector('.stage')!.classList.contains('resting');
		const waited = () => {
			vi.advanceTimersByTime(TAP_AGAIN_MS);
			flushSync();
		};

		it('is left alone on the screen, and by the next tap is not', () => {
			const picture = drawn();
			tap(picture);
			expect(alone(), 'it may be the first of two').toBe(false);
			waited();
			expect([alone(), resting()]).toEqual([true, true]);
			vi.advanceTimersByTime(TAP_AGAIN_MS);
			tap(picture);
			waited();
			expect([alone(), resting()]).toEqual([false, false]);
		});

		it('is only magnified by two', () => {
			const picture = drawn();
			tap(picture);
			tap(picture);
			waited();
			expect(picture.style.scale).toBe('2.5');
			expect(alone()).toBe(false);
		});

		it('has the rest back by itself where there is no picture left to tap', async () => {
			serverSays(404);
			const picture = drawn();
			tap(picture);
			waited();
			expect(alone()).toBe(true);
			picture.dispatchEvent(new Event('error'));
			await vi.waitFor(() => {
				flushSync();
				expect(host.querySelector('img')).toBeNull();
			});
			expect(alone()).toBe(false);
		});
	});

	it('is magnified by a double tap and not by one, and back by the next', () => {
		const picture = drawn();
		tap(picture);
		expect(picture.style.scale).toBe('');
		tap(picture);
		expect(picture.style.scale).toBe('2.5');
		tap(picture);
		expect(picture.style.scale).toBe('2.5');
		tap(picture);
		expect(picture.style.scale).toBe('');
	});

	it('leaves full screen to its own press', () => {
		const picture = drawn();
		const fill = vi.fn();
		(host.querySelector('.stage') as HTMLElement).requestFullscreen = fill;
		send(picture, 'pointerdown', 200);
		picture.dispatchEvent(new MouseEvent('dblclick', { bubbles: true }));
		expect(fill).not.toHaveBeenCalled();
		host.querySelector<HTMLButtonElement>('[aria-label="Full screen"]')!.click();
		expect(fill).toHaveBeenCalledOnce();
	});

	it('is pinched larger with two fingers and moved with the one left', () => {
		const picture = drawn();
		send(picture, 'pointerdown', 150);
		send(picture, 'pointerdown', 250, { pointerId: 2 });
		send(picture, 'pointermove', 100);
		send(picture, 'pointermove', 300, { pointerId: 2 });
		expect(picture.style.scale).toBe('2');
		send(picture, 'pointerup', 300, { pointerId: 2 });
		send(picture, 'pointermove', 60);
		expect(picture.style.translate).toBe('-40px 0px');
	});

	it('keeps the desk gestures for a mouse', () => {
		const picture = drawn();
		const fill = vi.fn();
		(host.querySelector('.stage') as HTMLElement).requestFullscreen = fill;
		send(picture, 'pointerdown', 200, { pointerType: 'mouse' });
		picture.dispatchEvent(new MouseEvent('dblclick', { bubbles: true }));
		expect(fill).toHaveBeenCalledOnce();
	});
});
