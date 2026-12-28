/* Requests on the Swaps page: who asked and for which files by name, for the admin and the guest alike. */

import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';

const held = vi.hoisted(() => ({
	admin: true,
	every: vi.fn(),
	mine: vi.fn(),
	files: vi.fn(),
	decline: vi.fn(),
	undo: vi.fn(),
	approve: vi.fn(),
	guests: vi.fn(async (): Promise<{ items: object[]; total: number }> => ({ items: [], total: 0 })),
	sent: vi.fn(),
	sentTo: vi.fn()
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
	undoDecline: held.undo,
	approveRequest: held.approve,
	guestsSent: held.guests,
	sentBefore: held.sent,
	sentToGuest: held.sentTo
}));
/* The chooser with a tunnel already chosen, unless a test takes it away. */
const tunnel = vi.hoisted(() => ({ id: 'T1' }));
vi.mock('$lib/components/swap/SwapTunnelChooser.svelte', () => ({
	default: (_: unknown, props: { value: string }) => {
		props.value = tunnel.id;
	}
}));
vi.mock('$lib/components/organize/Thumb.svelte', async () => ({
	default: (await import('./Blank.test.svelte')).default
}));

import { goto } from '$app/navigation';
import { ApiError } from '$lib/api/client';
import { messageChanges } from '$lib/library/changes.svelte';
import { toasts } from '$lib/shell/toasts.svelte';
import Page from './SwapRequests.svelte';

let host: HTMLElement;
let shown: ReturnType<typeof mount> | undefined;

afterEach(() => {
	if (shown) unmount(shown);
	shown = undefined;
	host?.remove();
	toasts.clear();
	tunnel.id = 'T1';
	vi.clearAllMocks();
});

async function draw(request: string | null = null): Promise<HTMLElement> {
	host = document.createElement('div');
	document.body.append(host);
	shown = mount(Page, { target: host, props: { request } });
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

	expect(drawn.textContent).toContain('Nothing you asked for is shared with you now.');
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

	expect(held.mine).toHaveBeenLastCalledWith(8, undefined);
	expect(drawn.querySelectorAll('.list > li')).toHaveLength(8);

	drawn.querySelector<HTMLElement>('[data-step="fewer"]')?.click();
	await settle();
	expect(drawn.querySelectorAll('.list > li'), 'the first few again').toHaveLength(5);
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

it('shows the request a link names, its files listed, though it stands past the first few', async () => {
	const seen: string[] = [];
	const was = Element.prototype.scrollIntoView;
	Element.prototype.scrollIntoView = function () {
		seen.push(this.id);
	};
	try {
		held.admin = true;
		const two = { files: files(file('a1'), file('a2')) };
		const all = Array.from({ length: 9 }, (_unused, at) =>
			row('waiting', { id: `r${at}`, ...two })
		);
		held.every.mockResolvedValue(page(...all));

		const drawn = await draw('r7');

		expect(held.every).toHaveBeenCalledWith(0, 'r7');
		const cards = [...drawn.querySelectorAll<HTMLElement>('.list > li')];
		expect(cards).toHaveLength(5);
		expect(cards[0].id).toBe('request-r7');
		expect(cards.map((one) => one.querySelector('details')?.open)).toEqual([
			true,
			...Array(4).fill(false)
		]);
		expect(seen).toEqual(['request-r7']);
	} finally {
		Element.prototype.scrollIntoView = was;
	}
});

it('goes to the heading, once, when the request a link names is gone', async () => {
	const seen: string[] = [];
	const was = Element.prototype.scrollIntoView;
	Element.prototype.scrollIntoView = function () {
		seen.push(this.id);
	};
	try {
		held.admin = true;
		held.every.mockResolvedValue(page(row('waiting')));
		await draw('gone');
		expect(seen).toEqual(['requests']);
		expect(held.every).toHaveBeenCalledTimes(1);
	} finally {
		Element.prototype.scrollIntoView = was;
	}
});

it('reads the list again for a link followed to a request it does not hold yet', async () => {
	const was = Element.prototype.scrollIntoView;
	const seen: string[] = [];
	Element.prototype.scrollIntoView = function () {
		seen.push(this.id);
	};
	try {
		held.admin = true;
		held.every.mockResolvedValue(page(row('waiting', { id: 'r1' })));
		const props = $state<{ request: string | null }>({ request: null });
		host = document.body.appendChild(document.createElement('div'));
		shown = mount(Page, { target: host, props });
		await settle();
		expect(held.every).toHaveBeenCalledTimes(1);

		held.every.mockResolvedValue(page(row('waiting', { id: 'r1' }), row('waiting', { id: 'r2' })));
		props.request = 'r2';
		await settle();
		expect(held.every).toHaveBeenCalledTimes(2);
		expect(held.every.mock.lastCall?.[1]).toBe('r2');
		expect(seen).toEqual(['request-r2']);
	} finally {
		Element.prototype.scrollIntoView = was;
	}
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

const thing = (kind: string, id: string, name: string, more: object = {}) => ({
	id,
	kind,
	media_type: null,
	name,
	art: null,
	shared: true,
	files: 3,
	...more
});

it('names a thing by its kind, links it to its page and says how many files it holds now', async () => {
	held.admin = true;
	held.every.mockResolvedValue(
		page({
			id: 'r1',
			guest_name: 'sam',
			state: 'waiting',
			asked_at: AT,
			files: files(
				thing('person', 'p1', 'Ava Example'),
				thing('tag', 't1', 'poolside', { shared: false, files: null }),
				file('a1')
			),
			no_longer_shared: 1,
			deleted_things: 1,
			already_sent: 0,
			session_id: null
		})
	);

	const drawn = await draw();

	expect(words(drawn, '.what')).toBe('sam asked for the person Ava Example and 2 more things');
	expect(links(drawn, '.what')).toEqual([
		['sam', '/settings/users'],
		['Ava Example', '/people/p1']
	]);
	const rows = [...drawn.querySelectorAll('.files li')].map((one) =>
		one.textContent?.replace(/\s+/g, ' ').trim()
	);
	expect(rows).toEqual([
		'the person Ava Example 3 files shared with sam now',
		'the tag poolside no longer shared with sam',
		'the video a1.mp4'
	]);
	expect(drawn.textContent).toContain('A thing sam asked for has been deleted since');
});

it('says to the guest how many files of the one thing they asked for are shared with them', async () => {
	held.admin = false;
	held.mine.mockResolvedValue(
		page({
			id: 'r1',
			state: 'waiting',
			asked_at: AT,
			files: files(thing('collection', 'c1', 'keepers', { files: 1 })),
			token: null
		})
	);

	const drawn = await draw();

	expect(words(drawn, '.what')).toBe('You asked for the Collection keepers');
	expect(links(drawn, '.what')).toEqual([['keepers', '/collections/c1']]);
	expect(words(drawn, '.words .note')).toBe('1 file shared with you now');
	expect(drawn.textContent).not.toContain('already sent');
});

it('tells an admin which files the guest was sent before: one by name, several counted', async () => {
	held.admin = true;
	const row = (id: string, sent: number) => ({
		id,
		guest_name: 'sam',
		state: 'waiting',
		asked_at: AT,
		files: files(file('a1'), file('a2')),
		no_longer_shared: 0,
		already_sent: sent,
		session_id: null
	});
	held.every.mockResolvedValue(page(row('r1', 1), row('r2', 2)));
	const before = (id: string) => ({ ...file(id), sent_at: AT - 86_400 * 40 });
	held.sent.mockImplementation(async (id: string) =>
		id === 'r1'
			? { items: [before('a1')], total: 1 }
			: { items: [before('a1'), before('a2')], total: 2 }
	);

	const drawn = await draw();

	const [one, several] = [...drawn.querySelectorAll('.list > li')];
	expect(one.textContent?.replace(/\s+/g, ' ')).toMatch(
		/sam was already sent the file a1\.mp4 on /
	);
	expect(one.textContent).not.toContain('Show which');
	expect(several.textContent).toContain('sam was already sent 2 of the files asked for');
	expect(several.textContent).toContain('Show which');
	expect(held.sent).toHaveBeenCalledWith('r2', 0);
	expect([...several.querySelectorAll('details:last-of-type .files li')]).toHaveLength(2);
});

it('lists for an admin each guest who was sent files, and never for a guest', async () => {
	held.admin = true;
	held.every.mockResolvedValue(page());
	held.guests.mockResolvedValue({
		items: [{ guest_id: 'g1', guest_name: 'sam', files: 2, newest: AT - 60, requests: 3 }],
		total: 1
	});
	held.sentTo.mockResolvedValue({
		items: [
			{ ...file('a1'), sent_at: AT - 60 },
			{ ...file('a2'), sent_at: AT - 90 }
		],
		total: 2
	});

	const drawn = await draw();

	expect(words(drawn, '.sent .what')).toBe('sam was sent 2 files and has 3 requests');
	expect(held.sentTo).toHaveBeenCalledWith('g1', 0);
	expect(drawn.querySelectorAll('.sent .files li')).toHaveLength(2);

	if (shown) unmount(shown);
	shown = undefined;
	host.remove();
	held.guests.mockClear();
	held.admin = false;
	held.mine.mockResolvedValue(page());
	const mine = await draw();
	expect(held.guests).not.toHaveBeenCalled();
	expect(mine.querySelector('.sent')).toBeNull();
});

it('leaves out what the guest was already sent unless Send again is ticked', async () => {
	held.admin = true;
	held.every.mockResolvedValue(
		page({
			id: 'r1',
			guest_name: 'sam',
			state: 'waiting',
			asked_at: AT,
			files: files(file('a1'), file('a2')),
			no_longer_shared: 0,
			already_sent: 2,
			session_id: null
		})
	);
	held.sent.mockResolvedValue({ items: [], total: 2 });
	held.approve.mockResolvedValue({ session_id: null });
	const drawn = await draw();
	const press = (words: string) =>
		[...drawn.querySelectorAll<HTMLElement>('.head .finish button')]
			.find((one) => one.textContent?.trim() === words)
			?.click();

	expect(drawn.textContent).toContain(
		'Approve leaves out the 2 files sam was already sent. To send those files again, tick Send again.'
	);
	press('Approve');
	await settle();
	expect(held.approve).toHaveBeenLastCalledWith('r1', 'T1', false);

	drawn.querySelector<HTMLElement>('.head .finish [role="checkbox"]')?.click();
	await settle();
	press('Approve');
	await settle();
	expect(held.approve).toHaveBeenLastCalledWith('r1', 'T1', true);
});

it('opens the swap an Approve started, and only offers that swap to an admin who has left', async () => {
	const approve = (drawn: HTMLElement) =>
		[...drawn.querySelectorAll<HTMLElement>('.head .finish button')]
			.find((one) => one.textContent?.trim() === 'Approve')
			?.click();
	held.admin = true;
	held.every.mockResolvedValue(page(row('waiting')));
	held.approve.mockResolvedValue({ session_id: 'S1' });
	approve(await draw());
	await settle();
	expect(goto).toHaveBeenCalledExactlyOnceWith('/swap?session=S1');
	expect(toasts.items).toHaveLength(0);
	unmount(shown!);
	host.remove();
	vi.mocked(goto).mockClear();

	let land: (answer: object) => void = () => {};
	held.approve.mockReturnValue(new Promise((done) => (land = done)));
	approve(await draw());
	await settle();
	unmount(shown!);
	shown = undefined;
	land({ session_id: 'S2' });
	await settle();
	expect(goto).not.toHaveBeenCalled();
	const [said] = toasts.items;
	expect(JSON.stringify(said)).toContain('"text":"sam"');
	expect(said.action?.label).toBe('Open the swap');
	said.action?.run();
	expect(goto).toHaveBeenCalledExactlyOnceWith('/swap?session=S2');
});

it('moves an open request from its token to the code, and then to Done, as the bell rings', async () => {
	held.admin = false;
	const one = (state: string, more: object = {}) =>
		page({
			id: 'r1',
			state,
			asked_at: AT,
			files: files(file('a1')),
			token: null,
			code: null,
			...more
		});
	held.mine.mockResolvedValue(one('open', { token: 'SIFT-TOKEN' }));
	const drawn = await draw();
	expect(drawn.textContent).toContain('SIFT-TOKEN');

	held.mine.mockResolvedValue(one('moving', { code: 'WXMZO3' }));
	messageChanges.changed();
	await settle();
	expect(drawn.textContent).toContain('WXMZO3');
	expect(drawn.textContent).not.toContain('SIFT-TOKEN');
	expect(words(drawn, '.state')).toContain('In progress');

	held.mine.mockResolvedValue(one('done'));
	messageChanges.changed();
	await settle();
	expect(words(drawn, '.state')).toContain('Done');
	expect(drawn.textContent).not.toContain('WXMZO3');
});

it('says a tunnel comes first where none is chosen, and asks the server nothing', async () => {
	held.admin = true;
	held.every.mockResolvedValue(page(row('waiting')));
	tunnel.id = '';
	const drawn = await draw();
	[...drawn.querySelectorAll<HTMLElement>('.head .finish button')]
		.find((one) => one.textContent?.trim() === 'Approve')
		?.click();
	await settle();
	expect(held.approve).not.toHaveBeenCalled();
	expect(JSON.stringify(toasts.items)).toContain('Choose a tunnel for the swap to go through');
});
