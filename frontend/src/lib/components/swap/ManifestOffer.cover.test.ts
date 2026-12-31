/* An answer to an offer whose weighing or tunnels could not be read, and the order it is sent in. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import { words } from '$lib/design/testing.svelte';
import ManifestOffer from './ManifestOffer.svelte';
import type { ManifestGroup, Session } from './wire';

type Choose = Record<'skipped' | 'unticked' | 'ticked', Set<string>>;
const mocks = vi.hoisted(() => ({
	weigh: vi.fn(),
	tunnels: vi.fn(),
	choose: null as unknown
}));

vi.mock('./swap', async (importOriginal) => ({
	...(await importOriginal<typeof import('./swap')>()),
	weighAnswer: mocks.weigh,
	swapTunnels: mocks.tunnels
}));
/* The Manifest's own ticks have tests of their own; what they come to is this screen's. */
vi.mock('./SwapManifest.svelte', () => ({
	default: (_at: unknown, props: { choose: unknown }) => {
		mocks.choose = props.choose;
		return {};
	}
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

const group = (key: string, kind: string, index: number | null) =>
	({
		key,
		kind,
		index,
		name: key,
		to_take: 1,
		held_same: 0,
		held_look: 0,
		left_out: null
	}) as unknown as ManifestGroup;
const SESSION = {
	id: 's1',
	peer_name: null,
	peer_device: null,
	tunnel_name: 'harbor',
	offer: null,
	manifest: [
		group('reed', 'person', 10),
		group('dune', 'person', 2),
		group('site:1', 'site', null),
		group('box:1', 'collection', null)
	]
} as unknown as Session;

const choose = () => mocks.choose as Choose;
const bringing = () => words(document.querySelector('.bringing')!);
const button = (label: string) =>
	[...document.querySelectorAll<HTMLButtonElement>('.finish button')].find(
		(one) => words(one) === label
	)!;
const ontake = vi.fn();

beforeEach(async () => {
	mocks.weigh.mockResolvedValue({ files: 3, bytes: 3_000_000 });
	mocks.tunnels.mockRejectedValue(new Error('no'));
	drawn = mount(ManifestOffer, {
		target: document.body,
		props: { session: SESSION, ontake }
	}) as Record<string, unknown>;
	await settle();
});

it('sends people by their place in the offer, in order, and everything else by its key', async () => {
	for (const key of ['reed', 'site:1', 'dune', 'box:1']) choose().skipped.add(key);
	choose().unticked.add('f2').add('f1');
	await settle();
	expect(mocks.weigh).toHaveBeenLastCalledWith(
		's1',
		[2, 10],
		['f1', 'f2'],
		['box:1', 'site:1'],
		[]
	);

	button('Receive 3 files').click();

	expect(ontake.mock.calls).toEqual([[[2, 10], ['f1', 'f2'], ['box:1', 'site:1'], []]]);
});

it('says no time without a tunnel to measure, and still takes the files', () => {
	expect(bringing()).toMatch(/^You'll receive 3 files \S+ 3\.0 MB\.$/);
	expect(button('Receive 3 files').disabled).toBe(false);
});

it('falls back to everything not here yet where the answer could not be weighed', async () => {
	mocks.weigh.mockRejectedValue(new Error('no'));

	choose().skipped.add('reed');
	await settle();

	expect(bringing()).toContain("You'll receive 4 files \u00b7 0 B");
	button('Receive 4 files').click();
	expect(ontake.mock.calls).toEqual([[[10], [], [], []]]);
});

it('says how many files could not be compared, and nothing where every file was', async () => {
	expect(words(document.body)).not.toContain("couldn't compare");
	await unmount(drawn!);
	const offer = { uncompared: 3, files: 3, bytes: 1, offered_files: 3, offered_bytes: 1 };
	drawn = mount(ManifestOffer, {
		target: document.body,
		props: { session: { ...SESSION, offer } as unknown as Session, ontake }
	}) as Record<string, unknown>;
	await settle();
	expect(words(document.body)).toContain(
		"3 files \u00b7 1 B offered \u00b7 3 you don't have Sift couldn't compare 3 files, because the files don't have fingerprints, so you may already have similar ones."
	);
});
