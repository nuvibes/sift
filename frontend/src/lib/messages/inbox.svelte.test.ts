// SPDX-License-Identifier: AGPL-3.0-or-later
/* The messages store: the unread count and the shown rows, drawn on the press and put right when
 * the server refuses. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { api, ApiError } from '$lib/api/client';
import { FIRST_FEW } from '$lib/components/common/first-few';
import { messageChanges } from '$lib/library/changes.svelte';
import { toasts } from '$lib/shell/toasts.svelte';
import { Inbox, type Message } from './inbox.svelte';
import { requestNow, saidDeclined } from '$lib/swap/bell-answers';
import { MESSAGES } from './messages-words';

vi.mock('$lib/swap/bell-answers', () => ({ requestNow: vi.fn(), saidDeclined: vi.fn() }));

const message = (n: number, read = false): Message => ({ id: `m${n}`, read }) as Message;

/** What the server holds, answered a page at a time as its route does. */
let held: Message[];

const reads = () => vi.mocked(api.get).mock.calls.map(([path, options]) => [path, options?.query]);

beforeEach(() => {
	held = Array.from({ length: FIRST_FEW * 2 + 1 }, (_, n) => message(n));
	vi.spyOn(api, 'get').mockImplementation((async (
		path: string,
		options?: { query: { offset: number; limit: number } }
	) => {
		const unread = held.filter((one) => !one.read).length;
		if (path === '/messages/unread') return { unread };
		const { offset, limit } = options!.query;
		if (limit > 200) throw new Error('refused');
		return { messages: held.slice(offset, offset + limit), total: held.length, unread };
	}) as never);
	vi.spyOn(api, 'post').mockResolvedValue(undefined as never);
	vi.spyOn(api, 'del').mockResolvedValue(undefined as never);
	vi.spyOn(toasts, 'show').mockReturnValue(0 as never);
});

afterEach(() => {
	vi.restoreAllMocks();
});

async function opened(): Promise<Inbox> {
	const inbox = new Inbox();
	await inbox.open();
	return inbox;
}

describe('the list', () => {
	it('opens on the first few, and shows more and fewer', async () => {
		const inbox = new Inbox();
		const opening = inbox.open();
		expect(inbox.state).toBe('reading');
		await opening;

		expect(inbox.state).toBe('read');
		expect(inbox.messages).toHaveLength(FIRST_FEW);
		expect(inbox.total).toBe(FIRST_FEW * 2 + 1);

		await inbox.more();
		await inbox.more();
		expect(inbox.messages.map((one) => one.id)).toEqual(held.map((one) => one.id));

		inbox.fewer();
		expect(inbox.messages).toHaveLength(FIRST_FEW);
	});

	it('adds as many as are drawn on each press', async () => {
		held = Array.from({ length: 50 }, (_, n) => message(n));
		const inbox = await opened();
		const drawn = [];
		while (inbox.messages.length < held.length) {
			await inbox.more();
			drawn.push(inbox.messages.length);
		}
		expect(drawn).toEqual([10, 20, 40, 50]);
	});

	it('is read past what the server hands over in one answer, by a press and by the bell', async () => {
		held = Array.from({ length: 500 }, (_, n) => message(n));
		const inbox = await opened();
		for (let press = 0; press < 6; press += 1) await inbox.more();
		expect(inbox.messages).toHaveLength(320);

		vi.mocked(api.get).mockClear();
		await inbox.again();
		expect(inbox.messages).toHaveLength(320);
		expect(reads()).toEqual([
			['/messages', { offset: 0, limit: 200 }],
			['/messages', { offset: 200, limit: 120 }]
		]);

		await inbox.more();
		expect(inbox.messages.map((one) => one.id)).toEqual(held.map((one) => one.id));
	});

	it('says it failed only where nothing could be drawn', async () => {
		const inbox = await opened();
		vi.mocked(api.get).mockRejectedValue(new Error('no'));

		await inbox.more();
		expect(inbox.state).toBe('read');
		expect(inbox.messages).toHaveLength(FIRST_FEW);

		const never = await opened();
		expect(never.state).toBe('failed');
	});
});

describe('the bell', () => {
	it('reads the count alone while the panel is shut, and every shown row while it is open', async () => {
		const inbox = new Inbox();
		inbox.follow();
		inbox.follow();
		await vi.waitFor(() => expect(inbox.unread).toBe(held.length));
		expect(reads()).toEqual([['/messages/unread', undefined]]);

		await inbox.open();
		await inbox.more();
		vi.mocked(api.get).mockClear();
		messageChanges.changed();
		await vi.waitFor(() => expect(reads()).toHaveLength(1));
		expect(reads()).toEqual([['/messages', { offset: 0, limit: FIRST_FEW * 2 }]]);

		inbox.close();
		expect(inbox.messages).toHaveLength(FIRST_FEW);
		vi.mocked(api.get).mockClear();
		await inbox.again();
		expect(reads()).toEqual([['/messages/unread', undefined]]);
	});

	it('keeps the last count when one cannot be read', async () => {
		const inbox = await opened();
		inbox.close();
		vi.mocked(api.get).mockRejectedValue(new Error('no'));
		await inbox.again();
		expect(inbox.unread).toBe(held.length);
	});
});

describe('a press', () => {
	it('reads a row once, before the server answers', async () => {
		const inbox = await opened();
		const before = inbox.unread;

		const pressing = inbox.press(inbox.messages[1]);
		expect(inbox.messages[1].read).toBe(true);
		expect(inbox.unread).toBe(before - 1);
		await pressing;
		await inbox.press(inbox.messages[1]);

		expect(vi.mocked(api.post).mock.calls).toEqual([['/messages/m1/read']]);
	});

	it('puts a row back unread when the server refuses', async () => {
		const inbox = await opened();
		vi.mocked(api.post).mockRejectedValue(new Error('no'));
		await inbox.press(inbox.messages[0]);
		expect(inbox.messages[0].read).toBe(false);
		expect(inbox.unread).toBe(held.length);
	});

	it('reads them all', async () => {
		const inbox = await opened();
		await inbox.readAll();
		expect(inbox.unread).toBe(0);
		expect(inbox.messages.every((one) => one.read)).toBe(true);
		expect(api.post).toHaveBeenCalledWith('/messages/read');

		vi.mocked(api.post).mockRejectedValue(new Error('no'));
		await inbox.readAll();
		expect(inbox.unread).toBe(held.length);
	});
});

describe('removing a message', () => {
	it('drops the row and its count, a read one from the total alone', async () => {
		held[1] = message(1, true);
		const inbox = await opened();
		const { unread, total } = inbox;

		await inbox.remove(inbox.messages[1]);
		expect([inbox.unread, inbox.total]).toEqual([unread, total - 1]);
		await inbox.remove(inbox.messages[0]);
		expect([inbox.unread, inbox.total]).toEqual([unread - 1, total - 2]);
		await inbox.remove(message(99));

		expect(vi.mocked(api.del).mock.calls).toEqual([['/messages/m1'], ['/messages/m0']]);
	});

	it('comes back when it could not be removed', async () => {
		const inbox = await opened();
		vi.mocked(api.del).mockRejectedValue(new Error('no'));
		await inbox.remove(inbox.messages[0]);
		expect(inbox.messages[0].id).toBe('m0');
		expect(inbox.total).toBe(held.length);
	});
});

describe('answering a message', () => {
	it('sends the answer and draws the row as the server then has it', async () => {
		const inbox = await opened();
		vi.mocked(api.post).mockImplementation((async () => {
			held = held.slice(1);
		}) as never);

		await inbox.answer(inbox.messages[0], 'accept');

		expect(api.post).toHaveBeenCalledWith('/messages/m0/answers/accept');
		expect(inbox.messages[0].id).toBe('m1');
	});

	it('says what a Decline from the bell did, naming the request as it stood', async () => {
		const inbox = await opened();
		const asked = {
			...inbox.messages[0],
			pieces: [{ text: 'wren', kind: 'swap_request', id: 'r1', href: '/swap/requests' }]
		} as Message;
		const row = { id: 'r1' };
		vi.mocked(requestNow).mockResolvedValue(row as never);

		await inbox.answer(asked, 'decline');

		expect(requestNow).toHaveBeenCalledWith('r1');
		expect(saidDeclined).toHaveBeenCalledWith(row);
	});

	it('says nothing was declined when the server refused, or when the answer is another', async () => {
		const inbox = await opened();
		const asked = {
			...inbox.messages[0],
			pieces: [{ text: 'wren', kind: 'swap_request', id: 'r1', href: '/swap/requests' }]
		} as Message;
		vi.mocked(requestNow).mockResolvedValue({ id: 'r1' } as never);
		vi.mocked(saidDeclined).mockClear();
		vi.mocked(api.post).mockRejectedValueOnce(new ApiError(409, 'no', 'That was already answered'));
		await inbox.answer(asked, 'decline');
		expect(saidDeclined).not.toHaveBeenCalled();

		vi.mocked(requestNow).mockClear();
		await inbox.answer(asked, 'approve');
		expect(requestNow).not.toHaveBeenCalled();
		expect(saidDeclined).not.toHaveBeenCalled();
	});

	it("says a refusal in the server's words, or its own where there are none", async () => {
		const inbox = await opened();
		vi.mocked(api.post).mockRejectedValueOnce(new ApiError(409, 'no', 'That was already answered'));
		await inbox.answer(inbox.messages[0], 'accept');
		expect(toasts.show).toHaveBeenLastCalledWith('That was already answered', {
			tone: 'error',
			failure: expect.anything()
		});

		vi.mocked(api.post).mockRejectedValueOnce(new Error('dropped'));
		await inbox.answer(inbox.messages[0], 'accept');
		expect(toasts.show).toHaveBeenLastCalledWith(MESSAGES.notAnswered, {
			tone: 'error',
			failure: expect.anything()
		});
	});
});
