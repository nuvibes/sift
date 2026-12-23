/*
 * A board of face cards asks for the crops near the screen, not every crop on the page.
 *
 * The property held: with an observer that reports which elements are near, only those cards'
 * crops carry an address; the rest hold their room with none, and gain one when they come near.
 * A wall of people (`Avatar lazy`) and a card's still (`Thumb`) wait the same way.
 */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

vi.mock('$lib/people/faces.svelte', () => ({
	cropUrl: (face: { track_id: string }) => `/api/faces/${face.track_id}/crop`,
	blankOnRefusal: () => {}
}));

import FaceCovers from '$lib/components/faces/FaceCovers.svelte';
import NearCrop from '$lib/components/faces/NearCrop.svelte';
import Avatar from '$lib/components/common/Avatar.svelte';
import Thumb from '$lib/components/organize/Thumb.svelte';
import { NEAR_SCREENS } from './justify';
import { nearNow, waitingCount, whenNear } from './near';

/** The observers made, each with what it watches, so a test says which elements are near. */
let made: FakeObserver[] = [];

class FakeObserver {
	watched = new Set<Element>();
	constructor(
		readonly tell: IntersectionObserverCallback,
		readonly options: IntersectionObserverInit
	) {
		made.push(this);
	}
	observe(element: Element) {
		this.watched.add(element);
	}
	unobserve(element: Element) {
		this.watched.delete(element);
	}
	disconnect() {
		this.watched.clear();
	}
	/** Reports these elements near, as the browser does after a layout. */
	near(elements: Element[]) {
		const entries = elements
			.filter((element) => this.watched.has(element))
			.map((target) => ({ target, isIntersecting: true }) as IntersectionObserverEntry);
		this.tell(entries, this as unknown as IntersectionObserver);
		flushSync();
	}
}

beforeEach(() => {
	made = [];
	vi.stubGlobal('IntersectionObserver', FakeObserver);
});

afterEach(() => {
	vi.unstubAllGlobals();
	document.body.innerHTML = '';
});

const faces = (card: number, many: number) =>
	Array.from({ length: many }, (_one, at) => ({ track_id: `card-${card}-face-${at}` })) as never;

/** A board of `cards` cards of twelve crops, as the Faces walls draw them. */
function board(cards: number) {
	const host = document.createElement('div');
	document.body.append(host);
	const drawn = Array.from({ length: cards }, (_one, card) => {
		const cell = document.createElement('div');
		host.append(cell);
		return mount(FaceCovers, {
			target: cell,
			props: { faces: faces(card, 12), most: 12, href: `/organize/faces/${card}` } as never
		});
	});
	flushSync();
	return {
		host,
		rows: () => [...host.querySelectorAll('.faces')],
		asked: () => [...host.querySelectorAll('img')].filter((img) => img.getAttribute('src')),
		close: () => drawn.forEach((one) => void unmount(one))
	};
}

it("asks for no crop until a card is near, then only that card's", () => {
	const drawn = board(22);
	const imgs = drawn.host.querySelectorAll('img');
	expect(imgs.length).toBe(22 * 12);
	// Mounted, every cell holds its room: nothing has been asked for yet.
	expect(drawn.asked()).toHaveLength(0);

	// The first eight cards are on screen or within half a screen of it.
	made[0].near(drawn.rows().slice(0, 8));
	expect(drawn.asked()).toHaveLength(8 * 12);
	expect(drawn.asked()[0].getAttribute('src')).toBe('/api/faces/card-0-face-0/crop');
	for (const img of imgs) expect(img.getAttribute('decoding')).toBe('async');

	// Scrolled on: the next card comes near and asks for its own.
	made[0].near(drawn.rows().slice(8, 9));
	expect(drawn.asked()).toHaveLength(9 * 12);
	drawn.close();
});

it("watches the scrolling box with the wall's own distance, one observer for the board", () => {
	const drawn = board(5);
	expect(made).toHaveLength(1);
	expect(made[0].options.rootMargin).toBe(`${NEAR_SCREENS * 100}% 0px`);
	expect(made[0].watched.size).toBe(5);
	drawn.close();
	// Unmounted, nothing is left watched and the observer is let go.
	expect(waitingCount()).toBe(0);
	expect(made[0].watched.size).toBe(0);
});

it('stops watching a card once it has asked', () => {
	const drawn = board(3);
	made[0].near(drawn.rows().slice(0, 1));
	expect(made[0].watched.size).toBe(2);
	drawn.close();
});

it('asks immediately where nothing can observe, so a picture is never withheld for good', () => {
	vi.unstubAllGlobals();
	const saved = globalThis.IntersectionObserver;
	// @ts-expect-error jsdom's own absence, restored below
	delete globalThis.IntersectionObserver;
	const told = vi.fn();
	const element = document.createElement('div');
	document.body.append(element);
	whenNear(told)(element);
	expect(told).toHaveBeenCalledOnce();
	if (saved) globalThis.IntersectionObserver = saved;
});

it('counts everything inside a box as near when told to, and nothing outside it', () => {
	const drawn = board(3);
	nearNow(drawn.rows()[1].parentElement as Element);
	flushSync();
	expect(drawn.asked().map((img) => img.getAttribute('src'))).toEqual(
		Array.from({ length: 12 }, (_one, at) => `/api/faces/card-1-face-${at}/crop`)
	);
	expect(waitingCount()).toBe(2);
	drawn.close();
});

it('holds a single crop until it is near', () => {
	const host = document.createElement('div');
	document.body.append(host);
	const one = mount(NearCrop, { target: host, props: { face: { track_id: 't1' } } });
	flushSync();
	const img = host.querySelector('img') as HTMLImageElement;
	expect(img.getAttribute('src')).toBe(null);
	made[0].near([img]);
	expect(img.getAttribute('src')).toBe('/api/faces/t1/crop');
	void unmount(one);
});

it('gives a lazy Avatar no address until it is near; an eager one asks immediately', () => {
	const host = document.createElement('div');
	document.body.append(host);
	const lazy = mount(Avatar, {
		target: host,
		props: { src: '/api/people/p1/cover', name: 'Bryn Calloway', lazy: true }
	});
	flushSync();
	expect(host.querySelector('img')).toBe(null);
	// The blank ground, not the letter: a letter would say nobody chose a picture.
	expect(host.querySelector('.monogram.waiting')).not.toBe(null);
	const root = host.querySelector('.avatar') as HTMLElement;
	made[0].near([root]);
	expect(host.querySelector('img')?.getAttribute('src')).toBe('/api/people/p1/cover');
	void unmount(lazy);

	const eager = mount(Avatar, {
		target: host,
		props: { src: '/api/people/p2/cover', name: 'Cassia Lynn' }
	});
	flushSync();
	expect(host.querySelector('img')?.getAttribute('src')).toBe('/api/people/p2/cover');
	void unmount(eager);
});

it("holds a card's still until it is near", () => {
	const host = document.createElement('div');
	document.body.append(host);
	const one = mount(Thumb, { target: host, props: { kind: 'face', id: 'f9' } });
	flushSync();
	const img = host.querySelector('img') as HTMLImageElement;
	expect(img.getAttribute('src')).toBe(null);
	made[0].near([img]);
	expect(img.getAttribute('src')).toBe('/api/faces/f9/crop');
	void unmount(one);
});
