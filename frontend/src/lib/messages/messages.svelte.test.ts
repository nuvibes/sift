/* The envelope and its panel, drawn from a stand-in list in each state: the badge says the unread
 * count and nothing at nought, a row reads unread twice over, a press opens its thing and reads it,
 * and a long list is a first few with "Show N more". */
import { flushSync, mount, unmount } from 'svelte';
import { afterEach, expect, it, vi } from 'vitest';

import { applyStyles, removeStyles } from '$lib/design/testing-styles';
import Envelope from '$lib/components/shell/Envelope.svelte';
import type { InboxLike, ListState, Message } from './inbox.svelte';
import messageRowSource from './MessageRow.svelte?raw';
import MessagesPanel from './MessagesPanel.svelte';
import { badgeOf } from './messages-words';
import { pageOf } from '$lib/entity/related.svelte';

const NOW = 1_800_000_000;

let host: HTMLElement | undefined;
let instance: Record<string, unknown> | undefined;

afterEach(() => {
	if (instance) unmount(instance);
	instance = undefined;
	host?.remove();
});

function message(n: number, read = false): Message {
	return {
		id: `m${n}`,
		kind: 'shared',
		at: NOW - 60 * 60 * n,
		read,
		what: `You were given access to tag ${n}`,
		pieces: [
			{
				text: 'You were given access to ',
				kind: null,
				id: null,
				href: null,
				gone: false,
				lead: '',
				rest: []
			},
			{ text: `tag ${n}`, kind: 'tag', id: `t${n}`, href: null, gone: false, lead: '', rest: [] }
		],
		things: [],
		listed: '',
		actions: []
	};
}

function standIn(messages: Message[], state: ListState = 'read', total = messages.length) {
	return {
		unread: messages.filter((one) => !one.read).length,
		messages,
		total,
		state,
		open: vi.fn(async () => {}),
		close: vi.fn(),
		more: vi.fn(async () => {}),
		fewer: vi.fn(),
		press: vi.fn(async () => {}),
		remove: vi.fn(async () => {}),
		answer: vi.fn(async () => {}),
		readAll: vi.fn(async () => {})
	} satisfies InboxLike;
}

function draw(component: typeof MessagesPanel | typeof Envelope, props: Record<string, unknown>) {
	host = document.createElement('div');
	document.body.append(host);
	instance = mount(component as never, { target: host, props: props as never }) as Record<
		string,
		unknown
	>;
	flushSync();
	return host;
}

const texts = (root: ParentNode, selector: string) =>
	[...root.querySelectorAll(selector)].map((one) => one.textContent?.replace(/\s+/g, ' ').trim());

it('wears the unread count, and no badge at nought', () => {
	const none = draw(Envelope, { inbox: standIn([message(1, true)]) });
	expect(none.querySelector('.badge')).toBeNull();
	expect(none.querySelector('button')?.getAttribute('aria-label')).toBe('Messages');
	unmount(instance as Record<string, unknown>);
	instance = undefined;

	const three = draw(Envelope, { inbox: standIn([message(1), message(2), message(3)]) });
	expect(three.querySelector('.badge')?.textContent).toBe('3');
	expect(three.querySelector('button')?.getAttribute('aria-label')).toBe('Messages, 3 unread');
	expect(badgeOf(120)).toBe('99+');
});

it('says when there are none, and when the list could not be read', () => {
	const empty = draw(MessagesPanel, { inbox: standIn([]), now: NOW });
	expect(texts(empty, '.empty .said')).toEqual(['You have no messages.']);
	expect(empty.textContent).not.toContain('Mark all as read');
	unmount(instance as Record<string, unknown>);
	instance = undefined;

	const failed = standIn([], 'failed');
	const shown = draw(MessagesPanel, { inbox: failed, now: NOW });
	expect(shown.textContent).toContain("Sift couldn't read your messages.");
	const again = [...shown.querySelectorAll('button')].find((b) =>
		b.textContent?.includes('Try again')
	);
	again?.click();
	expect(failed.open).toHaveBeenCalled();
});

it('draws a row unread by weight and a dot, and its press opens the thing and reads it', () => {
	const inbox = standIn([message(1), message(2, true)]);
	const panel = draw(MessagesPanel, { inbox, now: NOW });
	const rows = [...panel.querySelectorAll('li.message')];
	expect(rows.map((row) => row.classList.contains('unread'))).toEqual([true, false]);
	expect(rows.map((row) => row.querySelector('.dot') !== null)).toEqual([true, false]);
	expect(texts(panel, '.sentence')).toEqual([
		'You were given access to tag 1',
		'You were given access to tag 2'
	]);
	expect(texts(panel, '.when')).toEqual(['an hour ago', '2 hours ago']);

	const open = rows[0].querySelector('a.open') as HTMLAnchorElement;
	expect(open.getAttribute('href')).toBe(pageOf('tag', 't1'));
	open.addEventListener('click', (event) => event.preventDefault());
	open.click();
	expect(inbox.press).toHaveBeenCalledWith(inbox.messages[0]);

	(rows[1].querySelector('[aria-label="Remove message"]') as HTMLButtonElement).click();
	expect(inbox.remove).toHaveBeenCalledWith(inbox.messages[1]);
	(
		[...panel.querySelectorAll('button')].find((b) =>
			b.textContent?.includes('Mark all as read')
		) as HTMLButtonElement
	).click();
	expect(inbox.readAll).toHaveBeenCalled();
});

it('shows a first few, then the next few on Show N more', () => {
	const inbox = standIn(
		[1, 2, 3, 4, 5].map((n) => message(n)),
		'read',
		12
	);
	const panel = draw(MessagesPanel, { inbox, now: NOW });
	const more = [...panel.querySelectorAll('button')].find((b) => b.textContent?.includes('more'));
	expect(more?.textContent?.trim()).toBe('Show 5 more');
	more?.click();
	expect(inbox.more).toHaveBeenCalled();
	expect(panel.textContent).not.toContain('Show fewer');
});

it('lists each thing of a message about several, a first few at a time, and reads it as it opens', () => {
	const several = {
		...message(1),
		what: 'You were given access to 7 tags',
		pieces: [{ ...message(1).pieces[0], text: 'You were given access to 7 tags' }],
		things: [1, 2, 3, 4, 5, 6, 7].map((n) => message(n).pieces[1])
	};
	const inbox = standIn([several, message(2)]);
	const left = vi.fn();
	const panel = draw(MessagesPanel, { inbox, now: NOW, onleave: left });
	const [many, one] = [...panel.querySelectorAll('li.message')];
	expect(one.querySelector('details')).toBeNull();
	// The row itself leads nowhere: there is no one thing it is about.
	expect(many.querySelector('a.open')).toBeNull();

	const each = many.querySelector('details') as HTMLDetailsElement;
	expect(texts(each, 'summary')).toEqual(['Show each']);
	expect(texts(each, 'li')).toEqual(['tag 1', 'tag 2', 'tag 3', 'tag 4', 'tag 5']);
	expect(inbox.press).not.toHaveBeenCalled();
	each.querySelector('summary')?.click();
	flushSync();
	expect(each.open).toBe(true);
	expect(inbox.press).toHaveBeenCalledWith(several);
	expect(left).not.toHaveBeenCalled();

	[...each.querySelectorAll('button')].find((b) => b.textContent?.includes('more'))?.click();
	flushSync();
	expect(texts(each, 'li')).toHaveLength(7);
	const link = each.querySelector('a') as HTMLAnchorElement;
	expect(link.getAttribute('href')).toBe(pageOf('tag', 't1'));
	link.addEventListener('click', (event) => event.preventDefault());
	link.click();
	expect(left).toHaveBeenCalled();
});

it('leads from a message about a request to that request', () => {
	const about = (id: string | null) => ({
		...message(1),
		pieces: [
			{ ...message(1).pieces[0], text: 'wren', kind: 'swap_request', id, href: '/swap/requests' }
		]
	});
	const panel = draw(MessagesPanel, { inbox: standIn([about('r1')]), now: NOW });
	expect(panel.querySelector('a.open')?.getAttribute('href')).toBe('/swap#request-r1');
	unmount(instance as Record<string, unknown>);
	const bare = draw(MessagesPanel, { inbox: standIn([about(null)]), now: NOW });
	expect(bare.querySelector('a.open')?.getAttribute('href')).toBe('/swap/requests');
});

it('stands the answers on a line of their own under the sentence, at any width', () => {
	const asking = { ...message(1), actions: [{ id: 'approve', label: 'Approve' }] };
	const panel = draw(MessagesPanel, { inbox: standIn([asking, message(2)]), now: NOW });
	const [asked, plain] = [...panel.querySelectorAll<HTMLElement>('li.message')];
	expect(plain.querySelector('.answers')).toBeNull();
	applyStyles(messageRowSource, asked);
	const at = (selector: string) =>
		getComputedStyle(asked.querySelector(selector) as HTMLElement).getPropertyValue('grid-area');
	expect([at('.open'), at('.after'), at('.answers')]).toEqual([
		'1 / 1',
		'1 / 2',
		'2 / 1 / auto / -1'
	]);
	removeStyles();
});

it('offers a kind its answers beside the row, never inside its way in', () => {
	const asking = { ...message(1), actions: [{ id: 'approve', label: 'Approve' }] };
	const inbox = standIn([asking]);
	const panel = draw(MessagesPanel, { inbox, now: NOW });
	expect(panel.querySelector('a.open button')).toBeNull();
	(
		[...panel.querySelectorAll('button')].find((b) =>
			b.textContent?.includes('Approve')
		) as HTMLButtonElement
	).click();
	expect(inbox.answer).toHaveBeenCalledWith(asking, 'approve');
});
