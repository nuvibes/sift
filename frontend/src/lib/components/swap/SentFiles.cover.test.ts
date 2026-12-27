/* Files a guest was already sent, read a page at a time and opened in place. */
import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import { words } from '$lib/design/testing.svelte';
import { REQUEST_WORDS, type SentBefore } from '$lib/swap/requests';
import SentFiles from './SentFiles.svelte';

const mocks = vi.hoisted(() => ({ show: vi.fn(), open: vi.fn() }));

vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: mocks.show } }));
vi.mock('$lib/player/asset-view', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/player/asset-view')>()),
	openAssetInstead: mocks.open
}));

let drawn: Record<string, unknown> | null = null;

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	document.body.innerHTML = '';
	vi.resetAllMocks();
});

async function settle() {
	for (let turn = 0; turn < 10; turn += 1) await tick();
	flushSync();
}

const NOW = 1_757_000_000;
const file = (at: number, name: string | null = `reed ${at}.mp4`): SentBefore => ({
	id: `a${at}`,
	name,
	art: null,
	files: null,
	kind: 'asset',
	media_type: 'video',
	sent_at: NOW - 3 * 86_400,
	shared: true
});

async function draw(
	total: number,
	read: (offset: number) => Promise<{ items: SentBefore[]; total: number }>
) {
	drawn = mount(SentFiles, { target: document.body, props: { total, read, now: NOW } }) as Record<
		string,
		unknown
	>;
	await settle();
}

const names = () => [...document.querySelectorAll('.file a')].map(words);

it('names each file with the day it was sent, and opens its picture in place', async () => {
	await draw(2, async () => ({ items: [file(1), file(2, null)], total: 2 }));

	expect(names()).toEqual(['reed 1.mp4', REQUEST_WORDS.unnamed(file(2, null))]);
	expect(words(document.querySelector('.note')!)).toMatch(/^on \S+/);
	const picture = document.querySelector<HTMLAnchorElement>('.picture a')!;
	expect(picture.getAttribute('href')).toBe('/asset/a1');
	picture.addEventListener('click', (event) => event.preventDefault());
	picture.click();
	expect(mocks.open.mock.calls.map(([, id]) => id)).toEqual(['a1']);
});

it('reads on from where the list has got to, and draws a file once', async () => {
	const read = vi.fn(async (offset: number) => ({
		items: offset === 0 ? [1, 2, 3, 4, 5].map((at) => file(at)) : [file(5), file(6)],
		total: 6
	}));
	await draw(6, read);
	expect(names()).toHaveLength(5);

	document.querySelector<HTMLButtonElement>('.show-more button')!.click();
	await settle();

	expect(read.mock.calls).toEqual([[0], [5]]);
	expect(names()).toEqual([1, 2, 3, 4, 5, 6].map((at) => `reed ${at}.mp4`));
});

it('says when they could not be read, once', async () => {
	const read = vi.fn().mockRejectedValue(new Error('no'));
	await draw(3, read);

	expect(mocks.show.mock.calls).toEqual([
		[REQUEST_WORDS.sentFailed, { tone: 'error', failure: expect.anything() }]
	]);
	expect(read).toHaveBeenCalledTimes(1);
});
