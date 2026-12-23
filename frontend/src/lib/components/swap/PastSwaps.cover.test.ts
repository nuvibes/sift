/* A past swap on a phone, where one column holds everything a row says. */
import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import { words } from '$lib/design/testing.svelte';
import { exactly } from '$lib/shell/when';
import PastSwaps from './PastSwaps.svelte';

const mocks = vi.hoisted(() => ({ read: vi.fn() }));

vi.mock('./swap', async (importOriginal) => ({
	...(await importOriginal<typeof import('./swap')>()),
	pastSwaps: mocks.read
}));

let drawn: Record<string, unknown> | null = null;

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	document.body.innerHTML = '';
	vi.resetAllMocks();
});
afterEach(() => {
	phoneWidth.yes = false;
});

async function settle() {
	for (let turn = 0; turn < 10; turn += 1) await tick();
	flushSync();
}

const SWAP = {
	session_id: 's1',
	started_at: 1_757_000_000,
	ended_at: 1_757_000_100,
	role: 'guest',
	two_way: false,
	only: null,
	device: 'ABCD-EFGH',
	device_name: 'harbor',
	files: 3,
	bytes: 3_000_000,
	back_files: 0,
	back_bytes: 0,
	reason: 'done',
	undone: false
};

it('says when it was and what moved under who it was with', async () => {
	mocks.read.mockResolvedValue({ swaps: [SWAP], total: 1 });
	phoneWidth.yes = true;
	drawn = mount(PastSwaps, { target: document.body }) as Record<string, unknown>;
	await settle();

	const who = words(document.querySelector('.who'));

	expect(who).toMatch(/^harbor Received /);
	expect(who).toContain(`${exactly(SWAP.started_at)}, 3 files, 3.0 MB`);
	expect(document.querySelector('.figure')).toBeNull();
});
