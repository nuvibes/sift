/* The player alone in its own window: the file it was handed, from the second it was handed at; the
 * run asked of the page that opened it; and the file handed back, where it had got to, as it goes. */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

vi.mock('$app/navigation', () => ({
	goto: vi.fn(),
	beforeNavigate: vi.fn(),
	pushState: vi.fn(),
	replaceState: vi.fn()
}));
vi.mock('$app/paths', () => ({ resolve: (path: string) => path }));
vi.mock('$app/state', () => ({
	page: {
		state: {},
		url: new URL('http://localhost/popout'),
		route: { id: '/popout' },
		params: {}
	}
}));

vi.mock('$lib/player/playback', async () => {
	const real = await vi.importActual<typeof import('$lib/player/playback')>('$lib/player/playback');
	return {
		...real,
		planFor: async () => ({
			route: 'direct',
			reason: 'plays as it is',
			url: '/api/assets/x/stream',
			scale_height: null,
			projected_realtime: null,
			streamable: true,
			duration_ms: 30_000,
			resume_ms: null
		}),
		attach: () => ({ detach: vi.fn() }),
		startAt: () => null
	};
});

vi.mock('$lib/api/client', () => ({
	api: {
		get: vi.fn(async (path: string) => ({
			id: path.split('/').pop(),
			media_type: 'video',
			art: null,
			sprite: null,
			concealed: false
		})),
		post: vi.fn(async () => ({})),
		put: vi.fn(async () => ({})),
		del: vi.fn(async () => ({}))
	},
	isMissing: (error: unknown) => (error as { status?: number } | null)?.status === 404
}));

vi.mock('$lib/settings-ui/settings', () => ({
	fetchSettingValues: vi.fn(async () => new Map<string, unknown>()),
	saveSettings: vi.fn(async () => {}),
	onSettingsSaved: vi.fn()
}));

vi.mock('$lib/bridge', () => ({
	bridge: { closePopout: vi.fn(async () => true), isDesktop: () => true }
}));

/* The window's line to the page, stood in for: what it is told and what the page answers. */
const line = vi.hoisted(() => ({
	shown: [] as string[],
	handedBack: [] as [string, number, boolean][],
	asked: [] as [string, string][],
	/** The files the page was told the server would not give. */
	gone: [] as string[],
	/** What it answers in turn, before `answer`. */
	next: [] as (string | null)[],
	answer: { to: null as string | null, around: { back: true, forward: true, goesOn: true } }
}));
vi.mock('$lib/player/popout-window', () => ({
	PageLink: class {
		showing(asset: string) {
			line.shown.push(asset);
		}
		handBack(asset: string, at: number, paused: boolean) {
			line.handedBack.push([asset, at, paused]);
		}
		async ask(what: string, from: string, _rule: unknown, gone?: string) {
			line.asked.push([what, from]);
			if (gone) line.gone.push(gone);
			const to = what === 'around' ? undefined : line.next.shift();
			if (to !== undefined) return { ...line.answer, to };
			return what === 'around' ? { to: from, around: line.answer.around } : line.answer;
		}
		close() {}
	}
}));

import { api } from '$lib/api/client';
import { bridge } from '$lib/bridge';
import { dwell, PICTURE_SECONDS } from '$lib/player/dwell.svelte';
import { toasts } from '$lib/shell/toasts.svelte';
import PopoutWindow from './PopoutWindow.svelte';

const FILE = '01J00000000000000000000000';
const NEXT = '01J00000000000000000000001';

let host: HTMLElement;
let mounted: Record<string, unknown> | null = null;

async function open(props = { asset: FILE, at: 42, paused: false }) {
	host = document.createElement('div');
	document.body.append(host);
	mounted = mount(PopoutWindow, { target: host, props });
	await vi.waitFor(() => expect(line.shown).toContain(props.asset));
	flushSync();
}

beforeEach(() => {
	vi.clearAllMocks();
	line.shown = [];
	line.handedBack = [];
	line.asked = [];
	line.gone = [];
	line.next = [];
	line.answer = { to: null, around: { back: true, forward: true, goesOn: true } };
});

afterEach(() => {
	if (mounted) unmount(mounted);
	mounted = null;
	host?.remove();
});

describe('the window', () => {
	it('plays the file it was handed, and asks the page what lies either side', async () => {
		await open();
		expect(host.querySelector('video')).not.toBeNull();
		expect(line.asked).toEqual([['around', FILE]]);
	});

	it('steps through the run the page keeps, by its arrows', async () => {
		await open();
		line.answer = { to: NEXT, around: { back: true, forward: false, goesOn: true } };
		(host.querySelector('[aria-label="Next"]')?.closest('button') as HTMLElement | null)?.click();
		await vi.waitFor(() => expect(line.shown).toContain(NEXT));
		expect(line.asked).toContainEqual(['forward', FILE]);
	});

	it.each([
		['the one after it', ['b', 'c'], 'c', ['b']],
		['nowhere, where that is the last', ['b', null], FILE, ['b']],
		['nowhere, where the page has no other', ['b', 'b'], FILE, ['b']]
	])('steps past a file it is refused, to %s', async (_to, answers, ends, gone) => {
		const said = vi.spyOn(toasts, 'show');
		await open();
		vi.mocked(api.get).mockRejectedValueOnce({ status: 404 });
		line.next = [...answers];

		(host.querySelector('[aria-label="Next"]')?.closest('button') as HTMLElement | null)?.click();

		await vi.waitFor(() => expect(line.gone).toEqual(gone));
		await vi.waitFor(() => expect(line.shown.at(-1)).toBe(ends));
		expect(line.next).toEqual([]);
		expect(said).not.toHaveBeenCalled();
	});

	describe('on a picture', () => {
		const drawnPicture = () => host.querySelector('video') === null;
		const picture = async (path: string) =>
			({ id: path.split('/').pop(), media_type: 'image', concealed: false }) as never;

		beforeEach(() => {
			dwell.known = true;
			dwell.pictures = true;
			dwell.mode = 'loop_all';
		});
		afterEach(() => vi.useRealTimers());

		it('the run brought up, asks for the next file once it has rested', async () => {
			await open();
			vi.useFakeTimers();
			line.next = [NEXT];
			vi.mocked(api.get).mockImplementationOnce(picture);
			host.querySelector('video')!.dispatchEvent(new Event('ended'));
			await vi.advanceTimersByTimeAsync(0);
			flushSync();
			expect(drawnPicture()).toBe(true);
			expect(line.asked.filter(([what]) => what === 'on')).toEqual([['on', FILE]]);

			await vi.advanceTimersByTimeAsync(PICTURE_SECONDS * 1000);
			expect(line.asked.filter(([what]) => what === 'on')).toEqual([
				['on', FILE],
				['on', NEXT]
			]);
		});

		it('the person stepped to, waits', async () => {
			await open();
			vi.useFakeTimers();
			line.next = [NEXT];
			vi.mocked(api.get).mockImplementationOnce(picture);
			(host.querySelector('[aria-label="Next"]')?.closest('button') as HTMLElement).click();
			await vi.advanceTimersByTimeAsync(0);
			flushSync();
			expect(drawnPicture()).toBe(true);
			await vi.advanceTimersByTimeAsync(60_000);
			expect(line.asked.some(([what]) => what === 'on')).toBe(false);
		});
	});

	it('goes when the file it was opened on is refused', async () => {
		vi.mocked(api.get).mockRejectedValueOnce({ status: 404 });
		host = document.createElement('div');
		mounted = mount(PopoutWindow, {
			target: host,
			props: { asset: FILE, at: 0, paused: false }
		});
		await vi.waitFor(() => expect(bridge.closePopout).toHaveBeenCalled());
	});

	it('hands its file back as it goes, at the second it had got to', async () => {
		await open();
		window.dispatchEvent(new Event('pagehide'));
		expect(line.handedBack).toEqual([[FILE, 42, expect.any(Boolean)]]);
	});

	it('closes itself for the key that goes back to full size', async () => {
		await open();
		window.dispatchEvent(new KeyboardEvent('keydown', { key: 'i' }));
		await vi.waitFor(() => expect(bridge.closePopout).toHaveBeenCalled());
	});
});
