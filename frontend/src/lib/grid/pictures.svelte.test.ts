/* A wall's pictures come a few together, and a picture whose element leaves stops. */
import { afterEach, beforeEach, expect, it } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';

import Avatar from '$lib/components/common/Avatar.svelte';
import FaceCovers from '$lib/components/faces/FaceCovers.svelte';
import Tile from '$lib/components/Tile.svelte';
import { PICTURES_TOGETHER, pictureTurn } from './pictures.svelte';

let host: HTMLElement;
let drawn: Record<string, unknown>[] = [];

beforeEach(() => {
	// A browser that loads pictures: without `decode` none ever answers, and none takes a turn.
	HTMLImageElement.prototype.decode = async () => {};
	host = document.body.appendChild(document.createElement('div'));
});

afterEach(async () => {
	for (const one of drawn) void unmount(one);
	drawn = [];
	flushSync();
	await tick();
	// @ts-expect-error jsdom's own absence, put back
	delete HTMLImageElement.prototype.decode;
	host.remove();
});

const faces = (card: string, many = 12) =>
	Array.from({ length: many }, (_one, at) => ({ track_id: `${card}-${at}`, art: null }));

function covers(card: string, many = 12) {
	const props = $state({ faces: faces(card, many) as never, most: 12 });
	const one = mount(FaceCovers, { target: host, props });
	drawn.push(one);
	flushSync();
	return { one, props };
}

const pictures = () => [...host.querySelectorAll('img')];
const asked = () => pictures().filter((img) => img.hasAttribute('src'));

it('asks for a few together, the next as each one loads or fails', async () => {
	covers('a');
	await tick();
	expect(asked().map((img) => img.getAttribute('src'))).toEqual(
		Array.from({ length: PICTURES_TOGETHER }, (_one, at) => `/api/faces/a-${at}/crop`)
	);

	asked()[0].dispatchEvent(new Event('load'));
	await tick();
	expect(asked()).toHaveLength(PICTURES_TOGETHER + 1);
	asked()[1].dispatchEvent(new Event('error'));
	await tick();
	expect(asked()).toHaveLength(PICTURES_TOGETHER + 2);
	// Its turn is over: a second answer from the same element gives back nothing.
	asked()[0].dispatchEvent(new Event('load'));
	await tick();
	expect(asked()).toHaveLength(PICTURES_TOGETHER + 2);
});

it('leaves connections free: a browser opens six', () => {
	expect(PICTURES_TOGETHER).toBeLessThan(6);
});

it('stops what a wall being left had on its way, and starts none of what waited', async () => {
	const { one } = covers('a');
	await tick();
	const [loaded, ...rest] = pictures();
	loaded.dispatchEvent(new Event('load'));
	await tick();
	let started = 0;
	const watching = new MutationObserver((all) => void (started += all.length));
	for (const img of rest.filter((one) => !one.hasAttribute('src')))
		watching.observe(img, { attributes: true });
	void unmount(one);
	drawn = [];
	flushSync();
	await tick();
	watching.disconnect();

	expect(started, 'a picture that was still waiting was asked for as it left').toBe(0);
	expect(loaded.hasAttribute('src'), 'a picture already drawn stays drawn').toBe(true);
	expect(rest.filter((img) => img.hasAttribute('src'))).toEqual([]);

	covers('b');
	await tick();
	expect(asked(), 'the turns of the wall that left were never given back').toHaveLength(
		PICTURES_TOGETHER
	);
});

it('does not load a picture again when its row is read again unchanged', async () => {
	const { props } = covers('a', 2);
	await tick();
	const first = asked()[0];
	const written: string[] = [];
	const watching = new MutationObserver((all) =>
		written.push(...all.map((one) => String(one.attributeName)))
	);
	watching.observe(first, { attributes: true });
	props.faces = faces('a', 2) as never;
	flushSync();
	await tick();
	expect(watching.takeRecords()).toEqual([]);
	expect(written).toEqual([]);
	watching.disconnect();
});

it('gives a tile of the file wall its turn, and leaves any other tile to the browser', async () => {
	const props = {
		item: { id: 'a', media_type: 'image' },
		width: 200,
		height: 120,
		thumbSrc: '/api/assets/a/thumb'
	};
	const leaves = Array.from({ length: PICTURES_TOGETHER }, () => pictureTurn(() => {}));
	await tick();
	drawn.push(mount(Tile, { target: host, props: { ...props, near: true } as never }));
	flushSync();
	await tick();
	expect(pictures()[0].hasAttribute('src'), 'it went ahead of the four before it').toBe(false);
	expect(pictures()[0].hasAttribute('loading'), 'put off, it would keep its turn').toBe(false);
	leaves.forEach((leave) => leave());
	await tick();
	expect(pictures()[0].getAttribute('src')).toBe('/api/assets/a/thumb');

	drawn.push(mount(Tile, { target: host, props: props as never }));
	flushSync();
	expect(pictures()[1].getAttribute('src')).toBe('/api/assets/a/thumb');
	expect(pictures()[1].getAttribute('loading')).toBe('lazy');
});

it("holds a lazy Avatar until its turn; one above the fold doesn't wait", async () => {
	const leaves = Array.from({ length: PICTURES_TOGETHER }, () => pictureTurn(() => {}));
	await tick();
	const props = { src: '/api/people/p1/cover', name: 'Bryn Calloway' };
	drawn.push(mount(Avatar, { target: host, props: { ...props, lazy: true } }));
	flushSync();
	await tick();
	expect(pictures()).toEqual([]);
	leaves[0]();
	await tick();
	flushSync();
	expect(pictures()[0].getAttribute('src')).toBe('/api/people/p1/cover');
	leaves.slice(1).forEach((leave) => leave());

	drawn.push(mount(Avatar, { target: host, props }));
	flushSync();
	expect(pictures()).toHaveLength(2);
});

it('gives back the turn of an Avatar that loaded, failed or left', async () => {
	const sent: HTMLImageElement[] = [];
	const own = globalThis.Image;
	// The image library loads the address through an element of its own.
	globalThis.Image = class extends own {
		constructor() {
			super();
			sent.push(this);
		}
	} as typeof Image;
	try {
		for (let at = 0; at < PICTURES_TOGETHER + 3; at += 1) {
			drawn.push(
				mount(Avatar, {
					target: host,
					props: { src: `/api/people/p${at}/cover`, name: 'Bryn Calloway', lazy: true }
				})
			);
		}
		flushSync();
		await tick();
		flushSync();
		expect(sent).toHaveLength(PICTURES_TOGETHER);
		sent[0].dispatchEvent(new Event('load'));
		await expect.poll(() => (flushSync(), sent.length)).toBe(PICTURES_TOGETHER + 1);
		sent[1].dispatchEvent(new Event('error'));
		await expect.poll(() => (flushSync(), sent.length)).toBe(PICTURES_TOGETHER + 2);
		void unmount(drawn.splice(2, 1)[0]);
		await expect.poll(() => (flushSync(), sent.length)).toBe(PICTURES_TOGETHER + 3);
	} finally {
		globalThis.Image = own;
	}
});
