/* The envelope: its count, and the list read when it opens and let go of when it shuts. */
import { pressWithMouse } from '../../../test-setup';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { reactiveProps } from '$lib/design/testing.svelte';
import type { InboxLike, Message } from '$lib/messages/inbox.svelte';
import Envelope from './Envelope.svelte';

const NOON = Date.UTC(2026, 5, 15, 12);

const message = (more: Partial<Message> = {}): Message => ({
	id: 'm1',
	kind: 'shared',
	at: NOON / 1000 - 300,
	read: false,
	what: 'Bryn Calloway shared marram with you.',
	pieces: [],
	things: [],
	listed: '',
	actions: [],
	...more
});

const calls = {
	open: vi.fn(async () => {}),
	close: vi.fn(),
	more: vi.fn(async () => {}),
	fewer: vi.fn(),
	press: vi.fn(async () => {}),
	remove: vi.fn(async () => {}),
	answer: vi.fn(async () => {}),
	readAll: vi.fn(async () => {})
};

let drawn: Record<string, unknown> | null = null;
let props: { inbox: InboxLike; open: boolean; row: boolean };
const stay = (event: Event) => event.preventDefault();

beforeEach(() => {
	vi.useFakeTimers();
	vi.setSystemTime(NOON);
	for (const call of Object.values(calls)) call.mockClear();
	/* jsdom has nowhere to go to. */
	window.addEventListener('click', stay);
});

afterEach(() => {
	if (drawn) unmount(drawn, { outro: false });
	drawn = null;
	window.removeEventListener('click', stay);
	vi.useRealTimers();
	document.body.innerHTML = '';
});

function draw(more: Partial<InboxLike> = {}, row = false): void {
	const inbox = {
		unread: 0,
		messages: [],
		total: 0,
		state: 'read',
		...calls,
		...more
	} as InboxLike;
	props = reactiveProps({ inbox, open: false, row });
	drawn = mount(Envelope, { target: document.body, props }) as Record<string, unknown>;
	flushSync();
}

async function pass(ms = 0): Promise<void> {
	await vi.advanceTimersByTimeAsync(ms);
	flushSync();
}

const envelope = () => document.querySelector<HTMLElement>('.envelope button')!;
const panel = () => document.querySelector<HTMLElement>('[role="dialog"]');

async function press(): Promise<void> {
	pressWithMouse(envelope());
	await pass();
}

describe('the count', () => {
	it.each([
		[0, null, 'Messages'],
		[3, '3', 'Messages, 3 unread'],
		[140, '99+', 'Messages, 140 unread']
	])('of %s is worn as %s and said in full', (unread, badge, name) => {
		draw({ unread });
		expect(document.querySelector('.badge')?.textContent ?? null).toBe(badge);
		expect(envelope().getAttribute('aria-label')).toBe(name);
	});
});

it('is the same door as a row, with its name in words and the count at its end', async () => {
	draw({ unread: 3, messages: [message()], total: 1 }, true);
	const row = document.querySelector<HTMLElement>('.place button')!;
	expect(document.querySelector('.envelope')).toBeNull();
	expect(row.getAttribute('aria-label')).toBe('Messages, 3 unread');
	expect(row.querySelector('.name')?.textContent).toBe('Messages');
	expect(row.querySelector('.badge')?.textContent).toBe('3');
	pressWithMouse(row);
	await pass();
	expect(calls.open).toHaveBeenCalledOnce();
	expect(panel()?.textContent).toContain('Bryn Calloway shared marram with you.');
});

describe('the panel', () => {
	it('reads the list when it is opened, not before, and is let go of when it is shut', async () => {
		draw({ messages: [message()], total: 1 });
		expect(calls.open).not.toHaveBeenCalled();
		await press();
		expect(props.open).toBe(true);
		expect(calls.open).toHaveBeenCalledOnce();
		expect(panel()?.getAttribute('aria-label')).toBe('Messages');
		expect(panel()?.textContent).toContain('Bryn Calloway shared marram with you.');

		await press();
		expect(props.open).toBe(false);
		expect(calls.close).toHaveBeenCalledOnce();
		expect(calls.open).toHaveBeenCalledOnce();
	});

	it('says how long ago from the moment it is opened, not from when the page was', async () => {
		draw({ messages: [message()], total: 1 });
		await pass(55 * 60_000);
		await press();
		expect(panel()?.querySelector('.when')?.textContent?.trim()).toBe('an hour ago');
	});

	it('shuts when a message takes you to its thing, which is read by it', async () => {
		const pieces = [{ text: 'marram', kind: 'tag', id: 't1', href: '/tags/t1', gone: false }];
		const one = message({ pieces: pieces as unknown as Message['pieces'] });
		draw({ messages: [one], total: 1 });
		await press();
		panel()!.querySelector<HTMLElement>('a.open')!.click();
		await pass();
		expect(calls.press).toHaveBeenCalledExactlyOnceWith(one);
		expect(props.open).toBe(false);
	});
});
