// SPDX-License-Identifier: AGPL-3.0-or-later
/* The messages panel on a phone, while it is being read, and folded back to its first few. */
import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import { words } from '$lib/design/testing.svelte';
import type { InboxLike, Message } from './inbox.svelte';
import MessagesPanel from './MessagesPanel.svelte';

const NOW = 1_800_000_000;
let drawn: Record<string, unknown> | undefined;

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = undefined;
	phoneWidth.yes = false;
	document.body.innerHTML = '';
});

const message = (n: number): Message => ({
	id: `m${n}`,
	kind: 'shared',
	at: NOW - 3600 * n,
	read: false,
	what: `message ${n}`,
	pieces: [],
	things: [],
	listed: '',
	actions: []
});

function draw(over: Partial<InboxLike>) {
	const inbox = {
		unread: 0,
		messages: [],
		total: 0,
		state: 'read' as const,
		open: vi.fn(async () => {}),
		close: vi.fn(),
		more: vi.fn(async () => {}),
		fewer: vi.fn(),
		press: vi.fn(async () => {}),
		remove: vi.fn(async () => {}),
		answer: vi.fn(async () => {}),
		readAll: vi.fn(async () => {}),
		...over
	} satisfies InboxLike;
	drawn = mount(MessagesPanel, { target: document.body, props: { inbox, now: NOW } });
	flushSync();
	return inbox;
}

const button = (label: string) =>
	[...document.querySelectorAll<HTMLButtonElement>('button')].find((one) => words(one) === label);

it('says it is reading rather than that there are none', () => {
	draw({ state: 'reading' });
	const said = document.querySelector('[role="status"]');
	expect(said?.getAttribute('aria-busy')).toBe('true');
	expect(words(said)).toBe('Messages');
});

it('leaves its heading to the sheet on a phone, and keeps Mark all as read while one is unread', () => {
	phoneWidth.yes = true;
	const inbox = draw({ unread: 1, messages: [message(1)], total: 1 });
	expect(document.querySelector('h1, h2, h3, h4')).toBeNull();
	button('Mark all as read')!.click();
	expect(inbox.readAll).toHaveBeenCalledTimes(1);

	void unmount(drawn!);
	draw({ messages: [{ ...message(1), read: true }], total: 1 });
	expect(button('Mark all as read')).toBeUndefined();
});

it('asks for its first few again on Show fewer', () => {
	const messages = [1, 2, 3, 4, 5, 6, 7].map(message);
	const inbox = draw({ messages, total: 7 });
	expect(button('Show 5 more')).toBeUndefined();
	button('Show fewer')!.click();
	expect(inbox.fewer).toHaveBeenCalledTimes(1);
	expect(inbox.more).not.toHaveBeenCalled();
});
