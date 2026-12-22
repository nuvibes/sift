// SPDX-License-Identifier: AGPL-3.0-or-later
/* A page of messages read slowly: it is never added after rows it does not follow, and never puts
 * back rows folded away since. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';

import { api } from '$lib/api/client';
import { FIRST_FEW } from '$lib/components/common/first-few';
import { Inbox, type Message } from './inbox.svelte';

const message = (n: number): Message => ({ id: `m${n}`, read: false }) as Message;
const HELD = Array.from({ length: FIRST_FEW * 4 }, (_: unknown, n: number) => message(n));

interface Out {
	offset: number;
	limit: number;
	land: () => void;
	refuse: () => void;
}
let out: Out[];

beforeEach(() => {
	out = [];
	vi.spyOn(api, 'get').mockImplementation(((
		_path: string,
		options: { query: { offset: number; limit: number } }
	) => {
		const { offset, limit } = options.query;
		return new Promise((land: (page: unknown) => void, refuse: (why: Error) => void) => {
			out.push({
				offset,
				limit,
				land: () =>
					land({ messages: HELD.slice(offset, offset + limit), total: HELD.length, unread: 1 }),
				refuse: () => refuse(new Error('offline'))
			});
		});
	}) as never);
});

afterEach(() => {
	vi.restoreAllMocks();
});

async function opened(): Promise<Inbox> {
	const inbox = new Inbox();
	const opening = inbox.open();
	out.pop()!.land();
	await opening;
	return inbox;
}

const first = (count: number) => HELD.slice(0, count).map((one) => one.id);
const drawn = (inbox: Inbox) => inbox.messages.map((one) => one.id);

it('keeps the next few asked for when a bell reads the list again first', async () => {
	const inbox = await opened();
	const more = inbox.more();
	const bell = inbox.again();
	const [next, whole] = out.splice(0);
	whole.land();
	await bell;
	expect(drawn(inbox)).toEqual(first(FIRST_FEW * 2));
	next.land();
	await more;
	expect(drawn(inbox)).toEqual(first(FIRST_FEW * 2));
});

it('does not add a page to a panel shut and opened again since', async () => {
	const inbox = await opened();
	const second = inbox.more();
	out.pop()!.land();
	await second;
	const third = inbox.more();
	const late = out.pop()!;
	inbox.close();
	const reopening = inbox.open();
	out.pop()!.land();
	await reopening;
	late.land();
	await third;
	expect(drawn(inbox)).toEqual(first(FIRST_FEW));
});

it('does not open again a list folded to the first few since', async () => {
	const inbox = await opened();
	const second = inbox.more();
	out.pop()!.land();
	await second;
	const bell = inbox.again();
	inbox.fewer();
	out.pop()!.land();
	await bell;
	expect(drawn(inbox)).toEqual(first(FIRST_FEW));
});

it('keeps the newest read of the list, whichever lands last', async () => {
	const inbox = await opened();
	vi.mocked(api.get).mockClear();
	const lands: ((page: unknown) => void)[] = [];
	vi.mocked(api.get).mockImplementation(
		(() => new Promise((land: (page: unknown) => void) => lands.push(land))) as never
	);
	const older = inbox.again();
	const newer = inbox.again();
	lands[1]({ messages: [message(9)], total: 1, unread: 0 });
	await newer;
	lands[0]({ messages: [message(1), message(2)], total: 2, unread: 2 });
	await older;
	expect(drawn(inbox)).toEqual(['m9']);
	expect(inbox.unread).toBe(0);
});

it('does not say the list failed for a read overtaken by a good one', async () => {
	const inbox = await opened();
	const bell = inbox.again();
	const opening = inbox.open();
	const [late, now] = out.splice(0);
	now.land();
	await opening;
	late.refuse();
	await bell;
	expect(inbox.state).toBe('read');
});
