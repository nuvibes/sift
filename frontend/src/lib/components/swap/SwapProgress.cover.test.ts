/* A swap that moves, seen from either side, and the files it could not import. */
import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import { words } from '$lib/design/testing.svelte';
import { LIST_UNREAD, type SwapSession } from './swap';
import SwapProgress from './SwapProgress.svelte';

const mocks = vi.hoisted(() => ({ refused: vi.fn(), show: vi.fn(), files: vi.fn() }));

vi.mock('./swap', async (importOriginal) => ({
	...(await importOriginal<typeof import('./swap')>()),
	refusedFiles: mocks.refused,
	groupFiles: mocks.files
}));
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: mocks.show } }));

let drawn: Record<string, unknown> | null = null;

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	document.body.innerHTML = '';
	phoneWidth.yes = false;
	vi.resetAllMocks();
});

async function settle() {
	for (let turn = 0; turn < 10; turn += 1) await tick();
	flushSync();
}

const session = (over: object) =>
	({
		id: 's1',
		role: 'guest',
		two_way: false,
		sent_files: 1,
		received_files: 1,
		added_files: 0,
		wanted_files: 4,
		sent_bytes: 1_000_000,
		wanted_bytes: 4_000_000,
		rate_bps: null,
		streams: null,
		moving_since: null,
		manifest: [],
		refused: [],
		refused_count: 0,
		ending: false,
		...over
	}) as unknown as SwapSession;

async function draw(over: object) {
	const onend = vi.fn();
	drawn = mount(SwapProgress, {
		target: document.body,
		props: { session: session(over), onend }
	}) as Record<string, unknown>;
	await settle();
	return onend;
}

it('is the end of the swap by a press, and says how far it has come', async () => {
	const onend = await draw({});

	expect(document.querySelector('[role="progressbar"]')?.getAttribute('aria-valuenow')).toBe('25');
	[...document.querySelectorAll<HTMLButtonElement>('button')]
		.find((one) => words(one) === 'End the Swap')!
		.click();
	expect(onend).toHaveBeenCalledTimes(1);
});

it('says why each file was refused, and that the rest of them could not be read', async () => {
	const refused = Array.from({ length: 5 }, (_, at) => ({ title: `reed ${at}`, reason: 'bytes' }));
	mocks.refused
		.mockRejectedValueOnce(new Error('no'))
		.mockResolvedValueOnce({ files: [{ title: 'dune', reason: 'landing' }] });
	await draw({ refused, refused_count: 6 });
	const listed = () => [...document.querySelectorAll('.refused li')].map(words);
	const more = () => document.querySelector<HTMLButtonElement>('.show-more button')!;
	expect(words(document.querySelector('.refused-count')!)).toBe("6 files couldn't be imported");
	expect(listed()).toHaveLength(5);

	more().click();
	await settle();
	expect(mocks.show.mock.calls).toEqual([
		[LIST_UNREAD, { tone: 'error', failure: expect.anything() }]
	]);
	expect(listed()).toHaveLength(5);

	more().click();
	await settle();
	expect(mocks.refused.mock.calls).toEqual([
		['s1', 5],
		['s1', 5]
	]);
	expect(listed().at(-1)).toBe("dune Sift couldn't add this file to your library.");
});

const GROUP = {
	key: 'site:0',
	kind: 'site',
	index: null,
	name: 'marram',
	match_name: null,
	matched_by: null,
	local_id: null,
	usernames: 0,
	faces: 0,
	files: 4,
	bytes: 4_000_000,
	have: null,
	to_take: 4,
	held_same: 0,
	held_look: 0,
	state: 'crossing',
	done: 1,
	failed: 0,
	crossing: 0,
	left_out: null,
	sample: [],
	more: 0
};
const OTHER = { ...GROUP, key: 'site:1', name: 'dune', state: 'landed' };

it('draws what the swap carries, group by group', async () => {
	await draw({ manifest: [GROUP, OTHER] });

	const said = words(document.querySelector('[aria-label="What the Swap carries"]')!);
	expect(said).toContain('marram');
	expect(said).toContain('dune');
	expect(said).toContain('1 of 4');
});

it("reads on through a group's files from the swap itself", async () => {
	const file = (at: number) => ({
		key: `f${at}`,
		title: `reed ${at}.mp4`,
		kind: 'video',
		size: 1_000_000,
		duration_ms: null,
		width: null,
		height: null,
		held: null
	});
	phoneWidth.yes = true;
	mocks.files.mockResolvedValue({ files: [file(5)], total: 6 });
	const sample = [0, 1, 2, 3, 4].map(file);
	await draw({ manifest: [{ ...GROUP, files: 6, sample, more: 1 }, OTHER] });

	document.querySelector<HTMLElement>('[aria-label*="the files of marram"]')!.click();
	await settle();
	document.querySelector<HTMLElement>('[role="dialog"] [data-step="more"]')!.click();
	await settle();

	expect(mocks.files.mock.calls[0].slice(0, 3)).toEqual(['s1', 'site:0', 5]);
	expect(words(document.querySelector('[role="dialog"]'))).toContain('reed 5.mp4');
});
