/* A picture on the stage past the ordinary: a random file, the facts, what it answers the phone,
 * the shape it reports, and the bar held up under the pointer. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount, type ComponentProps } from 'svelte';

type Options = {
	onsize?: (size: { width: number; height: number }) => void;
	onfail?: () => void;
};
const drives = vi.hoisted(() => ({ gifs: false, last: null as Options | null }));
vi.mock('$lib/player/animation', () => ({
	canDriveAnimations: () => drives.gifs,
	driveAnimation: async (_url: string, _canvas: HTMLCanvasElement, options: Options) => {
		drives.last = options;
		return { play: () => {}, pause: () => {}, close: () => {} };
	}
}));

const get = vi.hoisted(() => vi.fn<(path: string, options?: unknown) => Promise<unknown>>());
const fetchInSession = vi.hoisted(() =>
	vi.fn<(path: string, init?: RequestInit) => Promise<Response>>()
);
vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get, post: vi.fn(async () => ({})), put: vi.fn(async () => ({})) },
	fetchInSession
}));

vi.mock('$lib/settings-ui/settings', () => ({
	fetchSettingValues: vi.fn(async () => new Map<string, unknown>()),
	saveSettings: vi.fn(async () => {}),
	onSettingsSaved: vi.fn()
}));

import StillHarness from './StillHarness.svelte';
import { ASKED_AGAIN_MS } from '$lib/player/out-of-reach.svelte';
import StillView from './StillView.svelte';
import { forgetHeic } from './heic';
import { commanded } from '$lib/shell/shortcuts';
import { toasts } from '$lib/shell/toasts.svelte';
import { fileFacts } from '$lib/design/testing.svelte';

let host: HTMLElement;
let mounted: Record<string, unknown> | null = null;

beforeEach(() => {
	drives.gifs = false;
	drives.last = null;
	get.mockReset().mockResolvedValue({});
	fetchInSession.mockReset();
	vi.spyOn(toasts, 'show').mockReturnValue(0);
	host = document.body.appendChild(document.createElement('div'));
});

afterEach(() => {
	if (mounted) void unmount(mounted);
	mounted = null;
	host.remove();
	Reflect.deleteProperty(document, 'fullscreenElement');
	forgetHeic();
	vi.useRealTimers();
	vi.unstubAllGlobals();
	vi.restoreAllMocks();
});

function draw(props: Partial<ComponentProps<typeof StillView>> = {}) {
	const picture = mount(StillView, { target: host, props: { id: 'asset-1', ...props } });
	mounted = picture;
	flushSync();
	return picture;
}

function press(label: string) {
	const found = host.querySelector(`[aria-label="${label}"]`)?.closest('button');
	expect(found, `no button reading ${label}`).toBeTruthy();
	found!.click();
	flushSync();
}

describe('Randomize on a picture', () => {
	it('opens one other file per answer, saying whether it plays', async () => {
		const onopen = vi.fn();
		let answer: (file: unknown) => void = () => {};
		get.mockImplementation(() => new Promise((settle) => (answer = settle)));
		draw({ onopen });
		press('More controls');

		press('Randomize');
		press('Randomize');
		expect(get.mock.calls).toEqual([['/assets/random', { query: { avoiding: 'asset-1' } }]]);
		answer({ id: 'asset-2', media_type: 'video' });
		await vi.waitFor(() => expect(onopen).toHaveBeenLastCalledWith('asset-2', true));

		await vi.waitFor(() => {
			press('Randomize');
			expect(get).toHaveBeenCalledTimes(2);
		});
		answer({ id: 'asset-3', media_type: 'image' });
		await vi.waitFor(() => expect(onopen).toHaveBeenLastCalledWith('asset-3', false));
	});

	it.each([
		['answers with no file', async () => null],
		[
			'refuses',
			async () => {
				throw new Error('none');
			}
		]
	])('says there is nothing else when the server %s', async (_how, answer) => {
		const onopen = vi.fn();
		get.mockImplementation(answer);
		draw({ onopen });
		press('More controls');
		press('Randomize');

		await vi.waitFor(() =>
			expect(toasts.show).toHaveBeenCalledWith('There are no other files to show')
		);
		expect(onopen).not.toHaveBeenCalled();
	});
});

describe('Randomize under the pointer', () => {
	it.each([
		{ onopen: () => {}, label: 'Randomize', says: 'Open a random file from your whole library.' },
		{
			onopen: undefined,
			label: "You can't open a random file from here",
			says: "You can't open a random file from here."
		}
	])('says what it does, or why it cannot: $says', async ({ onopen, label, says }) => {
		draw({ onopen });
		press('More controls');

		host
			.querySelector(`[aria-label="${label}"]`)!
			.dispatchEvent(new PointerEvent('pointermove', { bubbles: true }));

		await vi.waitFor(() => {
			flushSync();
			const bubble = document.querySelector('[role="tooltip"]');
			expect(bubble?.querySelector('.heading')?.textContent).toBe('Randomize');
			expect(bubble?.textContent).toContain(says);
		});
	});
});

describe('Stats for nerds on a picture', () => {
	it('says what kind it is, with none of the lines about playing, until pressed again', () => {
		draw({ mediaType: 'gif', file: fileFacts({ width: 640, height: 480 }) });
		press('More controls');
		const stats = () => host.querySelector('.stats')?.textContent ?? null;
		expect(stats()).toBeNull();

		press('Stats for nerds');
		expect(stats()).toContain('GIF');
		expect(stats()).toContain('640 x 480');
		expect(stats()).not.toContain('Codec');

		press('Stats for nerds');
		expect(stats()).toBeNull();
	});
});

describe('the phone, on a picture in a list', () => {
	it('steps the list either way, while a key is left to the screen', () => {
		const onprevious = vi.fn();
		const onnext = vi.fn();
		const { actions } = draw({ onprevious, onnext }).remote();

		expect(commanded(actions, 'player.previous', null)).toBe(true);
		expect(onprevious).toHaveBeenCalledTimes(1);
		expect(commanded(actions, 'player.next', null)).toBe(true);
		expect(onnext).toHaveBeenCalledTimes(1);

		const key = new KeyboardEvent('keydown', { key: 'ArrowRight', ctrlKey: true });
		expect(actions['player.previous']?.({ key, value: null })).toBe(false);
		expect(actions['player.next']?.({ key, value: null })).toBe(false);
		expect(onprevious).toHaveBeenCalledTimes(1);
		expect(onnext).toHaveBeenCalledTimes(1);
	});
});

describe('a GIF Sift draws itself', () => {
	it('reports the shape its frames are, once they are known', () => {
		drives.gifs = true;
		const onpicturesize = vi.fn();
		const picture = draw({ mediaType: 'gif', onpicturesize });
		const canvas = host.querySelector('canvas')!;
		canvas.width = 0;
		expect(picture.pictureSize()).toBeNull();

		canvas.width = 320;
		canvas.height = 240;
		drives.last?.onsize?.({ width: 320, height: 240 });

		expect(onpicturesize).toHaveBeenCalledWith({ width: 320, height: 240 });
		expect(picture.pictureSize()).toEqual({ width: 320, height: 240 });
	});

	it('is a file Sift cannot reach when its frames cannot be read', () => {
		drives.gifs = true;
		draw({ mediaType: 'gif' });

		drives.last?.onfail?.();
		flushSync();

		expect(host.textContent).toContain("Sift can't reach this file");
		expect(host.querySelector('canvas')).toBeNull();
	});
});

describe('a file that could not be read', () => {
	const answers = (...oks: boolean[]) => {
		for (const ok of oks)
			fetchInSession.mockResolvedValueOnce(new Response(null, { status: ok ? 200 : 404 }));
	};
	const reached = () => !host.textContent?.includes("Sift can't reach this file");

	it.each([
		['is drawn again once its drive is back', [false, false, true], [false, true]],
		['is left alone when it is there and its frames are what fail', [true, true], [false]]
	])('%s', async (_what, there, after) => {
		vi.useFakeTimers();
		try {
			drives.gifs = true;
			answers(...there);
			draw({ mediaType: 'gif' });
			drives.last?.onfail?.();
			await vi.advanceTimersByTimeAsync(0);
			flushSync();
			for (const seen of after) {
				await vi.advanceTimersByTimeAsync(ASKED_AGAIN_MS);
				flushSync();
				expect(reached()).toBe(seen);
			}
		} finally {
			vi.useRealTimers();
		}
	});
});

describe('a picture this browser cannot draw', () => {
	it('is a file Sift cannot reach when neither the copy nor the file is there', async () => {
		vi.stubGlobal('ImageDecoder', { isTypeSupported: async () => false });
		fetchInSession.mockResolvedValue(new Response(null, { status: 404 }));
		draw({ mayNotDraw: true });
		await vi.waitFor(() => {
			flushSync();
			expect(host.querySelector('img')?.getAttribute('src')).toBe('/api/assets/asset-1/rendition');
		});

		host.querySelector('img')!.dispatchEvent(new Event('error'));

		await vi.waitFor(() => {
			flushSync();
			expect(host.textContent).toContain("Sift can't reach this file");
		});
		expect(host.textContent).not.toContain("This browser can't show this kind of picture");
	});
});

describe('the bar over a picture that fills the screen', () => {
	it('stays while the pointer is on it, and goes once the pointer has left', () => {
		vi.useFakeTimers();
		mounted = mount(StillHarness, { target: host, props: { id: 'asset-1' } });
		flushSync();
		const stage = host.querySelector('.stage')!;
		Object.defineProperty(document, 'fullscreenElement', { configurable: true, value: stage });
		document.dispatchEvent(new Event('fullscreenchange'));
		const bar = host.querySelector('.player-bar')!;
		const later = (ms: number) => {
			vi.advanceTimersByTime(ms);
			flushSync();
			return stage.classList.contains('resting');
		};

		bar.dispatchEvent(new PointerEvent('pointermove', { bubbles: true }));
		expect(later(60_000), 'the bar went from under the pointer').toBe(false);

		bar.dispatchEvent(new PointerEvent('pointerleave'));
		expect(later(1000)).toBe(false);
		expect(later(60_000), 'the bar never went').toBe(true);
	});
});
