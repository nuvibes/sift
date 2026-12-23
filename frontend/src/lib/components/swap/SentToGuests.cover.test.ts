/* What each guest was sent: more guests by a press, the way to a guest, and a record not read. */
import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import { words } from '$lib/design/testing.svelte';
import { jobChanges } from '$lib/library/changes.svelte';
import { REQUEST_WORDS, USERS_HREF } from '$lib/swap/requests';
import SentToGuests from './SentToGuests.svelte';

const mocks = vi.hoisted(() => ({ get: vi.fn(), open: vi.fn() }));

vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get: mocks.get }
}));
vi.mock('$lib/settings-ui/settings-link', () => ({
	followSettingsLink: (event: MouseEvent, href: string) => {
		event.preventDefault();
		mocks.open(href);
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

const guest = (at: number) => ({
	guest_id: `g${at}`,
	guest_name: `reed ${at}`,
	files: 1,
	requests: 1,
	newest: 1_757_000_000
});
const FILE = { id: 'a1', name: 'reed.mp4', art: null, kind: 'asset', sent_at: 1_757_000_000 };
const answer =
	(total: number) =>
	async (path: string, { query }: { query: { limit: number } }) =>
		path === '/swap/sent'
			? { items: Array.from({ length: Math.min(total, query.limit) }, (_, at) => guest(at)), total }
			: { items: [FILE], total: 1 };
const reads = () => mocks.get.mock.calls.filter(([path]) => path === '/swap/sent');

async function draw() {
	drawn = mount(SentToGuests, { target: document.body }) as Record<string, unknown>;
	await settle();
}

const names = () => [...document.querySelectorAll('.who')].map(words);
const more = () => document.querySelector<HTMLButtonElement>('.show-more button')!;

it('reads further guests once the ones it holds are all shown', async () => {
	mocks.get.mockImplementation(answer(22));
	await draw();
	expect(reads()).toEqual([['/swap/sent', { query: { limit: 20, offset: 0 } }]]);

	for (let press = 0; press < 10 && names().length < 22; press += 1) {
		more().click();
		await settle();
	}

	expect(names()).toHaveLength(22);
	expect(reads()).toHaveLength(2);
	expect(reads()[1]).toEqual(['/swap/sent', { query: { limit: 40, offset: 0 } }]);
});

it("opens the guests' own list from a guest's name", async () => {
	mocks.get.mockImplementation(answer(1));
	await draw();

	document.querySelector<HTMLAnchorElement>('.who')!.click();

	expect(mocks.open.mock.calls).toEqual([[USERS_HREF]]);
});

it('says the record could not be read, and keeps the guests it held', async () => {
	mocks.get.mockImplementation(answer(1));
	await draw();
	mocks.get.mockRejectedValueOnce(new Error('no'));

	jobChanges.changed();
	await settle();
	expect(document.querySelector('[role="alert"]')?.textContent).toContain(
		REQUEST_WORDS.guestsFailed
	);
	expect(names()).toEqual(['reed 0']);

	jobChanges.changed();
	await settle();
	expect(document.querySelector('[role="alert"]')).toBeNull();
});
