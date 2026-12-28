/*
 * A finger on a phone's viewer: the file goes with it, the page beside comes in and stands over the
 * stage until the next file has its picture, and a magnified picture is moved rather than stepped.
 */
import { flushSync, mount, unmount } from 'svelte';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';

import AssetView from './AssetView.svelte';
import { pictureUp } from '$lib/design/testing-picture';
import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import { finger } from '$lib/components/player/finger.svelte';
import { openAsset } from '$lib/player/asset-view';
import { run } from '$lib/player/run.svelte';
import { motion } from '$lib/shell/motion.svelte';

vi.mock('$lib/shell/session.svelte', () => ({ session: { isAdmin: true, canSave: false } }));

vi.mock('$app/state', () => ({
	page: { route: { id: '/browse' }, url: new URL('http://localhost/browse'), state: {}, params: {} }
}));

vi.mock('$lib/api/client', () => ({
	api: {
		get: vi.fn(async (path: string) => {
			if (path === '/records/fields') return { subjects: {} };
			if (path.endsWith('/faces')) return { faces: [], looked: true };
			if (path === '/collections' || path === '/photo-sets' || path === '/songs')
				return { items: [] };
			const one = /^\/assets\/(\w)$/.exec(path);
			return one ? file(one[1]) : [];
		}),
		post: vi.fn(async () => ({})),
		put: vi.fn(async () => ({})),
		del: vi.fn(async () => ({}))
	},
	ApiError: class extends Error {}
}));

const file = vi.hoisted(() => (id: string) => ({
	id,
	media_type: id === 'v' ? 'video' : 'image',
	filename: `${id}.jpg`,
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
	duration_ms: 60_000,
	width: 1920,
	height: 1080,
	enriched: [],
	enriched_by: [],
	links: [],
	playback_repair: null,
	sprite: null,
	art: null
}));

let instance: ReturnType<typeof mount> | null = null;
let host: HTMLElement;
const props = $state({
	id: 'b',
	onnext: vi.fn(),
	onprevious: vi.fn(),
	onclose: vi.fn(),
	onpulled: vi.fn(),
	oncarried: vi.fn(async (_way: string) => true)
});

beforeEach(async () => {
	vi.clearAllMocks();
	phoneWidth.yes = true;
	finger.yes = true;
	motion.preference = 'full';
	host = document.body.appendChild(document.createElement('div'));
	openAsset(
		'b',
		['a', 'b', 'c'].map((id) => ({ id, runs: false }))
	);
	props.id = 'b';
	instance = mount(AssetView, { target: host, props });
	await up();
});

afterEach(() => {
	if (instance) unmount(instance);
	instance = null;
	host.remove();
	phoneWidth.yes = false;
	finger.yes = false;
	if (run.shuffle) run.toggle();
});

const swipe = () => host.querySelector<HTMLElement>('.swipe')!;
const picture = () => host.querySelector<HTMLElement>('.stage > img')!;
const carry = () => swipe().style.getPropertyValue('--carry');
const pages = () =>
	[...host.querySelectorAll('.page')].map(
		(one) =>
			`${['previous', 'next', 'here'].find((place) => one.classList.contains(place))} ${one.querySelector('img')?.getAttribute('src') ?? 'blank'}`
	);
const thumb = (id: string) => `/api/assets/${id}/thumb`;

/** The file asked for is drawn and its picture is up. */
async function up(): Promise<void> {
	await vi.waitFor(() => {
		flushSync();
		if (!picture()?.getAttribute('src')?.includes(`/${props.id}/`)) throw new Error('not drawn');
	});
	pictureUp(host);
	flushSync();
}

function touch(type: string, clientX: number, clientY = 400) {
	picture().dispatchEvent(
		new PointerEvent(type, {
			bubbles: true,
			pointerType: 'touch',
			isPrimary: true,
			pointerId: 1,
			clientX,
			clientY
		})
	);
	flushSync();
}

/** From 500, 400 by so much. */
function drag(x: number, y: number) {
	touch('pointerdown', 500);
	touch('pointermove', 500 + x, 400 + y);
	touch('pointerup', 500 + x, 400 + y);
}

it('stands the files either side beside the stage once the picture is up', () => {
	expect(pages()).toEqual([`previous ${thumb('a')}`, `next ${thumb('c')}`]);
});

it('goes with the finger, and back where it was when let go of early', async () => {
	touch('pointerdown', 500);
	touch('pointermove', 500, 360);
	expect(carry()).toBe('translate(0px, -40px)');
	touch('pointerup', 500, 360);
	expect(swipe().style.getPropertyValue('--carry-glide')).toContain('transform');
	await vi.waitFor(() => {
		flushSync();
		expect(carry()).toBe('');
	});
	expect(props.oncarried).not.toHaveBeenCalled();
});

it('covers the stage with the page carried in until the next file has its picture', async () => {
	drag(0, -300);
	await vi.waitFor(() => expect(props.oncarried).toHaveBeenCalledExactlyOnceWith('next'));
	expect(props.onnext).not.toHaveBeenCalled();
	flushSync();
	expect(pages()).toContain(`here ${thumb('c')}`);
	expect(carry()).toBe('');

	pictureUp(host);
	flushSync();
	expect(pages(), 'the picture left behind took the cover off').toContain(`here ${thumb('c')}`);

	props.id = 'c';
	await up();
	await vi.waitFor(() => {
		flushSync();
		expect(pages()).toEqual([`previous ${thumb('b')}`]);
	});
});

it('takes the page off by itself when the picture never says it is up', async () => {
	drag(0, -300);
	await vi.waitFor(() => expect(props.oncarried).toHaveBeenCalled());
	props.id = 'c';
	await vi.waitFor(() => {
		flushSync();
		expect(picture().getAttribute('src')).toContain('/c/');
	});
	await vi.waitFor(() => {
		flushSync();
		expect(pages().join()).not.toContain('here');
	});
});

it('puts the file back when there turned out to be none that way', async () => {
	props.oncarried.mockResolvedValueOnce(false);
	drag(0, 300);
	await vi.waitFor(() => expect(props.oncarried).toHaveBeenCalledExactlyOnceWith('previous'));
	await vi.waitFor(() => {
		flushSync();
		expect(pages().join()).not.toContain('here');
	});
});

it('carries in a blank page under Shuffle, whose next is drawn at the step', async () => {
	run.toggle();
	flushSync();
	drag(0, -300);
	await vi.waitFor(() => {
		flushSync();
		expect(pages()).toContain('here blank');
	});
});

it('only steps under reduced motion, carrying nothing', () => {
	motion.preference = 'reduce';
	touch('pointerdown', 500);
	touch('pointermove', 500, 100);
	expect(carry()).toBe('');
	touch('pointerup', 500, 100);
	expect(props.onnext).toHaveBeenCalledOnce();
	drag(0, 300);
	expect(props.onprevious).toHaveBeenCalledOnce();
	expect(props.oncarried).not.toHaveBeenCalled();
});

it('is taken to the right and away, whole', () => {
	touch('pointerdown', 500);
	touch('pointermove', 900);
	expect(props.onpulled).toHaveBeenLastCalledWith(400);
	touch('pointerup', 900);
	expect(props.onclose).toHaveBeenCalledOnce();
	expect(props.oncarried).not.toHaveBeenCalled();
});

it('opens Info to the left, stepping nothing', () => {
	drag(-400, 0);
	expect(document.querySelector('aside.drawer.open')).not.toBeNull();
	expect(props.onclose).not.toHaveBeenCalled();
	expect(props.oncarried).not.toHaveBeenCalled();
});

it('is moved, not stepped, while magnified', () => {
	picture().parentElement!.getBoundingClientRect = () => new DOMRect(0, 0, 400, 800);
	for (let taps = 0; taps < 2; taps += 1) {
		touch('pointerdown', 200);
		touch('pointerup', 200);
		touch('click', 200);
	}
	expect(picture().style.scale).toBe('2.5');
	drag(0, -300);
	expect(carry()).toBe('');
	drag(400, 0);
	drag(-400, 0);
	expect(props.oncarried).not.toHaveBeenCalled();
	expect(props.onclose).not.toHaveBeenCalled();
	expect(document.querySelector('aside.drawer.open')).toBeNull();
});

it('keeps the picture when a page beside it cannot be drawn', () => {
	const beside = host.querySelector('.page img')!;
	beside.dispatchEvent(new Event('error'));
	flushSync();
	expect(picture()).not.toBeNull();
});
