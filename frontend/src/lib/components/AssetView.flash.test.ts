import { flushSync, mount, unmount } from 'svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import AssetView from './AssetView.svelte';
import { api } from '$lib/api/client';
import { jobChanges } from '$lib/library/changes.svelte';
import { pictureUp } from '$lib/design/testing-picture';

const served = vi.hoisted(() => ({
	detail: {} as Record<string, unknown>,
	similar: { tier: 'looks', items: [] as Record<string, unknown>[] }
}));
const attached = vi.hoisted(() => ({ attaches: 0, detaches: 0 }));

vi.mock('$lib/shell/session.svelte', () => ({ session: { isAdmin: true, canSave: false } }));

vi.mock('$app/state', () => ({
	page: { route: { id: '/browse' }, url: new URL('http://localhost/browse'), state: {} }
}));

vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: () => {} } }));

vi.mock('$lib/api/client', () => ({
	api: {
		get: vi.fn(async (path: string) => {
			if (path === '/collections' || path === '/photo-sets' || path === '/songs')
				return { items: [] };
			if (path === '/records/fields') return { subjects: {} };
			if (path.endsWith('/faces')) return { faces: [], looked: true };
			if (path.endsWith('/similar')) return served.similar;
			if (/^\/assets\/[^/]+$/.test(path)) return structuredClone(served.detail);
			return [];
		}),
		post: vi.fn(async () => ({})),
		put: vi.fn(async () => ({})),
		del: vi.fn(async () => ({}))
	},
	ApiError: class extends Error {}
}));

vi.mock('$lib/player/playback', async () => {
	const real = await vi.importActual<typeof import('$lib/player/playback')>('$lib/player/playback');
	return {
		...real,
		planFor: async (id: string) => ({
			route: 'direct',
			reason: 'plays as it is',
			url: `/api/assets/${id}/stream`,
			scale_height: null,
			projected_realtime: null,
			streamable: true,
			duration_ms: 11_000,
			resume_ms: null,
			view_at_ms: 2_750
		}),
		attach: (video: HTMLVideoElement, plan: { url: string }) => {
			attached.attaches += 1;
			video.setAttribute('src', plan.url);
			return {
				detach: () => {
					attached.detaches += 1;
					video.removeAttribute('src');
				}
			};
		},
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
		views: 1,
		last_viewed_at: 1_700_000_000,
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
	vi.mocked(api.get).mockClear();
	attached.attaches = 0;
	attached.detaches = 0;
	host = document.createElement('div');
	document.body.appendChild(host);
});

afterEach(() => {
	if (instance) unmount(instance);
	instance = null;
	host.remove();
});

function underReads(): Record<string, number> {
	const counted: Record<string, number> = {};
	for (const [path] of vi.mocked(api.get).mock.calls) {
		const part = /^\/assets\/[^/]+\/(faces|similar|same-music|organize)$/.exec(String(path));
		if (part) counted[part[1]] = (counted[part[1]] ?? 0) + 1;
	}
	return counted;
}

function recordReads(): number {
	return vi.mocked(api.get).mock.calls.filter(([path]) => /^\/assets\/[^/]+$/.test(String(path)))
		.length;
}

describe('a clip playing in the popout while its record changes', () => {
	it('keeps the stage, the element and its source, and asks nothing under the picture again', async () => {
		served.detail = clip();
		served.similar.items = ['v-2', 'v-3'].map((id) => ({
			id,
			media_type: 'image',
			width: 720,
			height: 1280,
			duration_ms: null,
			art: null,
			unreachable: false
		}));
		instance = mount(AssetView, { target: host, props: { id: 'v-1' } });
		await vi.waitFor(() => {
			flushSync();
			if (!host.querySelector('.stage video')?.getAttribute('src')) throw new Error('not playing');
		});
		pictureUp(host);
		await vi.waitFor(() => {
			flushSync();
			if (!underReads().similar || !underReads().faces) throw new Error('not asked yet');
			if (!host.querySelector('section.similar')) throw new Error('no lookalikes yet');
		});
		const lookalikes = host.querySelector('section.similar');
		expect(lookalikes?.querySelectorAll('img')).toHaveLength(2);
		const stage = host.querySelector('.stage') as HTMLElement;
		const video = stage.querySelector('video') as HTMLVideoElement;
		const source = video.getAttribute('src');
		const children = [...stage.children];
		const before = underReads();
		const moved: MutationRecord[] = [];
		const watcher = new MutationObserver((records) => moved.push(...records));
		watcher.observe(stage, { childList: true });
		watcher.observe(video, { attributes: true, attributeFilter: ['src', 'poster'] });

		for (const name of ['play', 'playing', 'timeupdate', 'timeupdate', 'timeupdate']) {
			video.dispatchEvent(new Event(name));
		}
		served.detail = clip({ views: 2, last_viewed_at: 1_700_000_004 });
		const reads = recordReads();
		jobChanges.changed();
		await vi.waitFor(() => {
			flushSync();
			if (recordReads() === reads) throw new Error('the record was not read again');
		});
		await new Promise((done) => setTimeout(done, 50));
		flushSync();
		for (const name of ['timeupdate', 'timeupdate', 'pause', 'play', 'timeupdate']) {
			video.dispatchEvent(new Event(name));
		}
		flushSync();
		watcher.disconnect();

		expect(underReads(), 'a strip under the picture emptied and asked again').toEqual(before);
		expect(host.querySelector('section.similar'), 'the lookalikes were drawn again').toBe(
			lookalikes
		);
		expect(host.querySelector('.stage'), 'the stage was rebuilt').toBe(stage);
		expect(stage.querySelector('video'), 'the element was replaced').toBe(video);
		expect(video.getAttribute('src')).toBe(source);
		expect([...stage.children]).toEqual(children);
		expect(moved, 'the stage or the element changed while playing').toEqual([]);
		expect(attached).toEqual({ attaches: 1, detaches: 0 });
	});
});
