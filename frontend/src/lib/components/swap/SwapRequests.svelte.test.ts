/* Requests on the Swaps page: who asked and for which files by name, for the admin and the guest alike. */

import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';

const held = vi.hoisted(() => ({
	admin: true,
	every: vi.fn(),
	mine: vi.fn(),
	files: vi.fn(),
	decline: vi.fn(),
	undo: vi.fn()
}));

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
	myRequests: held.mine,
	filesOfRequest: held.files,
	declineRequest: held.decline,
	undoDecline: held.undo
}));
vi.mock('$lib/components/swap/SwapTunnelChooser.svelte', async () => ({
	default: (await import('./Blank.test.svelte')).default
}));
vi.mock('$lib/components/organize/Thumb.svelte', async () => ({
	default: (await import('./Blank.test.svelte')).default
}));

import { ApiError } from '$lib/api/client';
import { toasts } from '$lib/shell/toasts.svelte';
import Page from './SwapRequests.svelte';

let host: HTMLElement;
let shown: ReturnType<typeof mount> | undefined;

afterEach(() => {
	if (shown) unmount(shown);
	shown = undefined;
	host?.remove();
	toasts.clear();
	vi.clearAllMocks();
});

async function draw(): Promise<HTMLElement> {
	host = document.createElement('div');
	document.body.append(host);
	shown = mount(Page, { target: host });
	await settle();
	return host;
}

async function settle(): Promise<void> {
	for (let turn = 0; turn < 8; turn++) {
		await tick();
		flushSync();
	}
}

const AT = Math.floor(Date.now() / 1000);

const file = (id: string, more: object = {}) => ({
	id,
	media_type: 'video',
	name: `${id}.mp4`,
	art: null,
	shared: true,
	...more
});
const files = (...items: object[]) => ({ items, total: items.length });
const words = (drawn: HTMLElement, at: string) =>
	drawn.querySelector(at)?.textContent?.replace(/\s+/g, ' ').trim();
const links = (drawn: HTMLElement, at: string) =>
	[...drawn.querySelectorAll(`${at} a`)].map((one) => [
		one.textContent?.trim(),
		one.getAttribute('href')
	]);
const page = (...items: object[]) => ({ items, total: items.length });

it('names the guest who asked and each file, and says which is no longer shared', async () => {
	held.admin = true;
	held.every.mockResolvedValue(
		page({
			id: 'r1',
			guest_name: 'sam',
			state: 'waiting',
			asked_at: AT,
			files: files(file('a1'), file('a2', { media_type: 'image', shared: false })),
			no_longer_shared: 1,
			session_id: null
		})
	);

	const drawn = await draw();

	expect(words(drawn, '.what')).toBe('sam asked for the video a1.mp4 and the photo a2.mp4');
	expect(words(drawn, '.state')).toContain('Waiting for an answer');
	expect(words(drawn, '.words .note')).toBe('a2.mp4 is no longer shared with sam');
	expect(links(drawn, '.what')).toEqual([
		['sam', '/settings/users'],
		['a1.mp4', '/asset/a1'],
		['a2.mp4', '/asset/a2']
	]);
	expect(words(drawn, '.files li:last-child')).toBe('the photo a2.mp4 no longer shared with sam');
	expect(drawn.querySelectorAll('.files .note')).toHaveLength(1);
	const presses = [...drawn.querySelectorAll('.head .finish button')];
	expect(presses.map((one) => one.textContent?.trim())).toEqual(['Decline', 'Approve']);
});

it('names the one file a guest asked for by its kind and name, linked', async () => {
	held.admin = false;
	held.mine.mockResolvedValue(
		page({ id: 'r1', state: 'waiting', asked_at: AT, files: files(file('a1')), token: null })
	);

	const drawn = await draw();

	expect(words(drawn, '.what')).toBe('You asked for the video a1.mp4');
	expect(links(drawn, '.what')).toEqual([['a1.mp4', '/asset/a1']]);
	expect(drawn.querySelector('details')).toBeNull();
	expect(drawn.querySelector('.state')?.textContent).toContain('Waiting for an admin');
	expect(drawn.textContent).not.toContain('no longer shared');
});

it('says a request with nothing left to name in words, never as a count of none', async () => {
	held.admin = false;
	held.mine.mockResolvedValue(
		page({ id: 'r1', state: 'declined', asked_at: AT, files: files(), token: null })
	);

	const drawn = await draw();

	expect(drawn.textContent).toContain('None of the files you asked for are shared with you now.');
	expect(drawn.textContent).not.toMatch(/\b0\b/);
});

it('reads the rest of a long request as Show N more reaches past the first page', async () => {
	held.admin = false;
	const first = Array.from({ length: 5 }, (_unused, at) => file(`a${at}`));
	held.mine.mockResolvedValue(
		page({ id: 'r1', state: 'waiting', asked_at: AT, files: { items: first, total: 7 } })
	);
	held.files.mockResolvedValue({ items: [file('b1'), file('b2')], total: 7 });

	const drawn = await draw();
	expect(words(drawn, '.what')).toBe('You asked for the video a0.mp4 and 6 more files');
	expect(words(drawn, 'summary')).toBe('Show each');
	expect(drawn.querySelectorAll('.files li')).toHaveLength(5);
	drawn.querySelector<HTMLElement>('[data-step="more"]')?.click();
	await settle();

	expect(held.files).toHaveBeenCalledWith('r1', 5);
	expect(drawn.querySelectorAll('.files li')).toHaveLength(7);
	expect(drawn.textContent).toContain('b2.mp4');
});

it('shows the first few requests and reads more as they are asked for', async () => {
	held.admin = false;
	const some = (count: number) => ({
		items: Array.from({ length: count }, (_unused, at) => ({
			id: `r${at}`,
			state: 'declined',
			asked_at: AT,
			files: files(file('a1'))
		})),
		total: 8
	});
	held.mine.mockResolvedValueOnce(some(5)).mockResolvedValue(some(8));

	const drawn = await draw();
	expect(drawn.querySelectorAll('.list > li')).toHaveLength(5);
	expect(drawn.textContent).toContain('Show 3 more');
	drawn.querySelector<HTMLElement>('[data-step="more"]')?.click();
	await settle();

	expect(held.mine).toHaveBeenLastCalledWith(25);
	expect(drawn.querySelectorAll('.list > li')).toHaveLength(8);
});

const row = (state: string, more: object = {}) => ({
	id: 'r1',
	guest_name: 'sam',
	state,
	asked_at: AT,
	files: files(file('a1')),
	no_longer_shared: 0,
	session_id: null,
	...more
});

async function pressDecline(drawn: HTMLElement): Promise<void> {
	const buttons = [...drawn.querySelectorAll<HTMLElement>('.head .finish button')];
	buttons.find((one) => one.textContent?.trim() === 'Decline')?.click();
	await settle();
}

it('declines with no question, says what was declined, and Undo puts it back', async () => {
	held.admin = true;
	held.every
		.mockResolvedValueOnce(page(row('waiting')))
		.mockResolvedValueOnce(page(row('declined', { declined_by: 'kim', declined_by_you: true })))
		.mockResolvedValue(page(row('waiting')));
	const drawn = await draw();

	await pressDecline(drawn);
	expect(document.querySelector('[role="alertdialog"], [role="dialog"]')).toBeNull();
	expect(held.decline).toHaveBeenCalledWith('r1');
	expect(words(drawn, '.state')).toBe('You declined this request \u00b7 Asked just now');
	expect(toasts.items.map((one) => one.message)).toEqual(["Declined sam's request for a1.mp4"]);
	expect(toasts.items[0].action?.label).toBe('Undo');

	toasts.items[0].action?.run();
	await settle();
	expect(held.undo).toHaveBeenCalledWith('r1');
	expect(words(drawn, '.state')).toContain('Waiting for an answer');
	expect(toasts.items.at(-1)?.message).toBe(
		"sam's request for a1.mp4 is waiting for an answer again"
	);
});

it('says why a decline was refused, and claims nothing', async () => {
	held.admin = true;
	held.every.mockResolvedValue(page(row('waiting')));
	held.decline.mockRejectedValueOnce(new ApiError(409, 'Not waiting', 'Not waiting'));
	const drawn = await draw();

	await pressDecline(drawn);
	expect(toasts.items.map((one) => one.tone)).toEqual(['error']);
	expect(toasts.items[0].action).toBeUndefined();
});
