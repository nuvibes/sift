/* A GIF replaced by the next one in the same view: what the first still has to say is nobody's. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

const files = vi.hoisted(() => new Map<string, () => Promise<Response>>());
vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	fetchInSession: (path: string) => files.get(path)!(),
	api: { get: async () => ({ filename: 'one.gif', concealed: false }) }
}));
vi.mock('$lib/settings-ui/settings', () => ({
	fetchSettingValues: vi.fn(async () => new Map<string, unknown>()),
	saveSettings: vi.fn(async () => {}),
	onSettingsSaved: vi.fn()
}));

import StillView from './StillView.svelte';

/** A decoder as the browser's is: a frame asked for and not decoded yet is refused on `close`. */
class Decoder {
	static all: Decoder[] = [];
	tracks = { ready: Promise.resolve(), selectedTrack: { frameCount: 5 } };
	#asked: ((why: Error) => void)[] = [];
	constructor() {
		Decoder.all.push(this);
	}
	decode({ frameIndex }: { frameIndex: number }) {
		if (frameIndex > 0) return new Promise((_done, refuse) => this.#asked.push(refuse));
		const image = { displayWidth: 320, displayHeight: 240, duration: 20_000, close: () => {} };
		return Promise.resolve({ image });
	}
	get decoding() {
		return this.#asked.length > 0;
	}
	close() {
		for (const refuse of this.#asked.splice(0)) refuse(new Error('Aborted due to close()'));
	}
}

const gif = async () =>
	new Response(new ArrayBuffer(8), { headers: { 'content-type': 'image/gif' } });
let host: HTMLElement;
let view: Record<string, unknown> | null = null;

beforeEach(() => {
	Decoder.all = [];
	vi.stubGlobal('ImageDecoder', Decoder);
	host = document.body.appendChild(document.createElement('div'));
});

afterEach(() => {
	if (view) void unmount(view);
	view = null;
	host.remove();
	files.clear();
	vi.unstubAllGlobals();
});

function draw(id: string, onpicturesize: (size: { width: number; height: number }) => void) {
	const props = $state({ id, mediaType: 'gif', compact: true, onpicturesize });
	view = mount(StillView, { target: host, props });
	flushSync();
	return props;
}

async function settled() {
	for (let turn = 0; turn < 20; turn += 1) await Promise.resolve();
	await new Promise((done) => setTimeout(done, 0));
	flushSync();
}

it('draws the next GIF when the one before was still decoding a frame', async () => {
	files.set('/api/assets/one/stream', gif);
	files.set('/api/assets/two/stream', gif);
	const props = draw('one', () => {});
	await vi.waitFor(() => expect(Decoder.all[0]?.decoding).toBe(true));

	props.id = 'two';
	flushSync();
	await settled();
	await vi.waitFor(() => expect(Decoder.all).toHaveLength(2));
	expect(host.textContent).not.toContain("Sift can't reach this file");
	expect(host.querySelector('canvas'), 'the next GIF is drawn').not.toBeNull();
});

it.each([
	['fails', () => Promise.reject(new Error('gone'))],
	['is drawn', gif]
])('hears nothing of a file already replaced when it %s late', async (_how, ends) => {
	let late!: () => void;
	files.set(
		'/api/assets/one/stream',
		() => new Promise((done, refuse) => (late = () => void ends().then(done, refuse)))
	);
	files.set('/api/assets/two/stream', () => new Promise(() => {}));
	const sized = vi.fn();
	const props = draw('one', sized);
	props.id = 'two';
	flushSync();

	late();
	await settled();
	expect(host.textContent).not.toContain("Sift can't reach this file");
	expect(host.querySelector('canvas')).not.toBeNull();
	expect(sized, "the size of a file that isn't this one").not.toHaveBeenCalled();
});

it('still says so when the GIF on screen is the one that fails', async () => {
	files.set('/api/assets/one/stream', () => Promise.reject(new Error('gone')));
	draw('one', () => {});
	await settled();
	expect(host.textContent).toContain("Sift can't reach one.gif");
});
