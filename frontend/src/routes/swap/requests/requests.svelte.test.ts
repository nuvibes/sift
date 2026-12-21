/* The Requests page: an admin sees who asked, and a guest how much they asked for. */

import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';

const held = vi.hoisted(() => ({ admin: true, every: vi.fn(), mine: vi.fn() }));

vi.mock('$app/navigation', () => ({ goto: vi.fn() }));
vi.mock('$lib/shell/session.svelte', () => ({
	session: {
		get isAdmin() {
			return held.admin;
		}
	}
}));
vi.mock('$lib/swap/requests', async (real) => ({
	...(await real<typeof import('$lib/swap/requests')>()),
	everyRequest: held.every,
	myRequests: held.mine
}));
vi.mock('$lib/components/swap/SwapTunnelChooser.svelte', async () => ({
	default: (await import('./Blank.test.svelte')).default
}));
vi.mock('$lib/components/organize/Thumb.svelte', async () => ({
	default: (await import('./Blank.test.svelte')).default
}));

import Page from './+page.svelte';

let host: HTMLElement;
let shown: ReturnType<typeof mount> | undefined;

afterEach(() => {
	if (shown) unmount(shown);
	shown = undefined;
	host?.remove();
	vi.clearAllMocks();
});

async function draw(): Promise<HTMLElement> {
	host = document.createElement('div');
	document.body.append(host);
	shown = mount(Page, { target: host });
	for (let turn = 0; turn < 5; turn++) {
		await tick();
		flushSync();
	}
	return host;
}

const AT = Math.floor(Date.now() / 1000);

it('names the guest who asked in sight, and says the request waits for an answer', async () => {
	held.admin = true;
	held.every.mockResolvedValue([
		{
			id: 'r1',
			guest_name: 'sam',
			state: 'waiting',
			asked_at: AT,
			files: ['a1', 'a2'],
			no_longer_shared: 0,
			session_id: null
		}
	]);

	const page = await draw();

	expect(page.querySelector('.who')?.textContent).toBe('sam');
	expect(page.querySelector('.state')?.textContent).toContain('Waiting for an answer');
	expect(page.textContent).toContain('Asked for 2 files');
});

it('tells a guest how many files each request of theirs asked for', async () => {
	held.admin = false;
	held.mine.mockResolvedValue([
		{ id: 'r1', state: 'waiting', asked_at: AT, files: 3, token: null, code: null }
	]);

	const page = await draw();

	expect(page.querySelector('.state')?.textContent).toContain('Waiting for an admin');
	expect(page.querySelector('.note')?.textContent).toBe('Asked for 3 files');
});

it('shows the first few requests and a Show N more', async () => {
	held.admin = false;
	held.mine.mockResolvedValue(
		Array.from({ length: 8 }, (_unused, at) => ({
			id: `r${at}`,
			state: 'declined',
			asked_at: AT,
			files: 1,
			token: null,
			code: null
		}))
	);

	const page = await draw();

	expect(page.querySelectorAll('.list > li')).toHaveLength(5);
	expect(page.textContent).toContain('Show 3 more');
});
