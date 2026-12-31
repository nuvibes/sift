/* Requests for a swap: a list that could not be read, the token a guest copies, a request taken
 * back, and the swap an approved one opened. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import { goto } from '$app/navigation';
import { ApiError } from '$lib/api/client';
import { words } from '$lib/design/testing.svelte';
import SwapRequests from './SwapRequests.svelte';

const mocks = vi.hoisted(() => ({
	admin: false,
	every: vi.fn(),
	mine: vi.fn(),
	withdraw: vi.fn(),
	copy: vi.fn(),
	show: vi.fn()
}));

vi.mock('$lib/shell/session.svelte', () => ({
	session: {
		get isAdmin() {
			return mocks.admin;
		}
	}
}));
vi.mock('$lib/swap/requests', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/swap/requests')>()),
	everyRequest: mocks.every,
	myRequests: mocks.mine,
	withdrawRequest: mocks.withdraw
}));
vi.mock('$lib/shell/clipboard', () => ({ copyText: mocks.copy }));
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: mocks.show } }));
vi.mock('./SwapTunnelChooser.svelte', () => ({ default: () => ({}) }));
vi.mock('./SentToGuests.svelte', () => ({ default: () => ({}) }));
vi.mock('$lib/components/organize/Thumb.svelte', () => ({ default: () => ({}) }));

const request = (over: object = {}) => ({
	id: 'r1',
	state: 'waiting',
	asked_at: Math.floor(Date.now() / 1000),
	files: {
		items: [{ id: 'a1', media_type: 'video', name: 'a1.mp4', art: null, shared: true }],
		total: 1
	},
	token: null,
	...over
});
/** The same request as an admin reads it, which says who asked. */
const asked = (over: object = {}) =>
	request({ guest_name: 'quillmoss', no_longer_shared: 0, session_id: null, ...over });
const page = (...items: object[]) => ({ items, total: items.length });

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

beforeEach(() => {
	mocks.admin = false;
	mocks.mine.mockResolvedValue(page(request()));
	mocks.every.mockResolvedValue(page(asked()));
	mocks.withdraw.mockResolvedValue(undefined);
});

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

async function draw() {
	host = document.body.appendChild(document.createElement('div'));
	drawn = mount(SwapRequests, { target: host }) as Record<string, unknown>;
	await settle();
}

async function press(label: string) {
	const button = [...host.querySelectorAll<HTMLButtonElement>('button')].find(
		(one) => words(one) === label
	);
	if (!button) throw new Error(`no button reading ${label}`);
	button.click();
	await settle();
}

const problem = () => host.querySelector('[role="alert"]');

describe('a list that could not be read', () => {
	it.each([
		['the guest', false, mocks.mine],
		['the admin', true, mocks.every]
	])('says so to %s, and reads it on Try again', async (_, admin, read) => {
		mocks.admin = admin;
		read.mockRejectedValueOnce(new Error('no'));
		await draw();

		expect(words(problem())).toContain("Sift couldn't load your requests.");
		expect(words(host)).not.toContain('Loading the requests');
		expect(host.querySelectorAll('.list > li')).toHaveLength(0);

		await press('Try again');

		expect(problem()).toBeNull();
		expect(host.querySelectorAll('.list > li')).toHaveLength(1);
	});
});

describe('the token of an approved request', () => {
	beforeEach(async () => {
		mocks.mine.mockResolvedValue(page(request({ state: 'open', token: 'tide-song-token' })));
		await draw();
	});

	it('is copied whole, and said to be', async () => {
		mocks.copy.mockResolvedValue(true);

		await press('Copy');

		expect(mocks.copy.mock.calls).toEqual([['tide-song-token']]);
		expect(mocks.show.mock.calls).toEqual([['Token copied', { tone: 'success' }]]);
	});

	it('is left to copy by hand where the clipboard refuses', async () => {
		mocks.copy.mockResolvedValue(false);

		await press('Copy');

		expect(mocks.show.mock.calls).toEqual([
			["Sift couldn't copy the token. Select the token and copy it yourself.", { tone: 'error' }]
		]);
	});
});

describe('withdrawing a request', () => {
	it('takes it back and reads the list again', async () => {
		await draw();
		mocks.mine.mockResolvedValue(page());

		await press('Withdraw');

		expect(mocks.withdraw.mock.calls).toEqual([['r1']]);
		expect(words(host)).toContain('No requests yet.');
		expect(mocks.show).not.toHaveBeenCalled();
	});

	it("says why it was refused in the server's words, or in its own where there are none", async () => {
		await draw();
		mocks.withdraw.mockRejectedValueOnce(new ApiError(409, 'conflict', 'It was just approved.'));
		await press('Withdraw');
		mocks.withdraw.mockRejectedValueOnce(new Error('no'));
		await press('Withdraw');

		expect(mocks.show.mock.calls).toEqual([
			['It was just approved.', { tone: 'error', failure: expect.anything() }],
			[
				"Sift couldn't update the request. Try again.",
				{ tone: 'error', failure: expect.anything() }
			]
		]);
		expect(host.querySelectorAll('.list > li')).toHaveLength(1);
	});
});

it('opens the swap an approved request started', async () => {
	mocks.admin = true;
	mocks.every.mockResolvedValue(page(asked({ state: 'open', session_id: 's1' })));
	await draw();

	await press('Open the Swap');

	expect(goto).toHaveBeenCalledTimes(1);
	expect(String(vi.mocked(goto).mock.calls[0][0])).toContain('s1');
});
