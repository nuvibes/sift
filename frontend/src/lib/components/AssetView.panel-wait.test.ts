/*
 * The panel under the picture waits for the picture, and no longer than a picture can come.
 *
 * Its dozen reads are held until the first frame (`FileBand.pictured`) so they never queue in front
 * of the stream, capped at `PANEL_WAIT_MS` for a clip held paused. Where no frame is coming at all
 * (the record is not found, the file is hidden, the player cannot play it) the panel reads at
 * once rather than sitting out the cap. A clip that will play still waits for its first frame.
 */
import { flushSync, mount, unmount } from 'svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import AssetView from './AssetView.svelte';
import { api } from '$lib/api/client';
import { PANEL_WAIT_MS } from './file-band.svelte';

const served = vi.hoisted(() => ({
	detail: {} as Record<string, unknown>,
	gone: false,
	hold: null as Promise<void> | null,
	plan: 'plays' as 'plays' | 'missing' | 'refused' | 'unread' | 'stalls'
}));

vi.mock('$lib/shell/session.svelte', () => ({ session: { isAdmin: true, canSave: false } }));

vi.mock('$app/state', () => ({
	page: { route: { id: '/browse' }, url: new URL('http://localhost/browse'), state: {} }
}));

vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: () => {} } }));

vi.mock('$lib/api/client', () => {
	class ApiError extends Error {
		constructor(public status: number) {
			super(`status ${status}`);
		}
	}
	return {
		isMissing: (error: unknown) => (error as { status?: number })?.status === 404,
		api: {
			get: vi.fn(async (path: string) => {
				if (/^\/assets\/[^/]+$/.test(path)) {
					if (served.hold) await served.hold;
					if (served.gone) throw new ApiError(404);
					return structuredClone(served.detail);
				}
				if (path === '/collections' || path === '/photo-sets' || path === '/songs')
					return { items: [] };
				if (path === '/records/fields') return { subjects: {} };
				if (path.endsWith('/faces')) return { faces: [], looked: true };
				return [];
			}),
			post: vi.fn(async () => ({})),
			put: vi.fn(async () => ({})),
			del: vi.fn(async () => ({}))
		},
		ApiError
	};
});

/* The plan as each case needs it; the attach stood in for, since no stream plays here. */
vi.mock('$lib/player/playback', async () => {
	const real = await vi.importActual<typeof import('$lib/player/playback')>('$lib/player/playback');
	const { ApiError } = await import('$lib/api/client');
	const plan = (over: Record<string, unknown>) => ({
		route: 'direct',
		reason: 'plays as it is',
		url: '/api/assets/v-1/stream',
		scale_height: null,
		projected_realtime: null,
		streamable: true,
		duration_ms: 11_000,
		resume_ms: null,
		view_at_ms: 2_750,
		...over
	});
	return {
		...real,
		takePlan: () => null,
		planFor: async () => {
			if (served.plan === 'missing')
				throw new (ApiError as unknown as new (s: number) => Error)(404);
			if (served.plan === 'refused') throw new Error('offline');
			if (served.plan === 'unread') return plan({ route: 'unread', reason: 'Not processed yet' });
			if (served.plan === 'stalls')
				return plan({ route: 'transcode', reason: 'Too slow', streamable: false });
			return plan({});
		},
		attach: () => ({ detach: () => {} }),
		startAt: () => null
	};
});

vi.mock('$lib/settings-ui/settings', () => ({
	fetchSettingValues: vi.fn(async () => new Map<string, unknown>()),
	saveSettings: vi.fn(async () => {}),
	onSettingsSaved: vi.fn()
}));

function clip(over: Record<string, unknown> = {}) {
	return {
		id: 'v-1',
		media_type: 'video',
		filename: 'a-reel.mp4',
		original_filename: null,
		concealed: false,
		favorite: false,
		rating: null,
		hidden: false,
		hidden_here: false,
		shared: false,
		restricted: false,
		shared_here: false,
		restricted_here: false,
		added_at: 1_700_000_000,
		duration_ms: 11_000,
		width: 720,
		height: 1280,
		enriched: [],
		enriched_by: [],
		links: [],
		playback_repair: null,
		sprite: null,
		art: null,
		...over
	};
}

let instance: ReturnType<typeof mount> | null = null;
let host: HTMLElement;

beforeEach(() => {
	vi.useFakeTimers();
	vi.mocked(api.get).mockClear();
	served.detail = clip();
	served.gone = false;
	served.hold = null;
	served.plan = 'plays';
	host = document.createElement('div');
	document.body.appendChild(host);
});

afterEach(() => {
	if (instance) unmount(instance);
	instance = null;
	host.remove();
	vi.useRealTimers();
});

/** Whether the band's first list, the people in the file, has been asked for. */
function panelRead(): boolean {
	return vi.mocked(api.get).mock.calls.some(([path]) => String(path) === '/assets/v-1/people');
}

/** Mount, then let `ms` of the clock pass in small steps, every answer landing between them. */
async function openFor(ms: number): Promise<void> {
	instance = mount(AssetView, { target: host, props: { id: 'v-1' } });
	for (let passed = 0; passed < ms; passed += 10) {
		await vi.advanceTimersByTimeAsync(10);
		flushSync();
	}
}

/* Well short of the cap: a read seen by now was not the timer's. */
const EARLY = 200;

describe('the panel when no frame is coming', () => {
	it('reads immediately when the playback plan finds no bytes', async () => {
		served.plan = 'missing';
		await openFor(EARLY);
		expect(panelRead(), 'the panel sat out the cap on an unreadable file').toBe(true);
	});

	it('reads immediately when the plan could not be asked', async () => {
		served.plan = 'refused';
		await openFor(EARLY);
		expect(panelRead()).toBe(true);
	});

	it('reads immediately for a file Sift has not read and one that would stall', async () => {
		served.plan = 'unread';
		await openFor(EARLY);
		expect(panelRead()).toBe(true);
		unmount(instance!);
		instance = null;
		vi.mocked(api.get).mockClear();
		served.plan = 'stalls';
		await openFor(EARLY);
		expect(panelRead()).toBe(true);
	});

	it('reads immediately for a hidden file', async () => {
		served.detail = clip({ concealed: true });
		await openFor(EARLY);
		expect(host.textContent).toContain('This file is hidden');
		expect(panelRead(), 'the panel sat out the cap on a hidden file').toBe(true);
	});

	it('reads immediately when the record is not found', async () => {
		served.gone = true;
		await openFor(EARLY);
		expect(host.textContent).toContain("Sift couldn't find this file");
		expect(panelRead(), 'the panel sat out the cap on a missing record').toBe(true);
	});
});

describe("the Options menu's read", () => {
	const asked = () =>
		vi.mocked(api.get).mock.calls.filter(([path]) => String(path) === '/assets/v-1/organize')
			.length;

	it("begins with the file's own read, not once the file has drawn, and is asked once", async () => {
		let answer = () => {};
		served.hold = new Promise<void>((resolve) => (answer = resolve));
		await openFor(20);
		expect(host.textContent).toContain('Loading');
		expect(asked(), 'the menu waited for the record').toBe(1);
		answer();
		await vi.advanceTimersByTimeAsync(20);
		flushSync();
		expect(host.textContent).not.toContain('Loading file info');
		expect(asked(), 'the menu asked a second time').toBe(1);
	});
});

describe('the panel when a clip will play', () => {
	it('still waits for the first frame, or the cap', async () => {
		await openFor(EARLY);
		expect(host.querySelector('video'), 'the clip was not put on the stage').not.toBeNull();
		expect(panelRead(), 'the panel queued in front of the stream').toBe(false);
		expect(
			vi.mocked(api.get).mock.calls.some(([path]) => String(path) === '/assets/v-1/organize'),
			"the Options menu's rows waited for the picture"
		).toBe(true);
		await vi.advanceTimersByTimeAsync(PANEL_WAIT_MS - EARLY);
		flushSync();
		expect(panelRead()).toBe(true);
	});
});
