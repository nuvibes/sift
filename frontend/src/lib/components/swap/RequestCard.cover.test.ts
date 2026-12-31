// SPDX-License-Identifier: AGPL-3.0-or-later
/* What a request's card opens, hands over to copy, and says of what is no longer shared. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount, type ComponentProps } from 'svelte';

const held = vi.hoisted(() => ({ files: vi.fn(), openAsset: vi.fn(), follow: vi.fn() }));
vi.mock('$lib/swap/requests', async (real) => ({
	...(await real<typeof import('$lib/swap/requests')>()),
	filesOfRequest: held.files
}));
vi.mock('$lib/player/asset-view', async (real) => ({
	...(await real<typeof import('$lib/player/asset-view')>()),
	openAssetInstead: held.openAsset
}));
vi.mock('$lib/settings-ui/settings-link', () => ({ followSettingsLink: held.follow }));

import { words } from '$lib/design/testing.svelte';
import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import { toasts } from '$lib/shell/toasts.svelte';
import {
	REQUEST_WORDS,
	type MySwapRequest,
	type RequestedFile,
	type SwapRequestRow
} from '$lib/swap/requests';
import { noServerAt } from '../../../test-setup';
import RequestCard from './RequestCard.svelte';

const NOW = 1_800_000_000;
let host: HTMLElement;
let drawn: Record<string, unknown> | undefined;

function file(id: string, more: Partial<RequestedFile> = {}): RequestedFile {
	return {
		id,
		kind: 'asset',
		media_type: 'video',
		name: `${id}.mp4`,
		art: null,
		shared: true,
		files: null,
		...more
	};
}

const holding = (items: RequestedFile[], total = items.length) => ({ items, total });

function asked(more: Partial<SwapRequestRow> = {}): SwapRequestRow {
	return {
		id: 'r1',
		guest_id: 'g1',
		guest_name: 'tern',
		state: 'waiting',
		asked_at: NOW - 60,
		expires_at: NOW + 60,
		already_sent: 0,
		declined_by: null,
		declined_by_you: false,
		deleted_things: 0,
		no_longer_shared: 0,
		session_id: null,
		files: holding([file('dune')]),
		...more
	};
}

function mine(more: Partial<MySwapRequest> = {}): MySwapRequest {
	return {
		id: 'r1',
		state: 'open',
		asked_at: NOW - 60,
		expires_at: NOW + 60,
		already_waiting: 0,
		code: null,
		token: null,
		token_expires: null,
		files: holding([file('dune')]),
		...more
	};
}

async function settle(): Promise<void> {
	for (let turn = 0; turn < 8; turn += 1) await Promise.resolve();
	flushSync();
}

async function draw(props: Omit<ComponentProps<typeof RequestCard>, 'now'>): Promise<void> {
	drawn = mount(RequestCard, { target: host, props: { now: NOW, ...props } }) as Record<
		string,
		unknown
	>;
	flushSync();
	await settle();
}

function button(label: string): HTMLButtonElement | undefined {
	return [...host.querySelectorAll('button')].find((one) => words(one) === label);
}

const notes = () => [...host.querySelectorAll('.words .note')].map(words);

beforeEach(() => {
	host = document.createElement('div');
	document.body.append(host);
	vi.spyOn(toasts, 'show').mockImplementation(() => 0);
});

afterEach(async () => {
	if (drawn) await unmount(drawn, { outro: false });
	drawn = undefined;
	document.body.innerHTML = '';
	for (const mock of Object.values(held)) mock.mockReset();
	vi.restoreAllMocks();
});

describe('what the card opens', () => {
	it('is the file, in place, from its picture', async () => {
		await draw({ request: asked() });
		const picture = host.querySelector<HTMLAnchorElement>('.head .picture a')!;
		expect(picture.getAttribute('href')).toBe('/asset/dune');
		held.openAsset.mockImplementation((event: MouseEvent) => event.preventDefault());
		picture.click();
		expect(held.openAsset.mock.calls.map(([, to]) => to)).toEqual(['dune']);
	});

	it('draws a thing by the glyph of its kind, linked by name to its page', async () => {
		await draw({
			request: asked({ files: holding([file('p1', { kind: 'person', name: 'Bryn Calloway' })]) })
		});
		expect(host.querySelector('.head .picture .stand-in')).not.toBeNull();
		expect(host.querySelector('.head .picture a, .head .picture img')).toBeNull();
		expect(host.querySelector('.what a[href="/people/p1"]')?.textContent?.trim()).toBe(
			'Bryn Calloway'
		);
	});

	it('is the users settings, from the name of the guest who asked', async () => {
		await draw({ request: asked() });
		const who = host.querySelector<HTMLAnchorElement>('.what .who')!;
		held.follow.mockImplementation((event: MouseEvent) => event.preventDefault());
		who.click();
		expect(held.follow.mock.calls.map(([, to]) => to)).toEqual(['/settings/users']);
	});

	for (const state of ['open', 'moving'] as const) {
		it(`is the swap itself, by its own id, while the request is ${state}`, async () => {
			const onopenswap = vi.fn();
			await draw({ request: asked({ state, session_id: 's7' }), onopenswap });
			expect(button('Approve')).toBeUndefined();
			button('Open the Swap')!.click();
			expect(onopenswap).toHaveBeenCalledExactlyOnceWith('s7');
		});
	}

	it('is no swap once the swap is over', async () => {
		await draw({ request: asked({ state: 'done', session_id: 's7' }) });
		expect(button('Open the Swap')).toBeUndefined();
	});
});

describe('what is no longer shared', () => {
	it('is counted where it is some of several', async () => {
		const gone = { shared: false };
		await draw({
			request: asked({
				files: holding([file('a', gone), file('b', gone), file('c')]),
				no_longer_shared: 2
			})
		});
		expect(notes()).toEqual(["2 of these files aren't shared with tern anymore"]);
	});

	it('is said to be everything where nothing is left', async () => {
		await draw({
			request: asked({ files: holding([file('a', { shared: false })]), no_longer_shared: 1 })
		});
		expect(notes()).toEqual(['None of the items tern asked for are shared with tern anymore']);
	});
});

describe("the guest's own request", () => {
	it('shows its token whole and hands it over to be copied', async () => {
		const oncopy = vi.fn();
		await draw({ request: mine({ token: 'example-token', code: '4821' }), oncopy });
		expect(words(host.querySelector('.token code'))).toBe('example-token');
		expect(words(host)).toContain(REQUEST_WORDS.tokenHow);
		expect(host.querySelector('.code'), 'both ways in at once').toBeNull();
		button('Copy')!.click();
		expect(oncopy).toHaveBeenCalledExactlyOnceWith('example-token');
	});

	it('shows the code to compare once the token is used', async () => {
		await draw({ request: mine({ code: '4821' }) });
		expect(words(host.querySelector('.code'))).toBe('4821');
		expect(words(host)).toContain(REQUEST_WORDS.codeHow);
		expect(button('Copy')).toBeUndefined();
	});

	it('shows neither where there is none', async () => {
		await draw({ request: mine({ state: 'waiting' }) });
		expect(host.querySelector('code')).toBeNull();
	});
});

it('says the rest of the files could not be read, and offers them again', async () => {
	held.files.mockRejectedValue(new Error('down'));
	const first = Array.from({ length: 5 }, (_, at) => file(`f${at}`));
	await draw({ request: asked({ files: holding(first, 8) }) });
	const more = host.querySelector<HTMLElement>('[data-step="more"]')!;
	more.click();
	await settle();
	expect(held.files).toHaveBeenCalledExactlyOnceWith('r1', 5);
	expect(toasts.show).toHaveBeenCalledWith(REQUEST_WORDS.filesFailed, {
		tone: 'error',
		failure: expect.anything()
	});
	expect(host.querySelectorAll('.files li')).toHaveLength(5);
	expect(host.querySelector<HTMLButtonElement>('[data-step="more"]')?.disabled).toBe(false);
});

describe('answering a request on a phone', () => {
	/* Which files were sent before is read by the card, and is not what is pressed here. */
	beforeEach(() => noServerAt('/api/swap/requests/r1/sent'));

	afterEach(() => {
		phoneWidth.yes = false;
	});

	it('has Decline as a button beside Approve, and Send again pressed by its words', async () => {
		phoneWidth.yes = true;
		const onapprove = vi.fn();
		const ondecline = vi.fn();
		await draw({ request: asked({ already_sent: 2 }), onapprove, ondecline });
		expect(button(REQUEST_WORDS.decline)!.classList.contains('secondary')).toBe(true);
		button(REQUEST_WORDS.decline)!.click();
		expect(ondecline).toHaveBeenCalledTimes(1);

		const again = host.querySelector<HTMLElement>('label.again')!;
		expect(words(again)).toBe(REQUEST_WORDS.sendAgain);
		again.click();
		flushSync();
		button(REQUEST_WORDS.approve)!.click();
		expect(onapprove).toHaveBeenCalledExactlyOnceWith(true);
	});

	it('leaves Decline the quiet word on a wide window', async () => {
		await draw({ request: asked({ already_sent: 2 }) });
		expect(button(REQUEST_WORDS.decline)!.classList.contains('secondary')).toBe(false);
		expect(host.querySelector('label.again')).toBeNull();
	});
});
